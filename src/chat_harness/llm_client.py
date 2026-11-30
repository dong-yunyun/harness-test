"""单轮调用编排（MOD-007）。

职责：组包 → 发请求 → 首段打点 → 增量回调 → 重试决策与等待 → **重试前丢弃部分内容**
→ 降级标记 → 用量提取 → `stream_options` 被拒绝时的参数兼容降级（X21）。

不感知终端、不写文件、不改会话：只返回 `ChatResult` 或抛 `AppError` / `TurnCancelled`。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable, Sequence

from . import stream_parser
from .clock import Clock
from .config import EffectiveConfig
from .errors import (
    BACKOFF_SECONDS,
    CATEGORY_INTERNAL,
    EXIT_INTERNAL,
    MAX_RETRIES,
    AppError,
    Phase,
    classify,
)
from .stream_parser import Delta, Done, Finish, Mode, ParseError, Usage
from .transport import TransportError

#: 服务端的 `/chat/completions` 路径（由 base_url 拼接）
COMPLETIONS_PATH = "/chat/completions"


class TurnCancelled(Exception):
    """本轮被 Ctrl+C 取消（不写记录、不追加上下文、退出码不变）。"""


@dataclass
class StreamModeState:
    """会话级流式降级状态：一次性标记（置真后不再提示）。"""

    degraded: bool = False


@dataclass(frozen=True)
class RetryDecision:
    should_retry: bool
    delay_s: float


@dataclass
class ChatResult:
    text: str
    usage: Usage | None
    usage_unavailable: bool
    first_delta_seconds: float | None
    elapsed_seconds: float
    retries: int
    degraded: bool
    status: str


@dataclass
class _TurnState:
    """一次 `complete_turn` 内的可变状态（重试次数、尝试序号、参数兼容标记）。"""

    retries: int = 0
    attempt: int = 0
    usage_unavailable: bool = False
    with_usage_option: bool = True


class _RetrySignal(Exception):
    """内部信号：本次尝试失败但允许重试。"""

    def __init__(self, error: AppError, delay_s: float) -> None:
        self.error = error
        self.delay_s = float(delay_s)
        super().__init__(str(error))


def completions_url(base_url: str) -> str:
    return base_url.rstrip("/") + COMPLETIONS_PATH


def build_payload(
    model: str,
    messages: Sequence[object],
    *,
    with_usage_option: bool = True,
) -> dict:
    """OpenAI 兼容载荷：`stream=true`（+ 可选 usage 参数）。

    不暴露温度/最大长度等生成参数（澄清件范围外）；`Message.content` 原样传递，
    **不做任何字符串拼接、转义或改写**（防注入口径 N7）。
    """
    serialized: list[dict[str, str]] = []
    for message in messages:
        if isinstance(message, dict):
            role = str(message.get("role", "user"))
            content = str(message.get("content", ""))
        else:
            role = str(getattr(message, "role", "user"))
            content = str(getattr(message, "content", ""))
        serialized.append({"role": role, "content": content})
    payload: dict[str, object] = {
        "model": model,
        "messages": serialized,
        "stream": True,
    }
    if with_usage_option:
        payload["stream_options"] = {"include_usage": True}
    return payload


def retry_plan(err: AppError, attempt: int) -> RetryDecision:
    """`attempt < 2` 且错误可重试 → 1.0s / 2.0s；否则不再重试（WB-024）。"""
    if err.retryable and attempt < MAX_RETRIES:
        index = min(max(int(attempt), 0), len(BACKOFF_SECONDS) - 1)
        return RetryDecision(True, float(BACKOFF_SECONDS[index]))
    return RetryDecision(False, 0.0)


def extract_usage(obj: object) -> Usage | None:
    return stream_parser.extract_usage(obj)


def is_usage_param_rejected(status: int, body: bytes | None) -> bool:
    """4xx 且错误体明确指向 `stream_options`（X21 参数兼容预检的唯一判据）。"""
    if not (400 <= int(status) < 500):
        return False
    text = (body or b"").decode("utf-8", "replace").lower()
    return "stream_options" in text or "include_usage" in text


def _emit(callback: Callable[[str], None] | None, text: str) -> None:
    if callback is not None and text:
        callback(text)


def complete_turn(
    messages: Sequence[object],
    cfg: EffectiveConfig,
    transport: object,
    clock: Clock,
    *,
    on_delta: Callable[[str], None] | None = None,
    on_retry: Callable[[int, float], None] | None = None,
    on_degraded: Callable[[], None] | None = None,
    mode_state: StreamModeState | None = None,
    idle_timeout: float = 30.0,
    attempt_deadline: float = 60.0,
) -> ChatResult:
    """执行一轮对话；失败抛 `AppError`，中断抛 `TurnCancelled`。"""
    mode_state = mode_state if mode_state is not None else StreamModeState()
    url = completions_url(cfg.base_url)
    headers = {"Authorization": f"Bearer {cfg.api_key}"}
    state = _TurnState()
    started = clock.monotonic()

    def fail(error: AppError) -> None:
        decision = retry_plan(error, state.attempt)
        if decision.should_retry:
            raise _RetrySignal(error, decision.delay_s)
        error.retries = state.retries
        raise error

    def mark_degraded() -> None:
        if not mode_state.degraded:
            mode_state.degraded = True
            if on_degraded is not None:
                on_degraded()

    def consume(response: object) -> tuple[str, Usage | None, float | None, bool]:
        """读取一次成功响应：返回 (正文, 用量, 首段秒数, 本轮是否降级)。"""
        collected = bytearray()
        text_parts: list[str] = []
        usage: Usage | None = None
        first_delta: float | None = None
        degraded_now = False

        chunks = response.iter_bytes(  # type: ignore[attr-defined]
            idle_timeout=idle_timeout,
            attempt_deadline=attempt_deadline,
            clock=clock,
        )
        try:
            first = next(chunks, b"")  # type: ignore[arg-type]
        except TransportError:
            fail(classify(None, None, Phase.READ))
            raise  # pragma: no cover - fail 必定抛出
        if first:
            collected.extend(first)
        mode = stream_parser.detect_mode(response.content_type, first)  # type: ignore[attr-defined]

        def stream() -> Iterable[bytes]:
            if first:
                yield first
            for chunk in chunks:  # type: ignore[union-attr]
                collected.extend(chunk)
                yield chunk

        try:
            if mode is Mode.JSON:
                body = b"".join(stream())
                whole = stream_parser.parse_whole_json(body)
                text_parts.append(whole.text)
                usage = whole.usage
                degraded_now = True
                first_delta = clock.monotonic() - started
                _emit(on_delta, whole.text)
                mark_degraded()
            else:
                got_delta = False
                for event in stream_parser.parse_sse(stream()):
                    if isinstance(event, Delta):
                        if first_delta is None:
                            first_delta = clock.monotonic() - started
                        text_parts.append(event.text)
                        _emit(on_delta, event.text)
                        got_delta = True
                    elif isinstance(event, Usage):
                        usage = event
                    elif isinstance(event, (Done, Finish)):
                        continue
                if not got_delta and usage is None:
                    # 保守按 SSE 尝试后仍无事件 → 回落到整段 JSON（IF-014）
                    whole = stream_parser.parse_whole_json(bytes(collected))
                    text_parts = [whole.text]
                    usage = whole.usage
                    degraded_now = True
                    first_delta = clock.monotonic() - started
                    _emit(on_delta, whole.text)
                    mark_degraded()
        except ParseError as exc:
            raise AppError(
                EXIT_INTERNAL,
                CATEGORY_INTERNAL,
                "响应内容无法解析",
                "重试一次；若持续发生请反馈问题",
            ) from exc
        except TransportError:
            fail(classify(None, None, Phase.READ))
            raise  # pragma: no cover - fail 必定抛出
        return "".join(text_parts), usage, first_delta, degraded_now

    def one_attempt() -> tuple[str, Usage | None, float | None, bool]:
        """一次尝试（含 X21 去参数重发，不占重试额度）。"""
        while True:
            try:
                payload = build_payload(
                    cfg.model, messages, with_usage_option=state.with_usage_option
                )
                response = transport.post_json(  # type: ignore[attr-defined]
                    url, headers, payload, clock=clock
                )
            except TransportError as exc:
                phase = (
                    Phase.CONNECT
                    if exc.kind == TransportError.CONNECT
                    else Phase.READ
                )
                fail(classify(None, None, phase))
                raise  # pragma: no cover - fail 必定抛出

            if response.status != 200:  # type: ignore[attr-defined]
                try:
                    body = response.read_body()  # type: ignore[attr-defined]
                except TransportError:
                    fail(classify(None, None, Phase.READ))
                    raise  # pragma: no cover
                if state.with_usage_option and is_usage_param_rejected(
                    response.status, body  # type: ignore[attr-defined]
                ):
                    # X21：去参数重发一次；该轮按"未返回用量"降级，会话不终止
                    state.with_usage_option = False
                    state.usage_unavailable = True
                    continue
                fail(classify(response.status, body, Phase.READ))  # type: ignore[attr-defined]
                raise  # pragma: no cover

            return consume(response)

    while True:
        try:
            text, usage, first_delta, degraded_now = one_attempt()
            break
        except _RetrySignal as signal:
            state.retries += 1
            if on_retry is not None:
                on_retry(state.retries, signal.delay_s)
            try:
                clock.sleep(signal.delay_s)
            except KeyboardInterrupt as exc:
                raise TurnCancelled() from exc
            state.attempt += 1
            # 已收片段不跨尝试保留：正文只在成功尝试内累积，消费方在 on_retry 时清空显示缓冲
            continue
        except KeyboardInterrupt as exc:
            raise TurnCancelled() from exc

    elapsed = clock.monotonic() - started
    if usage is None:
        state.usage_unavailable = True
    status = "retry" if state.retries > 0 else ("degraded" if degraded_now else "ok")
    return ChatResult(
        text=text,
        usage=usage,
        usage_unavailable=state.usage_unavailable,
        first_delta_seconds=first_delta,
        elapsed_seconds=elapsed,
        retries=state.retries,
        degraded=mode_state.degraded,
        status=status,
    )

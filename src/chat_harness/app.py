"""交互循环与会话状态机编排（MOD-013）。

状态机（设计 §7.1）：自检 → 就绪 → 请求中（流式输出中 / 重试等待中）→ 就绪；
终态：已退出、自检失败、致命错误退出。

副作用顺序固定：**结算用量 → 追加上下文 → 落盘 → 打印事件行 → 打印 token 行**。
失败/取消的轮次不追加上下文、不写记录、不产生半条回复。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TextIO

from . import commands, input_guard, llm_client, render
from .clock import Clock
from .config import EffectiveConfig
from .errors import CATEGORY_INTERNAL, EXIT_INTERNAL, AppError
from .input_guard import InputBuffer, Limits, VerdictKind
from .llm_client import ChatResult, StreamModeState, TurnCancelled
from .lockfile import LockHandle
from .record import AssistantMessage, RecordState, RecordWriter
from .session import Message, Session, UsageLedger

PROMPT = "> "


@dataclass
class AppIO:
    stdin: TextIO
    stdout: TextIO
    stderr: TextIO


@dataclass
class Deps:
    """注入点集合：配置、会话、记录、时钟、传输、流式状态、输入缓冲、锁。"""

    config: EffectiveConfig
    session: Session
    ledger: UsageLedger
    record: RecordWriter
    clock: Clock
    transport: object
    mode_state: StreamModeState = field(default_factory=StreamModeState)
    buffer: InputBuffer = field(default_factory=InputBuffer)
    limits: Limits = input_guard.DEFAULT_LIMITS
    lock: LockHandle | None = None


@dataclass
class TurnResult:
    status: str
    text: str = ""
    result: ChatResult | None = None


# --- 小工具 ---
def _write(io: AppIO, text: str) -> None:
    io.stdout.write(text)
    io.stdout.flush()


def _writeln(io: AppIO, text: str) -> None:
    _write(io, text + "\n")


def _write_err(io: AppIO, text: str) -> None:
    io.stderr.write(text + "\n")
    io.stderr.flush()


# --- 启动 ---
def _print_startup(io: AppIO, deps: Deps) -> None:
    _writeln(io, render.startup_block(deps.config))
    if deps.record.state is RecordState.DEGRADED_STARTUP:
        _writeln(io, render.degrade_notice(render.DegradeKind.RECORD_STARTUP))
    if deps.lock is not None and deps.lock.hint:
        _writeln(io, deps.lock.hint)


# --- 事件行 ---
def _emit_event(
    io: AppIO,
    deps: Deps,
    *,
    status: render.EventStatus,
    elapsed_ms: float,
    result: ChatResult | None = None,
    error: AppError | None = None,
    tokens_in: int = 0,
    tokens_out: int = 0,
) -> None:
    first_delta_ms: int | None = None
    if result is not None and result.first_delta_seconds is not None:
        first_delta_ms = int(round(result.first_delta_seconds * 1000))
    retries = 0
    if error is not None:
        retries = error.retries
    elif result is not None:
        retries = result.retries
    event = render.TurnEvent(
        turn=deps.session.turn_no,
        time=deps.clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
        model=deps.config.model,
        base_url_source=deps.config.base_url_source.value,
        elapsed_ms=int(round(elapsed_ms)),
        first_delta_ms=first_delta_ms,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        status=status,
        error_category=error.error_category if error is not None else None,
        error_hint=error.error_hint if error is not None else None,
        retries=retries,
    )
    _writeln(io, render.event_line(event))


# --- 单轮 ---
def handle_turn(text: str, *, io: AppIO, deps: Deps) -> TurnResult:
    """执行一轮请求；失败时先打印错误轮事件行，再把 `AppError` 上抛给 `run()`。"""
    pending: list[str] = []
    started = deps.clock.monotonic()

    def on_delta(chunk: str) -> None:
        pending.append(chunk)
        _write(io, chunk)

    def on_retry(attempt: int, delay_seconds: float) -> None:
        # 丢弃已收部分内容：显示缓冲与待落盘正文都只在成功尝试内累积
        pending.clear()
        _writeln(io, "")
        _writeln(io, render.retry_notice(attempt, delay_seconds))

    def on_degraded() -> None:
        _writeln(io, render.degrade_notice(render.DegradeKind.STREAM))

    try:
        result = llm_client.complete_turn(
            deps.session.build_messages(text),
            deps.config,
            deps.transport,
            deps.clock,
            on_delta=on_delta,
            on_retry=on_retry,
            on_degraded=on_degraded,
            mode_state=deps.mode_state,
        )
    except TurnCancelled:
        _write(io, "\n")
        _writeln(io, render.cancelled_notice())
        return TurnResult(status="cancelled")
    except AppError as error:
        _write(io, "\n")
        elapsed = deps.clock.monotonic() - started
        _emit_event(
            io,
            deps,
            status=render.EventStatus.ERROR,
            elapsed_ms=elapsed * 1000.0,
            error=error,
        )
        raise
    except Exception as exc:  # noqa: BLE001 - 兜底：退出码 1，已写记录保留
        error = AppError(
            EXIT_INTERNAL,
            CATEGORY_INTERNAL,
            f"未捕获的内部异常（{type(exc).__name__}）",
            "重试一次；若持续发生请反馈问题",
        )
        _write(io, "\n")
        elapsed = deps.clock.monotonic() - started
        _emit_event(
            io,
            deps,
            status=render.EventStatus.ERROR,
            elapsed_ms=elapsed * 1000.0,
            error=error,
        )
        raise error

    _write(io, "\n")
    elapsed = deps.clock.monotonic() - started

    # 1) 结算用量（缺失按 0 且标记不可用）
    prompt_tokens = result.usage.prompt if result.usage is not None else None
    completion_tokens = result.usage.completion if result.usage is not None else None
    delta = deps.ledger.add(prompt_tokens, completion_tokens)

    # 2) 追加上下文（仅整轮成功后）
    deps.session.append_turn(text, result.text, deps.config.model)

    # 3) 落盘（仅整轮成功后；失败转降级态，不中断会话）
    outcome = deps.record.record_turn(
        Message("user", text),
        AssistantMessage(
            content=result.text,
            model=deps.config.model,
            tokens_in=delta.prompt,
            tokens_out=delta.completion,
            usage_unavailable=result.usage_unavailable,
        ),
    )
    if outcome.notice:
        _writeln(io, outcome.notice)

    # 4) 事件行 + 5) token 行
    _emit_event(
        io,
        deps,
        status=render.EventStatus(result.status),
        elapsed_ms=result.elapsed_seconds * 1000.0,
        result=result,
        tokens_in=delta.prompt,
        tokens_out=delta.completion,
    )
    _writeln(
        io,
        render.token_line(delta, deps.ledger.totals(), result.usage_unavailable),
    )
    return TurnResult(status=result.status, text=result.text, result=result)


# --- 会话收尾 ---
def _finish(io: AppIO, deps: Deps) -> int:
    try:
        record_summary = deps.record.finalize()
    except Exception:  # noqa: BLE001 - 收尾失败不得改变退出码
        record_summary = None
    _writeln(
        io,
        render.summary(
            deps.session.completed_turns,
            deps.ledger.totals(),
            deps.ledger.has_unavailable,
            record_summary,
        ),
    )
    return 0


# --- 主循环 ---
def _dispatch_message(text: str, io: AppIO, deps: Deps) -> None:
    if deps.session.estimate_chars(text) > deps.limits.context_chars:
        _writeln(
            io,
            input_guard.context_notice(
                deps.session.estimate_chars(text), deps.limits.context_chars
            ),
        )
        return
    deps.buffer.clear()
    deps.session.begin_turn()
    _writeln(io, render.turn_banner(deps.config.model))
    handle_turn(text, io=io, deps=deps)


def run(io: AppIO, deps: Deps) -> int:
    """交互主循环；返回进程退出码（不向调用方抛异常，`BaseException` 除外）。"""
    try:
        try:
            _print_startup(io, deps)
        except Exception:  # noqa: BLE001 - 启动打印失败不阻断会话
            pass

        while True:
            _write(io, PROMPT)
            try:
                line = io.stdin.readline()
            except KeyboardInterrupt:
                return _finish(io, deps)
            if line == "":  # EOF（Ctrl+Z / 输入流结束）
                return _finish(io, deps)

            text = line.rstrip("\r\n")
            verdict = input_guard.evaluate(text, deps.buffer, deps.limits)

            if verdict.kind is VerdictKind.COMMAND:
                name = verdict.command.name if verdict.command is not None else ""
                if name == "/exit":
                    return _finish(io, deps)
                if name == "/help":
                    _writeln(io, commands.help_text())
                    continue
                if name == "/reset":
                    deps.session.reset()
                    _writeln(io, render.reset_notice())
                    continue
                continue

            if verdict.kind is VerdictKind.MESSAGE:
                _dispatch_message(verdict.text, io, deps)
                continue

            if verdict.kind is VerdictKind.RESUBMIT_BUFFER:
                _writeln(io, verdict.notice or "")
                if len(verdict.text) > deps.limits.input_chars:
                    continue  # 仍超限：再次拒绝、缓冲保持
                _dispatch_message(verdict.text, io, deps)
                continue

            # EMPTY / TOO_LONG / UNDEFINED_COMMAND
            if verdict.notice:
                _writeln(io, verdict.notice)
            continue
    except KeyboardInterrupt:
        return _finish(io, deps)
    except AppError as error:
        _write_err(io, render.error_block(error))
        return error.exit_code
    except Exception as exc:  # noqa: BLE001 - 兜底：退出码 1，已写记录保留
        error = AppError(
            EXIT_INTERNAL,
            CATEGORY_INTERNAL,
            f"未捕获的内部异常（{type(exc).__name__}）",
            "重试一次；若持续发生请反馈问题",
        )
        _write_err(io, render.error_block(error))
        return EXIT_INTERNAL
    finally:
        if deps.lock is not None:
            deps.lock.release()

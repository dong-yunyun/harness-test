"""终端呈现（MOD-012）。

只做格式化与 I/O，不含判定逻辑；关键信息以文字标注，**不依赖颜色/ANSI**（N12）。

事件行（IF-037）：
- 固定 9 键：`turn/time/model/base_url_source/elapsed_ms/first_delta_ms/tokens_in/tokens_out/status`
- 条件键：错误轮 `error_category` + `error_hint`（取自 `AppError.next_step`，与错误块同源）；
  重试轮 `retries`
- `status` 四值：ok / retry / degraded / error（优先级 error > retry > degraded > ok）
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from . import record as record_module
from .config import EffectiveConfig
from .errors import AppError
from .session import UsageDelta
from .record import RecordState, RecordSummary


class EventStatus(str, Enum):
    OK = "ok"
    RETRY = "retry"
    DEGRADED = "degraded"
    ERROR = "error"


class DegradeKind(str, Enum):
    STREAM = "stream"
    RECORD_STARTUP = "record_startup"
    RECORD_MID = "record_mid"


STREAM_DEGRADE_NOTICE = "已降级为整段输出"
USAGE_UNAVAILABLE_TEXT = "用量不可用（服务端未返回）"


def degrade_notice(
    kind: DegradeKind,
    *,
    written_turns: int = 0,
    path: Path | str | None = None,
) -> str:
    if kind is DegradeKind.STREAM:
        return STREAM_DEGRADE_NOTICE
    if kind is DegradeKind.RECORD_STARTUP:
        return record_module.RECORD_STARTUP_NOTICE
    return record_module.record_mid_notice(written_turns, path if path else "")


@dataclass
class TurnEvent:
    """单轮事件（每轮一次性，仅终端输出、不落盘）。"""

    turn: int
    time: str
    model: str
    base_url_source: str
    elapsed_ms: int
    first_delta_ms: int | None
    tokens_in: int
    tokens_out: int
    status: EventStatus | str = EventStatus.OK
    error_category: str | None = None
    error_hint: str | None = None
    retries: int = 0

    def resolved_status(self) -> str:
        status = EventStatus(self.status) if not isinstance(self.status, EventStatus) else self.status
        # 错误优先；重试次之；降级再次
        if status is EventStatus.ERROR:
            return EventStatus.ERROR.value
        if self.retries > 0:
            return EventStatus.RETRY.value
        return status.value


def _fmt_optional(value: int | None) -> str:
    return "-" if value is None else str(value)


def event_line(ev: TurnEvent) -> str:
    """`键=值` 单行；键顺序固定，便于逐字段核对。"""
    parts = [
        f"turn={ev.turn}",
        f"time={ev.time}",
        f"model={ev.model}",
        f"base_url_source={ev.base_url_source}",
        f"elapsed_ms={ev.elapsed_ms}",
        f"first_delta_ms={_fmt_optional(ev.first_delta_ms)}",
        f"tokens_in={ev.tokens_in}",
        f"tokens_out={ev.tokens_out}",
        f"status={ev.resolved_status()}",
    ]
    if ev.status is EventStatus.ERROR or ev.status == EventStatus.ERROR.value:
        parts.append(f"error_category={ev.error_category or '-'}")
        parts.append(f"error_hint={ev.error_hint or '-'}")
    if ev.retries > 0:
        parts.append(f"retries={ev.retries}")
    return "事件：" + " ".join(parts)


def token_line(
    delta: UsageDelta | None,
    totals: tuple[int, int],
    unavailable: bool,
) -> str:
    if unavailable or delta is None:
        return f"tokens: {USAGE_UNAVAILABLE_TEXT}（累计 输入 {totals[0]} / 输出 {totals[1]}）"
    return (
        f"tokens: 本轮 输入 {delta.prompt} / 输出 {delta.completion}"
        f"　累计 输入 {totals[0]} / 输出 {totals[1]}"
    )


def error_block(err: AppError) -> str:
    """三段式 + 退出码；不含密钥、不含 Authorization、不回显响应体全文。"""
    return err.render()


def startup_block(cfg: EffectiveConfig) -> str:
    """启动自检块：模型/地址/密钥来源（不打印值）/记录状态/`/help` 提示。"""
    return "\n".join(
        [
            f"模型：{cfg.model}（来源：{cfg.model_source_text}）",
            f"服务地址：{cfg.base_url}（来源：{cfg.base_url_source_text}）",
            f"密钥来源：{cfg.key_source_text}",
            "记录：默认开启（无开关；路径见退出时打印）",
            "可输入消息，输入 /help 查看命令。",
        ]
    )


def summary(
    turns: int,
    totals: tuple[int, int],
    unavailable: bool,
    record_summary: RecordSummary | None,
) -> str:
    """退出摘要：轮数 + 累计 token + 记录三态文案。"""
    total_tokens = int(totals[0]) + int(totals[1])
    first = f"会话结束：{turns} 轮，累计 {total_tokens} tokens"
    if unavailable:
        first += "（部分轮次用量不可用）"
    lines = [first]
    path = getattr(record_summary, "path", None)
    state = getattr(record_summary, "state", None)
    if record_summary is not None and state is RecordState.WRITABLE and path:
        lines.append(f"记录文件：{path}")
    elif record_summary is not None and state is RecordState.DEGRADED_MID and path:
        note = record_summary.note or f"第 {record_summary.written_turns} 轮后未再记录"
        lines.append(f"记录文件：{path}（{note}）")
    else:
        lines.append(record_module.RECORD_NO_SUMMARY)
    return "\n".join(lines)


def turn_banner(model: str) -> str:
    return f"请求中…（模型：{model}）"


def cancelled_notice() -> str:
    return "已取消本轮请求"


def reset_notice() -> str:
    return "上下文已清空（会话记录保留）"


def retry_notice(attempt: int, delay_seconds: float) -> str:
    return f"第 {attempt} 次重试，等待 {delay_seconds:g}s"

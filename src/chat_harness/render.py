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
from .session_store import SessionSnapshot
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
    *,
    snapshot: SessionSnapshot | None = None,
    persisted: bool = True,
) -> str:
    """退出摘要：轮数 + 累计 token + 会话行 + 记录三态文案。"""
    total_tokens = int(totals[0]) + int(totals[1])
    first = f"会话结束：{turns} 轮，累计 {total_tokens} tokens"
    if unavailable:
        first += "（部分轮次用量不可用）"
    if snapshot is not None:
        first += f"　会话：{snapshot.alias}（{snapshot.session_id}）"
        if not persisted:
            first += "（会话未持久化）"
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


# --- 会话（REQ-20261202-001）：启动行/列表/切换/删除/损坏/降级 ---
#: 启动会话行的三种来源（restored=恢复上次会话、created=无可用会话而新建、
#: skipped=--new-session 跳过恢复）
SESSION_KIND_RESTORED = "restored"
SESSION_KIND_CREATED = "created"
SESSION_KIND_SKIPPED = "skipped"

SNAPSHOT_DEGRADE_NOTICE = (
    "会话快照写入失败：本次运行后续不再持久化；对话与记录不受影响"
)
SWITCH_BLOCKED_NOTICE = "当前会话无法持久化，已取消切换"
NEW_BLOCKED_NOTICE = "当前会话无法持久化，已取消新建"
POINTER_FAILURE_NOTICE = "会话指针更新失败：重启后可能不会恢复到本会话（本次切换已生效）"
SESSION_STORAGE_UNAVAILABLE_NOTICE = "会话存储不可用（未注入会话存储），本命令已跳过"

SWITCH_PROMPT = "请输入要切换的会话序号或 ID（回车取消）："
DELETE_SELECT_PROMPT = "请输入要删除的序号或会话 ID（回车取消）："
CANCEL_SWITCH_NOTICE = "已取消切换"
CANCEL_DELETE_NOTICE = "已取消删除"

_ALIAS_RULES = "用法：/new [别名]，去首尾空白后 1–20 字符，允许中文/字母/数字/-/_，不得含空格或 \\ / : * ? \" < > |"


def session_line(snapshot: SessionSnapshot, kind: str = SESSION_KIND_CREATED) -> str:
    """启动会话行（设计 §4.3）。"""
    detail = f"{snapshot.alias}（{snapshot.session_id}，{snapshot.completed_turns} 轮）"
    if kind == SESSION_KIND_RESTORED:
        return f"已恢复上次会话：{detail}"
    if kind == SESSION_KIND_SKIPPED:
        return f"已跳过恢复，新建会话：{detail}"
    return f"已新建会话：{detail}"


def sessions_table(snapshots: list[SessionSnapshot], current_id: str | None) -> str:
    """编号列表：序号、当前标记、别名、会话 ID、轮次与最近使用时间。"""
    lines = [f"会话列表（共 {len(snapshots)} 个，* 为当前）："]
    for index, snapshot in enumerate(snapshots, start=1):
        mark = "*" if snapshot.session_id == current_id else " "
        lines.append(
            f"  {index:>2}  {mark} {snapshot.alias}   {snapshot.session_id}"
            f"  {snapshot.completed_turns} 轮  {snapshot.last_used_at}"
        )
    return "\n".join(lines)


def sessions_limit_notice(count: int, limit: int) -> str:
    """会话数超过建议上限时的提示（只提示、不拒绝，假设 A-08）。"""
    return (
        f"会话数较多（{count} 个，建议不超过 {limit} 个）："
        "可用 /delete 删除不再需要的会话，或用 /reset 清空上下文"
    )


def restored_context_notice(chars: int, limit: int) -> str:
    """恢复的历史超长时建议 /reset（不静默截断，§4.4）。"""
    return f"已恢复的历史较长（{chars}/{limit} 字符）：建议 /reset 清空上下文后继续"


def switch_notice(snapshot: SessionSnapshot) -> str:
    return (
        f"已切换到会话：{snapshot.alias}（{snapshot.session_id}，"
        f"{snapshot.completed_turns} 轮）；上下文与台账已恢复。"
    )


def select_prompt(purpose: str) -> str:
    return DELETE_SELECT_PROMPT if purpose == "delete" else SWITCH_PROMPT


def select_cancelled(purpose: str) -> str:
    return CANCEL_DELETE_NOTICE if purpose == "delete" else CANCEL_SWITCH_NOTICE


def invalid_ordinal_notice(key: str, total: int) -> str:
    return f"序号无效：{key}（共 {total} 个）；可用 /list 查看"


def session_not_found_notice(key: str) -> str:
    return f"会话不存在：{key}"


def switch_corrupt_notice(session_id: str, reason: str | None) -> str:
    return f"会话快照不可读：{session_id}（{reason or '原因未知'}）；未切换"


def delete_confirm_prompt(snapshot: SessionSnapshot) -> str:
    return (
        f"将删除会话：{snapshot.alias}（{snapshot.session_id}，"
        f"{snapshot.completed_turns} 轮）及其记录文件 {snapshot.session_id}.jsonl；"
        "确认删除？(y/N)"
    )


def delete_cancelled_notice(snapshot: SessionSnapshot) -> str:
    return f"已取消删除：{snapshot.alias}（{snapshot.session_id}）；未做任何改动"


def delete_result(snapshot: SessionSnapshot) -> str:
    return f"已删除会话：{snapshot.alias}（{snapshot.session_id}）"


def delete_partial_notice(records_path: str) -> str:
    return f"会话已删除，但记录文件删除失败：{records_path}；可稍后手工删除"


def delete_failed_notice(snapshot: SessionSnapshot, reason: str | None) -> str:
    return (
        f"删除失败：{snapshot.alias}（{snapshot.session_id}）"
        f"（{reason or '原因未知'}）；未做任何改动"
    )


def session_vanished_notice(snapshot: SessionSnapshot) -> str:
    return (
        f"会话不存在：{snapshot.alias}（{snapshot.session_id}）"
        "（可能已被其它实例删除）；未执行删除"
    )


def invalid_alias_notice(raw: str, reason: str | None) -> str:
    return f"别名不合法：{raw}（{reason or '原因未知'}）；{_ALIAS_RULES}；未创建会话"


def snapshot_degrade_notice() -> str:
    return SNAPSHOT_DEGRADE_NOTICE


def stale_pointer_notice(session_id: str) -> str:
    return f"上次会话不可用：{session_id}（可能已被删除）；已新建会话"


def snapshot_corrupt_notice(
    session_id: str, reason: str | None, backup: Path | str | None
) -> str:
    detail = f"会话快照不可读：{session_id}（{reason or '原因未知'}）"
    if backup:
        return f"{detail}；已另存备份 {backup}，本次新建会话"
    return f"{detail}；已新建会话"


def pointer_failure_notice() -> str:
    return POINTER_FAILURE_NOTICE


def command_arg_notice(name: str, usage: str) -> str:
    return f"命令 {name} 不接受参数（用法：{usage}）"

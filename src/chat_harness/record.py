"""会话记录落盘（MOD-011）。

三态（设计 §7.3）：
- WRITABLE：可写；每轮"临时文件 + `os.replace` 原子替换"，目标文件任意时刻是
  2×N 行的完整状态（无半行、无 user-only）。
- DEGRADED_STARTUP：启动期不可写（或替换失败且 N=0）→ 不生成文件、不给路径、不重试。
- DEGRADED_MID：替换失败且 N≥1 → 保留旧完整文件、一次性提示、之后不再写。

记录**只写不读**：本模块不提供任何把记录读回上下文的路径（CTX-5）。
序列化字段白名单：`ts/session/role/content/model`，assistant 另加 `tokens`/`usageStatus`；
不含任何密钥字段。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Callable

from .clock import Clock
from .session import Message

# --- 降级文案（与 render.degraded_notice 同源） ---
RECORD_STARTUP_NOTICE = "记录不可写：已降级为只读记录模式，本次会话不会留存"
RECORD_NO_SUMMARY = "记录：本次会话无记录留存"


def record_mid_notice(written_turns: int, path: Path | str) -> str:
    return f"记录写入失败：后续轮次不再记录；此前 {written_turns} 轮已写入 {path}"


class RecordState(str, Enum):
    WRITABLE = "writable"
    DEGRADED_STARTUP = "degraded_startup"
    DEGRADED_MID = "degraded_mid"


class OutcomeKind(str, Enum):
    WRITTEN = "written"
    SKIPPED = "skipped"
    DEGRADED = "degraded"


@dataclass(frozen=True)
class AssistantMessage:
    """用于落盘的 assistant 侧消息（含用量与模型名）。"""

    content: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    usage_unavailable: bool = False


@dataclass(frozen=True)
class WriteOutcome:
    kind: OutcomeKind
    path: Path | None
    written_turns: int
    notice: str | None = None


@dataclass(frozen=True)
class RecordSummary:
    written_turns: int
    path: Path | None
    state: RecordState
    note: str | None = None


def _iso(ts: datetime | str) -> str:
    if isinstance(ts, str):
        return ts
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def serialize_line(
    *,
    ts: datetime | str,
    session: str,
    role: str,
    content: str,
    model: str,
    tokens: dict | None = None,
    usage_unavailable: bool = False,
) -> str:
    """单行 JSON（`ensure_ascii=False`，无换行）。"""
    payload: dict[str, object] = {
        "ts": _iso(ts),
        "session": session,
        "role": role,
        "content": content,
        "model": model,
    }
    if role == "assistant":
        payload["tokens"] = {
            "in": int((tokens or {}).get("in", 0)),
            "out": int((tokens or {}).get("out", 0)),
        }
        payload["usageStatus"] = "unavailable" if usage_unavailable else "ok"
    return json.dumps(payload, ensure_ascii=False)


class RecordWriter:
    """会话记录写器；单线程，失败转降级态而不抛异常。"""

    def __init__(
        self,
        record_dir: Path,
        session_id: str,
        clock: Clock,
        *,
        replace_hook: Callable[[], None] | None = None,
        fault: Callable[[str], None] | None = None,
    ) -> None:
        self.record_dir = Path(record_dir)
        self.session_id = session_id
        self.clock = clock
        self.state = RecordState.WRITABLE
        self.lines: list[str] = []
        self.written_turns = 0
        self.target = self.record_dir / f"session-{session_id}.jsonl"
        self._replace_hook = replace_hook
        self._fault = fault

    # --- 构造 ---
    @classmethod
    def open(
        cls,
        record_dir: Path,
        session_id: str,
        clock: Clock,
        *,
        replace_hook: Callable[[], None] | None = None,
        fault: Callable[[str], None] | None = None,
    ) -> "RecordWriter":
        """创建记录目录并试写探测；失败时进入 DEGRADED_STARTUP（不抛）。"""
        writer = cls(
            record_dir,
            session_id,
            clock,
            replace_hook=replace_hook,
            fault=fault,
        )
        try:
            writer.record_dir.mkdir(parents=True, exist_ok=True)
            probe = writer.record_dir / f".probe-{session_id}.tmp"
            with open(probe, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("probe")
            probe.unlink()
        except OSError:
            writer.state = RecordState.DEGRADED_STARTUP
        return writer

    # --- 查询 ---
    @property
    def path_if_exists(self) -> Path | None:
        """只在目标文件真实存在时给出路径（WB-046）。"""
        try:
            return self.target if self.target.exists() else None
        except OSError:  # pragma: no cover - 极端文件系统错误
            return None

    # --- 落盘 ---
    def record_turn(
        self,
        user_msg: Message,
        assistant_msg: AssistantMessage,
    ) -> WriteOutcome:
        if self.state is not RecordState.WRITABLE:
            return WriteOutcome(
                OutcomeKind.SKIPPED,
                self.path_if_exists,
                self.written_turns,
                None,
            )

        ts = self.clock.now()
        assistant_line = serialize_line(
            ts=ts,
            session=self.session_id,
            role="assistant",
            content=assistant_msg.content,
            model=assistant_msg.model,
            tokens={"in": assistant_msg.tokens_in, "out": assistant_msg.tokens_out},
            usage_unavailable=assistant_msg.usage_unavailable,
        )
        user_line = serialize_line(
            ts=ts,
            session=self.session_id,
            role="user",
            content=user_msg.content,
            model=assistant_msg.model,
        )
        new_lines = list(self.lines) + [user_line, assistant_line]
        tmp = self.target.with_name(self.target.name + ".tmp")

        try:
            if self._fault is not None:
                self._fault("write")
            with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("\n".join(new_lines) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            if self._replace_hook is not None:
                self._replace_hook()
            if self._fault is not None:
                self._fault("replace")
            os.replace(tmp, self.target)
        except Exception:  # noqa: BLE001 - 任何失败都必须转降级态，不得中断会话
            self._remove_tmp(tmp)
            return self._degrade()

        self.lines = new_lines
        self.written_turns += 1
        return WriteOutcome(OutcomeKind.WRITTEN, self.target, self.written_turns, None)

    def _degrade(self) -> WriteOutcome:
        if self.written_turns == 0:
            self.state = RecordState.DEGRADED_STARTUP
            return WriteOutcome(
                OutcomeKind.DEGRADED,
                self.path_if_exists,
                0,
                RECORD_STARTUP_NOTICE,
            )
        self.state = RecordState.DEGRADED_MID
        return WriteOutcome(
            OutcomeKind.DEGRADED,
            self.path_if_exists,
            self.written_turns,
            record_mid_notice(self.written_turns, self.target),
        )

    @staticmethod
    def _remove_tmp(tmp: Path) -> None:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:  # pragma: no cover - 尽力清理，失败不影响状态机
            pass

    # --- 收尾 ---
    def finalize(self) -> RecordSummary:
        """三态收尾：可写给路径；启动期给 None；中途失败给真实路径 + N。"""
        if self.state is RecordState.WRITABLE:
            return RecordSummary(
                written_turns=self.written_turns,
                path=self.path_if_exists,
                state=self.state,
                note=None,
            )
        if self.state is RecordState.DEGRADED_MID:
            return RecordSummary(
                written_turns=self.written_turns,
                path=self.path_if_exists,
                state=self.state,
                note=f"第 {self.written_turns} 轮后未再记录",
            )
        return RecordSummary(
            written_turns=0,
            path=None,
            state=self.state,
            note=None,
        )

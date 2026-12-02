"""会话快照、上次会话指针与别名解析（MOD-016，会话层）。

职责（设计 §5.3）：
- 每个会话一份快照 `sessions/<id>.json`（10 键白名单，见 `SNAPSHOT_KEYS`）；
- 单行指针 `sessions/.last-session` 记录"上次会话"ID；
- 别名解析（ID → 别名 → 序号，别名重名按最近使用）、删除（快照 + 对应 records）；
- 快照写入一律"临时文件 + `fsync` + `os.replace`"整份替换；失败降级不抛。

不变式：
- 快照不含密钥、模型名与服务地址（C-11）；
- `records/*.jsonl` **只写不读**：本模块删除记录文件只 `unlink`，从不读取内容；
- 本模块不打印、不组 HTTP、不感知终端（呈现层负责文案）。
"""

from __future__ import annotations

import json
import os
import re
import secrets
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

from . import config
from .clock import Clock
from .session import Message, Session, UsageLedger

#: 快照版本（结构变化时递增，读侧按版本兼容）
SNAPSHOT_VERSION = 1

#: 快照 10 键白名单（顺序即落盘顺序，便于逐字段核对）
SNAPSHOT_KEYS = (
    "version",
    "sessionId",
    "alias",
    "createdAt",
    "updatedAt",
    "lastUsedAt",
    "turnNo",
    "completedTurns",
    "messages",
    "usage",
)
#: `messages[]` 仅这两个键
MESSAGE_KEYS = ("role", "content")
#: `usage` 仅这三个键
USAGE_KEYS = ("in", "out", "unavailableTurns")

#: 会话 ID：字面量 `session-` + `<YYYYMMDD-HHMMSS>` + `-<4 位小写十六进制>`
_ID_RE = re.compile(r"^session-\d{8}-\d{6}-[0-9a-f]{4}$")
_SNAPSHOT_NAME_RE = re.compile(r"^(session-\d{8}-\d{6}-[0-9a-f]{4})\.json$")

ALIAS_MAX_LENGTH = 20
_ALIAS_ALLOWED_EXTRA = ("-", "_")
#: 建议的会话数上限（假设 A-08：只提示、不硬拒绝）
RECOMMENDED_MAX_SESSIONS = 100
#: Windows 保留名（别名不落文件名，仍按假设 A-01 拒绝）
_RESERVED_NAMES = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{index}" for index in range(1, 10)}
    | {f"lpt{index}" for index in range(1, 10)}
)


class OutcomeKind(str, Enum):
    """`StoreOutcome.kind` 的七个取值（唯一失败分类，不新增退出码）。"""

    OK = "ok"
    NOT_FOUND = "not_found"
    INVALID_ALIAS = "invalid_alias"
    INVALID_ORDINAL = "invalid_ordinal"
    CORRUPT = "corrupt"
    WRITE_FAILED = "write_failed"
    PARTIAL_DELETE = "partial_delete"


@dataclass(frozen=True)
class SessionSnapshot:
    """单会话快照（内存形态）；字段与 10 键白名单一一对应。"""

    session_id: str
    alias: str
    created_at: str
    updated_at: str
    last_used_at: str
    turn_no: int = 0
    completed_turns: int = 0
    messages: tuple[Message, ...] = ()
    in_total: int = 0
    out_total: int = 0
    unavailable_turns: int = 0


@dataclass(frozen=True)
class StoreOutcome:
    """会话存储操作结果；`kind` 是唯一分类，`reason` 只给技术原因（文案由呈现层拼）。"""

    kind: str
    snapshot: SessionSnapshot | None = None
    reason: str | None = None
    next_step: str | None = None

    @property
    def ok(self) -> bool:
        return self.kind == OutcomeKind.OK


def _iso(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def validate_alias(raw: str) -> tuple[bool, str | None]:
    """别名校验（纯函数）：返回 `(是否合法, 不合法原因)`。

    规则（假设 A-01）：去首尾空白后 1–20 字符；允许中文/字母/数字/`-`/`_`；
    拒绝空格、`\\ / : * ? " < > |`、控制字符、`.`/`..` 与 Windows 保留名。
    """
    if raw is None:
        return False, "别名为空"
    text = str(raw).strip()
    if not text:
        return False, "别名为空"
    if len(text) > ALIAS_MAX_LENGTH:
        return False, f"超出 {ALIAS_MAX_LENGTH} 字符上限（实际 {len(text)}）"
    if text in (".", ".."):
        return False, "不能是 . 或 .."
    stem = text.split(".", 1)[0].lower()
    if stem in _RESERVED_NAMES:
        return False, "是 Windows 保留名"
    for char in text:
        if char.isalnum() or char in _ALIAS_ALLOWED_EXTRA:
            continue
        if ord(char) < 0x20 or ord(char) == 0x7F:
            return False, "含控制字符"
        return False, f"含不允许的字符 {char!r}（允许中文/字母/数字/-/_）"
    return True, None


def record_session_id(session_id: str) -> str:
    """快照 ID → `RecordWriter` 的会话号（剥离字面量 `session-` 前缀）。"""
    if session_id.startswith("session-"):
        return session_id[len("session-") :]
    return session_id


def apply(snapshot: SessionSnapshot, session: Session, ledger: UsageLedger) -> None:
    """把快照装回内存会话与台账（切换/启动恢复共用）。"""
    session.messages = [Message(message.role, message.content) for message in snapshot.messages]
    session.turn_no = int(snapshot.turn_no)
    session.completed_turns = int(snapshot.completed_turns)
    # 台账通过公开方法装回：累计值覆盖、逐轮增量清空（快照只存累计）
    ledger.restore(snapshot.in_total, snapshot.out_total, snapshot.unavailable_turns)


def snapshot_of(
    session: Session,
    ledger: UsageLedger,
    *,
    base: SessionSnapshot,
    now: datetime,
) -> SessionSnapshot:
    """由当前内存状态生成快照（保留创建时间与别名，刷新更新/最近使用时间）。"""
    stamp = _iso(now)
    return replace(
        base,
        updated_at=stamp,
        last_used_at=stamp,
        turn_no=int(session.turn_no),
        completed_turns=int(session.completed_turns),
        messages=tuple(Message(message.role, message.content) for message in session.messages),
        in_total=int(ledger.in_total),
        out_total=int(ledger.out_total),
        unavailable_turns=int(ledger.unavailable_turns),
    )


class SessionStore:
    """会话快照目录的读写入口；所有失败以 `StoreOutcome` 返回，不抛。"""

    def __init__(self, sessions_dir: Path, records_dir: Path, clock: Clock) -> None:
        self.sessions_dir = Path(sessions_dir)
        self.records_dir = Path(records_dir)
        self.clock = clock
        #: 本次运行是否已发生过快照写失败（降级后不再重试，只提示一次）
        self.degraded = False

    # --- 路径 ---
    @property
    def pointer_path(self) -> Path:
        return self.sessions_dir / config.LAST_SESSION_FILENAME

    def snapshot_path(self, session_id: str) -> Path:
        return self.sessions_dir / f"{session_id}.json"

    def records_path(self, session_id: str) -> Path:
        return self.records_dir / f"{session_id}.jsonl"

    # --- 新建 ---
    def new(self, alias: str | None = None) -> StoreOutcome:
        """分配 ID、落盘空白快照并写指针；写失败时仍返回内存快照（kind=write_failed）。"""
        if alias is not None:
            ok, reason = validate_alias(alias)
            if not ok:
                return StoreOutcome(OutcomeKind.INVALID_ALIAS, reason=reason, next_step=alias)
        alias_text = alias.strip() if alias is not None else self._next_alias()
        moment = self.clock.now()
        session_id = self._allocate_id(moment)
        snapshot = SessionSnapshot(
            session_id=session_id,
            alias=alias_text,
            created_at=_iso(moment),
            updated_at=_iso(moment),
            last_used_at=_iso(moment),
        )
        outcome = self.save(snapshot)
        self.set_current(session_id)
        if outcome.ok:
            return StoreOutcome(OutcomeKind.OK, snapshot, None, None)
        return StoreOutcome(OutcomeKind.WRITE_FAILED, snapshot, outcome.reason, outcome.next_step)

    def _allocate_id(self, moment: datetime) -> str:
        stamp = moment.strftime("%Y%m%d-%H%M%S")
        for _ in range(20):
            candidate = f"session-{stamp}-{secrets.token_hex(2)}"
            if not self.snapshot_path(candidate).exists() and not self.records_path(candidate).exists():
                return candidate
        return f"session-{stamp}-{secrets.token_hex(4)}"

    def _next_alias(self) -> str:
        used = {snapshot.alias for snapshot in self.list_sessions()}
        index = 1
        while f"会话{index}" in used:
            index += 1
        return f"会话{index}"

    # --- 读取 ---
    def load(self, session_id: str) -> StoreOutcome:
        """读单会话快照；不存在 → not_found，内容不合法 → corrupt（带技术原因）。"""
        path = self.snapshot_path(session_id)
        if not _ID_RE.match(session_id):
            return StoreOutcome(OutcomeKind.NOT_FOUND, None, "会话 ID 不合法", session_id)
        try:
            raw = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return StoreOutcome(OutcomeKind.NOT_FOUND, None, "快照不存在", session_id)
        except OSError:
            return StoreOutcome(OutcomeKind.CORRUPT, None, "快照无法读取", session_id)
        try:
            payload = json.loads(raw)
        except ValueError:
            return StoreOutcome(OutcomeKind.CORRUPT, None, "快照不是合法 JSON", session_id)
        snapshot, reason = self._parse(payload, session_id)
        if snapshot is None:
            return StoreOutcome(OutcomeKind.CORRUPT, None, reason, session_id)
        return StoreOutcome(OutcomeKind.OK, snapshot)

    def list_sessions(self, *, with_messages: bool = False) -> list[SessionSnapshot]:
        """列出全部会话，按 `last_used_at` 降序（同值再按 `updated_at`、ID 升序）。

        默认只保留元数据（不把全量消息留在内存，供 `/list` 使用）；损坏快照跳过。
        """
        snapshots: list[SessionSnapshot] = []
        try:
            entries = list(self.sessions_dir.iterdir())
        except OSError:
            return snapshots
        for entry in entries:
            match = _SNAPSHOT_NAME_RE.match(entry.name)
            if match is None:
                continue
            outcome = self.load(match.group(1))
            if not outcome.ok or outcome.snapshot is None:
                continue
            snapshot = outcome.snapshot
            if not with_messages:
                snapshot = replace(snapshot, messages=())
            snapshots.append(snapshot)
        snapshots.sort(key=lambda item: item.session_id)
        snapshots.sort(key=lambda item: item.updated_at, reverse=True)
        snapshots.sort(key=lambda item: item.last_used_at, reverse=True)
        return snapshots

    def resolve(self, key: str) -> StoreOutcome:
        """解析目标会话：**ID 精确 → 别名（含纯数字别名，最近使用）→ 数字序号**（1 起）。

        顺序与设计 §5.3 一致：先做 ID 精确匹配，再按别名匹配（纯数字别名同样参与），
        仅当没有同名别名时才把纯数字解释为 `list_sessions()` 的序号。因此 `/new 2`
        建出的别名 `2` 不会被序号分支遮蔽，`/switch 2` 命中该别名。
        """
        text = str(key).strip()
        if not text:
            return StoreOutcome(OutcomeKind.NOT_FOUND, None, "目标为空", text)
        if _ID_RE.match(text):
            return self.load(text)
        snapshots = self.list_sessions()
        match = next(
            (snapshot for snapshot in snapshots if snapshot.alias == text),
            None,
        )
        if match is not None:
            return self.load(match.session_id)
        if text.isdigit():
            index = int(text)
            if not 1 <= index <= len(snapshots):
                return StoreOutcome(OutcomeKind.INVALID_ORDINAL, None, text, str(len(snapshots)))
            return self.load(snapshots[index - 1].session_id)
        return StoreOutcome(OutcomeKind.NOT_FOUND, None, text, text)

    # --- 写入 ---
    def save(self, snapshot: SessionSnapshot) -> StoreOutcome:
        """原子落盘（`<id>.json.<pid>.tmp` + `fsync` + `os.replace`）；失败降级不抛。"""
        if self.degraded:
            return StoreOutcome(OutcomeKind.WRITE_FAILED, snapshot, "本次运行已降级", None)
        path = self.snapshot_path(snapshot.session_id)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        try:
            self.sessions_dir.mkdir(parents=True, exist_ok=True)
            text = json.dumps(self._payload(snapshot), ensure_ascii=False, indent=2) + "\n"
            with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
        except (OSError, TypeError, ValueError):
            self.degraded = True
            self._remove(tmp)
            return StoreOutcome(OutcomeKind.WRITE_FAILED, snapshot, "快照写入失败", None)
        return StoreOutcome(OutcomeKind.OK, snapshot)

    def set_current(self, session_id: str) -> StoreOutcome:
        """原子写 `.last-session`（单行 ID）；失败返回 write_failed，不抛。"""
        path = self.pointer_path
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        try:
            self.sessions_dir.mkdir(parents=True, exist_ok=True)
            with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(f"{session_id}\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
        except OSError:
            self._remove(tmp)
            return StoreOutcome(OutcomeKind.WRITE_FAILED, None, "会话指针写入失败", None)
        return StoreOutcome(OutcomeKind.OK)

    def current(self) -> str | None:
        """读"上次会话"指针；缺失/损坏/非法 → None（启动回退新建）。"""
        try:
            text = self.pointer_path.read_text(encoding="utf-8")
        except OSError:
            return None
        session_id = text.strip()
        return session_id if _ID_RE.match(session_id) else None

    # --- 删除与隔离 ---
    def delete(self, session_id: str) -> StoreOutcome:
        """删除快照与对应 records（`unlink`，**不读取记录内容**）。"""
        path = self.snapshot_path(session_id)
        if not path.exists():
            return StoreOutcome(OutcomeKind.NOT_FOUND, None, "快照不存在", session_id)
        try:
            path.unlink()
        except OSError:
            return StoreOutcome(OutcomeKind.WRITE_FAILED, None, "快照删除失败", session_id)
        partial = False
        records = self.records_path(session_id)
        try:
            if records.exists():
                records.unlink()
        except OSError:
            partial = True
        if self.current() == session_id:
            try:
                self.pointer_path.unlink()
            except OSError:
                pass
        if partial:
            return StoreOutcome(OutcomeKind.PARTIAL_DELETE, None, str(records), session_id)
        return StoreOutcome(OutcomeKind.OK)

    def quarantine(self, session_id: str) -> Path | None:
        """把损坏快照另存为 `<id>.json.corrupt-<stamp>` 保留现场；失败返回 None。"""
        path = self.snapshot_path(session_id)
        stamp = self.clock.now().strftime("%Y%m%d-%H%M%S")
        target = path.with_name(f"{path.name}.corrupt-{stamp}")
        try:
            os.replace(path, target)
        except OSError:
            return None
        return target

    # --- 序列化 ---
    @staticmethod
    def _payload(snapshot: SessionSnapshot) -> dict[str, object]:
        return {
            "version": SNAPSHOT_VERSION,
            "sessionId": snapshot.session_id,
            "alias": snapshot.alias,
            "createdAt": snapshot.created_at,
            "updatedAt": snapshot.updated_at,
            "lastUsedAt": snapshot.last_used_at,
            "turnNo": int(snapshot.turn_no),
            "completedTurns": int(snapshot.completed_turns),
            "messages": [
                {"role": message.role, "content": message.content}
                for message in snapshot.messages
            ],
            "usage": {
                "in": int(snapshot.in_total),
                "out": int(snapshot.out_total),
                "unavailableTurns": int(snapshot.unavailable_turns),
            },
        }

    @staticmethod
    def _parse(payload: object, session_id: str) -> tuple[SessionSnapshot | None, str | None]:
        if not isinstance(payload, dict):
            return None, "快照不是 JSON 对象"
        if set(payload) != set(SNAPSHOT_KEYS):
            return None, "快照字段集不符合 10 键白名单"
        if payload.get("sessionId") != session_id:
            return None, "快照会话 ID 与文件名不一致"
        alias = payload.get("alias")
        if not isinstance(alias, str) or not alias.strip():
            return None, "别名缺失"
        messages_raw = payload.get("messages")
        if not isinstance(messages_raw, list):
            return None, "messages 不是数组"
        messages: list[Message] = []
        for item in messages_raw:
            if not isinstance(item, dict) or set(item) != set(MESSAGE_KEYS):
                return None, "messages 元素不符合 role/content 白名单"
            role, content = item.get("role"), item.get("content")
            if not isinstance(role, str) or not isinstance(content, str):
                return None, "messages 元素类型不符"
            messages.append(Message(role, content))
        usage = payload.get("usage")
        if not isinstance(usage, dict) or set(usage) != set(USAGE_KEYS):
            return None, "usage 字段不符合白名单"
        try:
            snapshot = SessionSnapshot(
                session_id=session_id,
                alias=alias,
                created_at=str(payload.get("createdAt")),
                updated_at=str(payload.get("updatedAt")),
                last_used_at=str(payload.get("lastUsedAt")),
                turn_no=int(payload.get("turnNo")),
                completed_turns=int(payload.get("completedTurns")),
                messages=tuple(messages),
                in_total=int(usage.get("in")),
                out_total=int(usage.get("out")),
                unavailable_turns=int(usage.get("unavailableTurns")),
            )
        except (TypeError, ValueError):
            return None, "计数字段不是整数"
        return snapshot, None

    @staticmethod
    def _remove(path: Path) -> None:
        try:
            if path.exists():
                path.unlink()
        except OSError:  # pragma: no cover - 尽力清理，失败不影响状态机
            pass

"""第二实例提示锁（MOD-015）。

`.active-session.lock` **仅用于第二实例提示，不阻断**：
- 首实例 `created=True`；
- 第二实例 `created=False` 并给出提示文案（含占用者会话 ID 与 PID）；
- 退出时**只删自己创建的锁**（不删他人的）；切换会话时只改**自己创建的**锁内容；
- 创建/改写失败（目录只读）视为无锁、仅跳过提示，不抛、不阻断会话。

锁内容（设计 §5.2）：第一行当前会话 ID，第二行进程 PID。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

LOCK_FILENAME = ".active-session.lock"
HINT_TEMPLATE = (
    "提示：检测到另一个会话正在使用同一记录目录（会话 {session}，PID {pid}）。"
    "本会话继续运行；同一会话勿多开（后写覆盖先写），两会话记录为各自独立的文件。"
)
_UNKNOWN_SESSION = "未知会话"
_UNKNOWN_PID = "未知"


@dataclass
class LockHandle:
    created: bool
    hint: str | None
    path: Path
    session_id: str = ""

    def release(self) -> None:
        """只删本实例创建的锁；删除失败不抛。"""
        if not self.created:
            return
        self.created = False
        try:
            self.path.unlink()
        except OSError:  # pragma: no cover - 权限/竞态下的尽力清理
            pass

    def rewrite(self, session_id: str) -> None:
        """切换会话后改写锁内容；只改自己创建的锁，失败不抛。"""
        self.session_id = session_id
        if not self.created:
            return
        try:
            self.path.write_bytes(_payload(session_id))
        except OSError:  # pragma: no cover - 写入失败不影响会话
            pass


def _payload(session_id: str) -> bytes:
    return f"{session_id}\n{os.getpid()}\n".encode("utf-8")


def _parse_owner(path: Path) -> tuple[str, str]:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return _UNKNOWN_SESSION, _UNKNOWN_PID
    session = lines[0].strip() if lines else ""
    pid = lines[1].strip() if len(lines) > 1 else ""
    return session or _UNKNOWN_SESSION, pid or _UNKNOWN_PID


def acquire(record_dir: Path, session_id: str) -> LockHandle:
    path = Path(record_dir) / LOCK_FILENAME
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        owner, pid = _parse_owner(path)
        return LockHandle(
            created=False,
            hint=HINT_TEMPLATE.format(session=owner, pid=pid),
            path=path,
            session_id=owner,
        )
    except OSError:
        # 目录不可写等场景：视为无锁，仅跳过提示
        return LockHandle(created=False, hint=None, path=path)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(_payload(session_id))
    except OSError:  # pragma: no cover - 写入失败不影响会话
        pass
    return LockHandle(created=True, hint=None, path=path, session_id=session_id)

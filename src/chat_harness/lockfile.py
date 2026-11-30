"""第二实例提示锁（MOD-015）。

`.active-session.lock` **仅用于第二实例提示，不阻断**：
- 首实例 `created=True`；
- 第二实例 `created=False` 并给出提示文案；
- 退出时**只删自己创建的锁**（不删他人的）；
- 创建失败（目录只读）视为无锁、仅跳过提示，不抛、不阻断会话。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

LOCK_FILENAME = ".active-session.lock"
HINT_TEMPLATE = (
    "提示：检测到另一个会话正在使用同一记录目录（{session}）。"
    "本会话继续运行；两会话记录为各自独立的文件。"
)


@dataclass
class LockHandle:
    created: bool
    hint: str | None
    path: Path

    def release(self) -> None:
        """只删本实例创建的锁；删除失败不抛。"""
        if not self.created:
            return
        self.created = False
        try:
            self.path.unlink()
        except OSError:  # pragma: no cover - 权限/竞态下的尽力清理
            pass


def acquire(record_dir: Path, session_id: str) -> LockHandle:
    path = Path(record_dir) / LOCK_FILENAME
    payload = f"{session_id}\n{os.getpid()}\n".encode("utf-8")
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        existing = ""
        try:
            existing = path.read_text(encoding="utf-8", errors="replace").splitlines()[0]
        except (OSError, IndexError):
            existing = "未知会话"
        return LockHandle(
            created=False,
            hint=HINT_TEMPLATE.format(session=existing or "未知会话"),
            path=path,
        )
    except OSError:
        # 目录不可写等场景：视为无锁，仅跳过提示
        return LockHandle(created=False, hint=None, path=path)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
    except OSError:  # pragma: no cover - 写入失败不影响会话
        pass
    return LockHandle(created=True, hint=None, path=path)

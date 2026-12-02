"""MOD-015 第二实例提示锁（WB-055、WB-056；REQ-20261202-001 契约变更后）。

变更点（设计 §5.2）：锁内容为"当前会话 ID + PID"；切换会话时只改**自己创建的**锁。
"""

from __future__ import annotations

import os
from pathlib import Path

from chat_harness import lockfile

SESSION_A = "session-20261202-120000-aaaa"
SESSION_B = "session-20261202-130000-bbbb"


def _lock_lines(record_dir: Path) -> list[str]:
    return (record_dir / lockfile.LOCK_FILENAME).read_text(encoding="utf-8").splitlines()


# --- WB-055：首实例 created=True；第二实例 created=False + hint（含会话 ID 与 PID） ---
def test_wb055_two_instances(record_dir: Path) -> None:
    record_dir.mkdir(parents=True)
    first = lockfile.acquire(record_dir, SESSION_A)
    assert first.created is True
    assert first.hint is None
    assert (record_dir / lockfile.LOCK_FILENAME).exists()
    assert _lock_lines(record_dir) == [SESSION_A, str(os.getpid())]

    second = lockfile.acquire(record_dir, SESSION_B)
    assert second.created is False
    assert second.hint is not None
    assert "另一个会话" in second.hint
    assert SESSION_A in second.hint  # 提示包含占用者会话 ID
    assert str(os.getpid()) in second.hint

    # 第二实例释放不得删除他人锁
    second.release()
    assert (record_dir / lockfile.LOCK_FILENAME).exists()

    first.release()
    assert not (record_dir / lockfile.LOCK_FILENAME).exists()


def test_wb055_release_is_idempotent(record_dir: Path) -> None:
    record_dir.mkdir(parents=True)
    handle = lockfile.acquire(record_dir, SESSION_A)
    handle.release()
    handle.release()  # 二次释放不抛
    assert not handle.path.exists()


# --- WB-056：锁创建失败不抛、不阻断会话 ---
def test_wb056_lock_creation_failure_is_silent(tmp_path: Path) -> None:
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x", encoding="utf-8")
    handle = lockfile.acquire(blocker, SESSION_A)
    assert handle.created is False
    assert handle.hint is None
    handle.release()  # 不抛


# --- 切换改写：只改自己创建的锁 ---
def test_rewrite_updates_own_lock_content(record_dir: Path) -> None:
    record_dir.mkdir(parents=True)
    handle = lockfile.acquire(record_dir, SESSION_A)
    handle.rewrite(SESSION_B)
    assert handle.session_id == SESSION_B
    assert _lock_lines(record_dir) == [SESSION_B, str(os.getpid())]


def test_rewrite_does_not_touch_foreign_lock(record_dir: Path) -> None:
    record_dir.mkdir(parents=True)
    first = lockfile.acquire(record_dir, SESSION_A)
    second = lockfile.acquire(record_dir, SESSION_B)
    assert second.created is False
    second.rewrite(SESSION_B)
    assert _lock_lines(record_dir) == [SESSION_A, str(os.getpid())]  # 他人锁不变
    first.release()

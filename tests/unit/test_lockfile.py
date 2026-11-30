"""MOD-015 第二实例提示锁（WB-055、WB-056）。"""

from __future__ import annotations

from pathlib import Path

from chat_harness import lockfile


# --- WB-055：首实例 created=True；第二实例 created=False + hint；release 不删他人锁 ---
def test_wb055_two_instances(record_dir: Path) -> None:
    record_dir.mkdir(parents=True)
    first = lockfile.acquire(record_dir, "20261130-140000-aaaa")
    assert first.created is True
    assert first.hint is None
    assert (record_dir / lockfile.LOCK_FILENAME).exists()

    second = lockfile.acquire(record_dir, "20261130-140000-bbbb")
    assert second.created is False
    assert second.hint is not None
    assert "另一个会话" in second.hint

    # 第二实例释放不得删除他人锁
    second.release()
    assert (record_dir / lockfile.LOCK_FILENAME).exists()

    first.release()
    assert not (record_dir / lockfile.LOCK_FILENAME).exists()


def test_wb055_release_is_idempotent(record_dir: Path) -> None:
    record_dir.mkdir(parents=True)
    handle = lockfile.acquire(record_dir, "s1")
    handle.release()
    handle.release()  # 二次释放不抛
    assert not handle.path.exists()


# --- WB-056：锁创建失败不抛、不阻断会话 ---
def test_wb056_lock_creation_failure_is_silent(tmp_path: Path) -> None:
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x", encoding="utf-8")
    handle = lockfile.acquire(blocker, "s1")
    assert handle.created is False
    assert handle.hint is None
    handle.release()  # 不抛

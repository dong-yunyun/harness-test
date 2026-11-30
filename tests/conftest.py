"""共享测试夹具：把 `tests/` 加入 sys.path，并提供桩服务、临时记录目录、假时钟等。

`tmp_path` 被本文件覆盖：pytest 默认的 basetemp 位于系统临时目录的共享子目录
（`<tmp>/pytest-of-<user>`），在受限（write-restricted）执行环境下可能因残留目录 ACL
而无法读写；这里改为**每次用例新建独立临时目录**，保证离线、可重复、互不干扰。
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_DIR.parent

# 覆盖率数据文件默认落在项目根，在只读/受限执行环境（如需求流程的沙箱化 `req_verify`）
# 下无法写入；这里提前把它重定向到系统临时目录。必须在 pytest-cov 启动 coverage 之前
# 生效，所以放在 conftest 模块顶层（pytest 在 pytest_load_initial_conftests 阶段就导入它）。
# 显式设置过 COVERAGE_FILE 时尊重外部配置。
os.environ.setdefault(
    "COVERAGE_FILE", str(Path(tempfile.gettempdir()) / "chat-harness.coverage")
)

if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from support import drivers, stub_server  # noqa: E402

FALLBACK_TMP_ROOT = REPO_ROOT / ".pytest-tmp"


def _new_case_dir() -> Path:
    """为单个用例新建独立临时目录。

    注意：**不要用 `tempfile.mkdtemp`**。它在 Windows 上会创建"仅所有者"的受保护 DACL，
    丢掉父目录的继承 ACE；在受限执行环境（如把构建/测试命令放进沙箱运行）里，沙箱授予
    临时根目录的继承写权限因此丢失，导致目录内任何写入都 `PermissionError`。
    `Path.mkdir()` 使用默认权限、继承父目录 DACL，因此两种环境都可用。
    """
    bases = [Path(tempfile.gettempdir()), FALLBACK_TMP_ROOT]
    last_error: OSError | None = None
    for base in bases:
        try:
            base.mkdir(parents=True, exist_ok=True)
        except OSError as exc:  # pragma: no cover - 极端环境
            last_error = exc
            continue
        for _ in range(10):
            candidate = base / f"chat-harness-case-{uuid.uuid4().hex[:10]}"
            try:
                candidate.mkdir()
                return candidate
            except FileExistsError:  # pragma: no cover - 名字冲突
                continue
            except OSError as exc:
                last_error = exc
                break
    raise RuntimeError(f"无法创建临时目录：{last_error}")


@pytest.fixture()
def tmp_path() -> Iterator[Path]:
    path = _new_case_dir()
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


@pytest.fixture()
def record_dir(tmp_path: Path) -> Path:
    return tmp_path / "records"


@pytest.fixture()
def clock() -> drivers.FakeClock:
    return drivers.FakeClock()


@pytest.fixture()
def make_stub() -> Iterator[object]:
    """工厂夹具：`make_stub(plan)` 启动桩，测试结束统一关闭。"""
    handles: list[stub_server.StubHandle] = []

    def _make(plan: stub_server.StubPlan | None = None) -> stub_server.StubHandle:
        handle = stub_server.start(plan)
        handles.append(handle)
        return handle

    yield _make
    for handle in handles:
        handle.close()


@pytest.fixture()
def simple_stub(make_stub: object) -> stub_server.StubHandle:
    """默认桩：每轮回 2 段 SSE + usage。"""
    plan = stub_server.StubPlan(
        turns=[stub_server.sse_turn(["你好，", "这是测试回复。"])],
        repeat_last=True,
    )
    return make_stub(plan)  # type: ignore[operator]

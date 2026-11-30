"""共享测试夹具：把 `tests/` 加入 sys.path，并提供桩服务、临时记录目录、假时钟等。"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from support import drivers, stub_server  # noqa: E402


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

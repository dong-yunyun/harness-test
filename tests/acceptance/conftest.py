"""验收测试夹具（tests/acceptance）。

共用能力在 `tests/support/acceptance.py`；这里只做夹具与默认剧本收敛，
不引入新的产品行为，也不修改被测实现。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from support import acceptance as acc, stub_server


@pytest.fixture()
def run_harness(tmp_path: Path):
    """返回 `run(lines, ...)`：默认把记录目录与本地配置指向本用例临时目录。"""

    def _run(lines, **kwargs):
        return acc.run_harness(tmp_path, lines, **kwargs)

    return _run


@pytest.fixture()
def ok_stub(make_stub) -> stub_server.StubHandle:
    """正常桩：每轮两段 SSE + usage（11/7）。"""
    return make_stub(acc.simple_plan())

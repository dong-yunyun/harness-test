"""测试基础设施：pytest 引导插件（由 `pyproject.toml` 的 `addopts` 以 `-p` 加载）。

作用：`--cov` 模式下 coverage 默认把数据文件写到**当前工作目录**（`.coverage`）。
在本项目要求支持的「只读 / 受限执行环境」（例如需求流程把构建与测试命令放进沙箱执行）里，
工作目录不可写会导致 `DataError: unable to open database file`，让单测命令失败。

必须在 pytest-cov 的 `pytest_load_initial_conftests`（`tryfirst`）之前生效，因此不能用
`conftest.py`，只能用 `-p` 提前加载的插件模块。

已显式设置 `COVERAGE_FILE` 时尊重外部配置，不覆盖。
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def _redirect() -> None:
    if os.environ.get("COVERAGE_FILE"):
        return
    try:
        target = Path(tempfile.gettempdir()) / "chat-harness.coverage"
    except OSError:  # pragma: no cover - 极端环境
        return
    os.environ["COVERAGE_FILE"] = str(target)


_redirect()

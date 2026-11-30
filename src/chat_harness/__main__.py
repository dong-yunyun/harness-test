"""模块入口（MOD-001）：`python -m chat_harness`。

把进程退出码原样作为解释器返回值。
"""

from __future__ import annotations

from .cli import main

if __name__ == "__main__":  # pragma: no cover - 入口行
    raise SystemExit(main())

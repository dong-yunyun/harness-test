"""可注入时钟（MOD-014）。

产品只使用系统时钟 `Clock`；`FakeClock` 供测试零等待验证重试间隔与超时判定
（设计 §1.2「测试钩子只作为构造函数参数存在，产品不提供任何开关/环境变量」）。
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone


class Clock:
    """系统时钟：真实时间与真实等待。"""

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(float(seconds))


class FakeClock(Clock):
    """虚拟时钟：`sleep` 只记录调用序列并推进虚拟时间，不真实等待。

    - `sleep_calls`：按调用顺序记录每次等待秒数（WB-054 断言 [1.0, 2.0]）。
    - `interrupt_on_sleep`：置真后 `sleep` 抛 `KeyboardInterrupt`，用于验证
      重试等待中 Ctrl+C 的取消路径（WB-029 / ST-20）。
    """

    def __init__(
        self,
        advance_on_sleep: bool = True,
        start: float = 0.0,
        wall: datetime | None = None,
    ) -> None:
        self._monotonic = float(start)
        self._wall = wall or datetime(2026, 1, 1, tzinfo=timezone.utc)
        self._advance_on_sleep = advance_on_sleep
        self.sleep_calls: list[float] = []
        self.interrupt_on_sleep = False

    def now(self) -> datetime:
        return self._wall

    def monotonic(self) -> float:
        return self._monotonic

    def sleep(self, seconds: float) -> None:
        seconds = float(seconds)
        self.sleep_calls.append(seconds)
        if self.interrupt_on_sleep:
            raise KeyboardInterrupt
        if self._advance_on_sleep:
            self.advance(seconds)

    def advance(self, seconds: float) -> None:
        seconds = float(seconds)
        self._monotonic += seconds
        self._wall = self._wall + timedelta(seconds=seconds)

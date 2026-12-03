"""会话上下文与用量台账（MOD-008）。

- 上下文只在内存：进程退出即丢弃；**代码中不存在"读取记录进上下文"的路径**（CTX-5）。
- `append_turn` 只在整轮成功后追加，失败/取消轮不追加。
- `UsageLedger`：缺失用量按 0 计入且 `has_unavailable=True`，累计只加可见值。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Message:
    role: str
    content: str


@dataclass(frozen=True)
class UsageDelta:
    """本轮用量增量；`unavailable` 表示服务端未返回（按 0 计入）。"""

    prompt: int
    completion: int
    unavailable: bool


class Session:
    """内存会话：消息列表 + 轮次计数 + 上下文估算。

    构造关键字参数仅供恢复（切换/启动恢复）使用；方法签名与方法内的判定口径不变。
    """

    def __init__(
        self,
        *,
        messages: list[Message] | tuple[Message, ...] = (),
        turn_no: int = 0,
        completed_turns: int = 0,
    ) -> None:
        self.messages: list[Message] = list(messages)
        #: 已开始的轮次（进入请求即 +1；重试不重复计）
        self.turn_no = int(turn_no)
        #: 已完成的轮次（整轮成功后 +1，退出摘要使用）
        self.completed_turns = int(completed_turns)

    def begin_turn(self) -> int:
        """进入一轮请求：轮号 +1（设计 ST-13；重试不重复计）。"""
        self.turn_no += 1
        return self.turn_no

    def append_turn(self, user_text: str, assistant_text: str, model: str) -> None:
        """整轮成功后追加 user/assistant 两条（顺序固定）。"""
        self.messages.append(Message("user", user_text))
        self.messages.append(Message("assistant", assistant_text))
        self.completed_turns += 1

    def build_messages(self, next_user_text: str) -> list[Message]:
        """历史 + 当前输入（顺序固定 user/assistant 交替）。"""
        return list(self.messages) + [Message("user", next_user_text)]

    def estimate_chars(self, next_user_text: str) -> int:
        """历史 content 字符数之和 + 当前输入字符数（Unicode 字符数）。"""
        return sum(len(msg.content) for msg in self.messages) + len(next_user_text)

    def reset(self) -> None:
        """清空上下文；轮次计数属会话统计、不清零；输入缓冲不受影响。"""
        self.messages.clear()


@dataclass
class UsageLedger:
    """逐轮与累计用量；缺失轮次按 0 计入并打标。"""

    in_total: int = 0
    out_total: int = 0
    unavailable_turns: int = 0
    _deltas: list[UsageDelta] = field(default_factory=list, repr=False)

    def add(self, prompt: int | None, completion: int | None) -> UsageDelta:
        unavailable = prompt is None or completion is None
        prompt_value = int(prompt) if isinstance(prompt, int) else 0
        completion_value = int(completion) if isinstance(completion, int) else 0
        delta = UsageDelta(prompt_value, completion_value, unavailable)
        self.in_total += prompt_value
        self.out_total += completion_value
        if unavailable:
            self.unavailable_turns += 1
        self._deltas.append(delta)
        return delta

    def restore(self, in_total: int, out_total: int, unavailable_turns: int) -> None:
        """用快照里的累计值重置台账（切换 / 启动恢复的唯一入口）。

        快照只保存累计值、不保存逐轮增量，所以恢复时同时清空 `_deltas`，保证
        `totals()` 与 `deltas` 口径一致。私有字段只在类内清理，调用方
        （`session_store.apply`）不再直接触碰 `_deltas`。
        """
        self.in_total = int(in_total)
        self.out_total = int(out_total)
        self.unavailable_turns = int(unavailable_turns)
        self._deltas.clear()

    def totals(self) -> tuple[int, int]:
        return self.in_total, self.out_total

    @property
    def has_unavailable(self) -> bool:
        return self.unavailable_turns > 0

    @property
    def deltas(self) -> tuple[UsageDelta, ...]:
        return tuple(self._deltas)

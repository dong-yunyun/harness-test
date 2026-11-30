"""输入守卫与输入缓冲（MOD-010）。

判定优先级（设计 §7.6，互斥且穷尽）：
1. 输入缓冲非空 → 原样重新提交（**优先于空输入判定**）
2. 空白输入（缓冲为空）→ 空输入提示
3. 长度 > 4000 → 拒绝并保留原文（不静默截断）
4. 以 `/` 开头 → 三命令 / 未定义命令
5. 其余 → 普通消息

长度按 `len()`（Unicode 字符数）计算，不是字节数；超长优先于命令判定。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from . import commands

#: 单条消息字符上限（设计 §12.3 局限常量）
LIMIT_INPUT_CHARS = 4000
#: 上下文字符上限（历史 + 当前）
LIMIT_CONTEXT_CHARS = 32000


class VerdictKind(str, Enum):
    RESUBMIT_BUFFER = "resubmit_buffer"
    EMPTY = "empty"
    TOO_LONG = "too_long"
    UNDEFINED_COMMAND = "undefined_command"
    COMMAND = "command"
    MESSAGE = "message"


@dataclass(frozen=True)
class Limits:
    input_chars: int = LIMIT_INPUT_CHARS
    context_chars: int = LIMIT_CONTEXT_CHARS


DEFAULT_LIMITS = Limits()


@dataclass
class Verdict:
    kind: VerdictKind
    text: str
    notice: str | None = None
    command: commands.Command | None = None

    @property
    def is_message(self) -> bool:
        return self.kind is VerdictKind.MESSAGE


class InputBuffer:
    """被拒绝的超长输入暂存；`/reset` 不清空（与上下文无关）。"""

    def __init__(self) -> None:
        self._text: str | None = None

    def set(self, text: str) -> None:
        self._text = text

    def clear(self) -> None:
        self._text = None

    @property
    def is_empty(self) -> bool:
        return self._text is None

    @property
    def text(self) -> str:
        return self._text or ""


EMPTY_NOTICE = "输入为空，未发送。可输入 /help"
UNDEFINED_COMMAND_NOTICE = "不支持的命令，可用命令见 /help"


def too_long_notice(length: int, limit: int, text: str) -> str:
    """超长拒绝提示：给出上限与实际字数，并回显原文全文（不截断）。"""
    return (
        f"上限 {limit}，实际 {length} 字符，未发送；回车可原样重新提交\n"
        f"原文回显：{text}"
    )


def resubmit_notice(length: int, limit: int, over_limit: bool) -> str:
    notice = f"已原样重新提交保留内容（{length} 字符）"
    if over_limit:
        notice += f"；上限 {limit}，实际 {length} 字符，未发送；回车可原样重新提交"
    return notice


def context_notice(chars: int, limit: int) -> str:
    return f"上下文超出上限（{chars}/{limit} 字符）：建议 /reset 清空上下文后重新提问"


def evaluate(
    line: str,
    buffer: InputBuffer,
    limits: Limits | None = None,
) -> Verdict:
    """对一行输入给出判定；不打印、不改缓冲（发送时才清空，见 ST-13）。"""
    limits = limits or DEFAULT_LIMITS
    if line.strip() == "":
        # 缓冲优先于"空输入"判定：缓冲非空时回车 = 原样重新提交（ST-07 / WB-037）。
        # 非空的新输入不触发缓冲重提，直接按普通消息处理（DTC-008 ③）。
        if not buffer.is_empty:
            text = buffer.text
            over_limit = len(text) > limits.input_chars
            return Verdict(
                VerdictKind.RESUBMIT_BUFFER,
                text,
                resubmit_notice(len(text), limits.input_chars, over_limit),
            )
        return Verdict(VerdictKind.EMPTY, "", EMPTY_NOTICE)
    if len(line) > limits.input_chars:
        buffer.set(line)
        return Verdict(
            VerdictKind.TOO_LONG,
            line,
            too_long_notice(len(line), limits.input_chars, line),
        )
    if line.startswith("/"):
        command = commands.parse(line)
        if command is None:
            return Verdict(VerdictKind.UNDEFINED_COMMAND, line, UNDEFINED_COMMAND_NOTICE)
        return Verdict(VerdictKind.COMMAND, line, None, command)
    return Verdict(VerdictKind.MESSAGE, line, None)

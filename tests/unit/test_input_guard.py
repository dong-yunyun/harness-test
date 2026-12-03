"""MOD-010 输入守卫与输入缓冲（WB-037～WB-040）。"""

from __future__ import annotations

import pytest

from chat_harness import input_guard
from chat_harness.input_guard import InputBuffer, Limits, VerdictKind, evaluate

LIMITS = Limits()


# --- WB-037：缓冲非空 + 输入为空 → RESUBMIT（优先级高于 EMPTY） ---
def test_wb037_buffer_wins_over_empty() -> None:
    buffer = InputBuffer()
    long_text = "首" + "x" * 3999 + "尾"  # 4001 字符
    buffer.set(long_text)
    verdict = evaluate("", buffer, LIMITS)
    assert verdict.kind is VerdictKind.RESUBMIT_BUFFER
    assert verdict.text == long_text
    assert "已原样重新提交保留内容（4001 字符）" in (verdict.notice or "")
    assert "上限 4000" in (verdict.notice or "")


def test_wb037_resubmit_accepted_when_within_limit() -> None:
    buffer = InputBuffer()
    buffer.set("短消息")
    verdict = evaluate("", buffer, LIMITS)
    assert verdict.kind is VerdictKind.RESUBMIT_BUFFER
    assert verdict.text == "短消息"
    assert "已原样重新提交保留内容（3 字符）" in (verdict.notice or "")
    assert "上限" not in (verdict.notice or "")


# --- WB-038：缓冲为空 + 空/纯空白 → EMPTY ---
@pytest.mark.parametrize("line", ["", " ", "\t", "   \t  "])
def test_wb038_empty(line: str) -> None:
    verdict = evaluate(line, InputBuffer(), LIMITS)
    assert verdict.kind is VerdictKind.EMPTY
    assert verdict.notice == "输入为空，未发送。可输入 /help"


# --- WB-039：4000 → MESSAGE，4001 → TOO_LONG；CJK/emoji 按字符计 ---
def test_wb039_length_boundary() -> None:
    buffer = InputBuffer()
    ok = "汉" * 4000
    verdict = evaluate(ok, buffer, LIMITS)
    assert verdict.kind is VerdictKind.MESSAGE
    assert buffer.is_empty

    too_long = "汉" * 4001
    verdict = evaluate(too_long, buffer, LIMITS)
    assert verdict.kind is VerdictKind.TOO_LONG
    assert buffer.text == too_long
    assert "上限 4000，实际 4001 字符，未发送" in (verdict.notice or "")
    assert too_long in (verdict.notice or "")  # 原文全文回显


def test_wb039_emoji_counts_as_characters() -> None:
    buffer = InputBuffer()
    verdict = evaluate("🙂" * 4001, buffer, LIMITS)
    assert verdict.kind is VerdictKind.TOO_LONG


# --- WB-040：未定义斜杠 vs 控制命令 vs 普通消息（含注入串） ---
@pytest.mark.parametrize(
    "line, kind",
    [
        ("/tmp", VerdictKind.UNDEFINED_COMMAND),
        ("/help", VerdictKind.COMMAND),
        ("/reset", VerdictKind.COMMAND),
        ("/exit", VerdictKind.COMMAND),
        ("/new 工作", VerdictKind.COMMAND),
        ("/list", VerdictKind.COMMAND),
        ("/switch 生活", VerdictKind.COMMAND),
        ("/delete 2", VerdictKind.COMMAND),
        ("测试; rm -rf C:\\temp", VerdictKind.MESSAGE),
        ("$(whoami)", VerdictKind.MESSAGE),
        ("a | b", VerdictKind.MESSAGE),
    ],
)
def test_wb040_dispatch(line: str, kind: VerdictKind) -> None:
    verdict = evaluate(line, InputBuffer(), LIMITS)
    assert verdict.kind is kind
    assert verdict.text == line  # 内容原样，不改写


def test_wb040_undefined_command_notice() -> None:
    verdict = evaluate("/delete_all", InputBuffer(), LIMITS)
    assert verdict.kind is VerdictKind.UNDEFINED_COMMAND
    assert verdict.notice == "不支持的命令，可用命令见 /help"


# --- 缓冲与上下文提示 ---
def test_buffer_helpers() -> None:
    buffer = InputBuffer()
    assert buffer.is_empty
    buffer.set("x")
    assert not buffer.is_empty
    assert buffer.text == "x"
    buffer.clear()
    assert buffer.is_empty
    assert buffer.text == ""


def test_too_long_precedes_command_detection() -> None:
    buffer = InputBuffer()
    verdict = evaluate("/" + "a" * 4000, buffer, LIMITS)
    assert verdict.kind is VerdictKind.TOO_LONG


def test_context_notice_text() -> None:
    notice = input_guard.context_notice(32001, 32000)
    assert "上下文超出上限" in notice
    assert "/reset" in notice

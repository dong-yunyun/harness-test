"""MOD-009 命令表与帮助（WB-034～WB-036；REQ-20261202-001 契约变更后）。

变更点（设计 §5.3）：命令从三个扩到七个（新增 /new、/list、/switch、/delete），
`parse` 由"整行精确匹配"改为"命令 + 参数"（首个空白切分，兼容全角空格）；
`/help` 无参行为不变，带参数时由 app 提示"不接受参数"。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from chat_harness import commands

FOUR_SESSION_COMMANDS = ("/new", "/list", "/switch", "/delete")


# --- WB-034：命令名精确匹配；大小写敏感；前后空格切分 ---
@pytest.mark.parametrize(
    "line, expected, arg",
    [
        ("/help", "/help", ""),
        ("/reset", "/reset", ""),
        ("/exit", "/exit", ""),
        ("/new", "/new", ""),
        ("/list", "/list", ""),
        ("/switch", "/switch", ""),
        ("/delete", "/delete", ""),
        ("/switch 生活", "/switch", "生活"),
        ("/delete 2", "/delete", "2"),
        ("/new 工作", "/new", "工作"),
        ("/new\u3000工作", "/new", "工作"),  # 全角空格切分
        ("/help ", "/help", ""),  # 尾随空白不改变命令
        ("/switch  生活", "/switch", "生活"),  # 多空白折叠
        ("/HELP", None, None),
        ("/Help", None, None),
        (" /help", None, None),  # 前导空格不当命令（输入守卫也不会走到这里）
    ],
)
def test_wb034_command_and_argument(line: str, expected: str | None, arg: str | None) -> None:
    command = commands.parse(line)
    assert (command.name if command else None) == expected
    if command is not None:
        assert command.arg == arg


# --- WB-036：`/`、`//`、`/tmp` 等未定义形态返回 None；/help extra 是"命令 + 参数" ---
@pytest.mark.parametrize("line", ["/", "//", "/tmp", "/usage", "/clear", "/model", "/rename"])
def test_wb036_undefined_forms(line: str) -> None:
    assert commands.parse(line) is None


def test_wb036_help_with_extra_argument_is_parsed_with_arg() -> None:
    command = commands.parse("/help extra")
    assert command is not None and command.name == "/help" and command.arg == "extra"
    assert commands.spec_for("/help") is not None
    assert commands.spec_for("/help").accepts_arg is False  # 由 app 提示"不接受参数"


# --- WB-035：help_text 与 COMMANDS 同源，覆盖七命令与四参数 ---
def test_wb035_help_text_contents() -> None:
    text = commands.help_text()
    for spec in commands.COMMANDS:
        assert spec.name in text
        assert spec.summary in text
    for flag in ("--model", "--base-url", "--help", "--new-session"):
        assert flag in text
    for name in ("DEEPSEEK_API_KEY", "DEEPSEEK_MODEL", "DEEPSEEK_BASE_URL"):
        assert name in text


def test_wb035_help_lists_four_session_commands_and_no_extra_commands() -> None:
    text = commands.help_text()
    for name in FOUR_SESSION_COMMANDS:
        assert name in text
    for forbidden in ("/usage", "/clear", "/rename", "/session", "记录开关"):
        assert forbidden not in text


def test_wb035_commands_is_single_source() -> None:
    names = [spec.name for spec in commands.COMMANDS]
    assert names == ["/help", "/reset", "/exit", "/new", "/list", "/switch", "/delete"]
    text = commands.help_text()
    # 帮助文本中每个命令只来自 COMMANDS 表（用法行以命令名开头）
    for name in names:
        assert text.count(name) >= 1


def test_wb035_readme_covers_same_parameters() -> None:
    readme = Path(__file__).resolve().parents[2] / "README.md"
    text = readme.read_text(encoding="utf-8")
    for token in ("DEEPSEEK_API_KEY", "DEEPSEEK_MODEL", "DEEPSEEK_BASE_URL"):
        assert token in text
    for flag in ("--model", "--base-url", "--help", "--new-session"):
        assert flag in text
    for name in ("/help", "/reset", "/exit", *FOUR_SESSION_COMMANDS):
        assert name in text
    # README 零明文密钥（允许 `sk-****` 脱敏形态）
    assert re.search(r"(?<![A-Za-z0-9_\-])sk-[A-Za-z0-9_\-]+", text) is None


def test_parse_empty_line() -> None:
    assert commands.parse("") is None
    assert commands.parse("   ") is None

"""MOD-009 命令表与帮助（WB-034～WB-036）。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from chat_harness import commands


# --- WB-034：三命令精确匹配；大小写/前后空格/带参数不匹配 ---
@pytest.mark.parametrize(
    "line, expected",
    [
        ("/help", "/help"),
        ("/reset", "/reset"),
        ("/exit", "/exit"),
        ("/HELP", None),
        ("/Help", None),
        (" /help", None),
        ("/help ", None),
        ("/help extra", None),
        ("/reset now", None),
    ],
)
def test_wb034_exact_match(line: str, expected: str | None) -> None:
    command = commands.parse(line)
    assert (command.name if command else None) == expected


# --- WB-036：`/`、`//`、`/help extra`、`/HELP` 均返回 None ---
@pytest.mark.parametrize("line", ["/", "//", "/help extra", "/HELP", "/tmp"])
def test_wb036_undefined_forms(line: str) -> None:
    assert commands.parse(line) is None


# --- WB-035：help_text 与 COMMANDS 同源，覆盖三命令与三参数 ---
def test_wb035_help_text_contents() -> None:
    text = commands.help_text()
    for spec in commands.COMMANDS:
        assert spec.name in text
        assert spec.summary in text
    assert "--model" in text
    assert "--base-url" in text
    assert "--help" in text
    assert "DEEPSEEK_API_KEY" in text
    assert "DEEPSEEK_MODEL" in text
    assert "DEEPSEEK_BASE_URL" in text


def test_wb035_help_has_no_record_switch_or_delete_command() -> None:
    text = commands.help_text()
    assert "记录开关" not in text
    assert "删除" not in text
    assert "/usage" not in text
    assert "/delete" not in text
    assert "/clear" not in text


def test_wb035_commands_is_single_source() -> None:
    names = [spec.name for spec in commands.COMMANDS]
    assert names == ["/help", "/reset", "/exit"]
    text = commands.help_text()
    # 帮助文本中每个命令只来自 COMMANDS 表
    for name in names:
        assert text.count(name) >= 1


def test_wb035_readme_covers_same_parameters() -> None:
    readme = Path(__file__).resolve().parents[2] / "README.md"
    text = readme.read_text(encoding="utf-8")
    for token in ("DEEPSEEK_API_KEY", "DEEPSEEK_MODEL", "DEEPSEEK_BASE_URL"):
        assert token in text
    for flag in ("--model", "--base-url", "--help"):
        assert flag in text
    for name in ("/help", "/reset", "/exit"):
        assert name in text
    # README 零明文密钥（允许 `sk-****` 脱敏形态）
    assert re.search(r"(?<![A-Za-z0-9_\-])sk-[A-Za-z0-9_\-]+", text) is None


def test_parse_empty_line() -> None:
    assert commands.parse("") is None


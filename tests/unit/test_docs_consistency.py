"""TP-033 文档契约一致性：README.md 与 AGENTS.md 必须与命令/目录/删除语义同步。

缺任一项即失败（设计 §5.1 FP-011 / REQ-005）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FOUR_COMMANDS = ("/new", "/list", "/switch", "/delete")


def _read(name: str) -> str:
    return (PROJECT_ROOT / name).read_text(encoding="utf-8")


@pytest.mark.parametrize("doc", ["README.md", "AGENTS.md"])
def test_tp033_four_session_commands_documented(doc: str) -> None:
    text = _read(doc)
    for name in FOUR_COMMANDS:
        assert name in text, f"{doc} 缺少命令 {name}"


@pytest.mark.parametrize("doc", ["README.md", "AGENTS.md"])
def test_tp033_sessions_directory_documented(doc: str) -> None:
    text = _read(doc)
    assert "sessions" in text, f"{doc} 未说明会话快照目录"
    # `.harness\sessions\`（或正斜杠写法）必须出现，指明默认落盘位置
    assert ".harness\\sessions" in text or ".harness/sessions" in text
    assert ".last-session" in text


@pytest.mark.parametrize("doc", ["README.md", "AGENTS.md"])
def test_tp033_delete_also_removes_records_documented(doc: str) -> None:
    text = _read(doc)
    assert "records 一并删除" in text, f"{doc} 未说明删除会话会连带删除记录文件"
    assert "不可恢复" in text, f"{doc} 未警示删除不可恢复"


@pytest.mark.parametrize("doc", ["README.md", "AGENTS.md"])
def test_tp033_new_session_flag_documented(doc: str) -> None:
    text = _read(doc)
    assert "--new-session" in text


def test_tp033_readme_records_no_record_switch() -> None:
    text = _read("README.md")
    assert "记录开关" not in text or "无开关" in text
    for forbidden in ("/rename", "/session ", "/clear"):
        assert forbidden not in text

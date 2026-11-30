"""MOD-003 统一脱敏（WB-007～WB-009）。"""

from __future__ import annotations

import io

import pytest

from chat_harness import redact


# --- WB-007：单处/多处替换；幂等 ---
def test_wb007_single_and_multiple() -> None:
    assert redact.redact("key=sk-abcdef123456") == "key=sk-****"
    text = redact.redact("a sk-111111 b sk-222222 c")
    assert text == "a sk-**** b sk-**** c"


@pytest.mark.parametrize(
    "source",
    [
        "sk-abcdef123456",
        "sk-ABCDEF_123456-xyz",
        "前缀 sk-abc 后缀",
    ],
)
def test_wb007_idempotent(source: str) -> None:
    once = redact.redact(source)
    assert once == redact.redact(once)
    assert "sk-****" in once


# --- WB-008：sk- 后为空 / 已脱敏 / 普通 sk 文本 ---
@pytest.mark.parametrize(
    "source, expected",
    [
        ("sk-", "sk-"),
        ("sk-****", "sk-****"),
        ("sk", "sk"),
        ("task-done", "task-done"),
        ("risk-analysis", "risk-analysis"),
    ],
)
def test_wb008_edge_forms_untouched(source: str, expected: str) -> None:
    assert redact.redact(source) == expected


# --- WB-009：密钥跨 write 块边界不泄漏半截 ---
def test_wb009_split_across_write_calls() -> None:
    raw = io.StringIO()
    writer = redact.RedactingWriter(raw)
    writer.write("key is sk-")
    writer.write("abcdef123456")
    writer.write("\n")
    writer.flush()
    assert raw.getvalue() == "key is sk-****\n"


def test_wb009_split_on_prefix_only() -> None:
    raw = io.StringIO()
    writer = redact.RedactingWriter(raw)
    writer.write("value s")
    writer.write("k-999888777")
    writer.flush()
    assert raw.getvalue() == "value sk-****"


def test_wb009_pending_tail_flushed_on_flush() -> None:
    raw = io.StringIO()
    writer = redact.RedactingWriter(raw)
    writer.write("tail s")
    assert raw.getvalue() == "tail "  # 尾部被扣住
    writer.flush()
    assert raw.getvalue() == "tail s"


def test_writer_returns_length_and_passes_through_attrs() -> None:
    raw = io.StringIO()
    writer = redact.RedactingWriter(raw)
    assert writer.write("abc") == 3
    assert writer.raw is raw
    assert writer.getvalue() == "abc"
    writer.close()

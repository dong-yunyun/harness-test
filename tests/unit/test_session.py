"""MOD-008 会话上下文与用量台账（WB-030～WB-033）。"""

from __future__ import annotations

from chat_harness.session import Message, Session, UsageLedger


# --- WB-030：append 顺序与 reset ---
def test_wb030_append_order_and_reset() -> None:
    session = Session()
    session.append_turn("问题一", "回答一", "deepseek-flash")
    session.append_turn("问题二", "回答二", "deepseek-flash")
    assert [m.role for m in session.messages] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]
    assert [m.content for m in session.messages] == ["问题一", "回答一", "问题二", "回答二"]
    session.reset()
    assert session.messages == []
    assert session.completed_turns == 2  # 轮次计数属会话统计，不清零


def test_build_messages_appends_current_user_text() -> None:
    session = Session()
    session.append_turn("A", "B", "m")
    messages = session.build_messages("C")
    assert [m.content for m in messages] == ["A", "B", "C"]
    assert messages[-1] == Message("user", "C")
    # 不修改内部历史
    assert len(session.messages) == 2


def test_begin_turn_counts_started_turns_only() -> None:
    session = Session()
    assert session.begin_turn() == 1
    assert session.begin_turn() == 2
    assert session.turn_no == 2
    assert session.completed_turns == 0


# --- WB-031：上下文估算边界 32000 / 32001 ---
def test_wb031_estimate_chars_boundary() -> None:
    session = Session()
    session.append_turn("a" * 100, "b" * 100, "m")
    assert session.estimate_chars("c" * 10) == 210
    assert session.estimate_chars("x" * 31800) == 32000  # 通过（守卫为 >）
    assert session.estimate_chars("x" * 31801) == 32001  # 拒绝


# --- WB-032：缺失用量按 0 且打标；部分缺失 ---
def test_wb032_missing_usage() -> None:
    ledger = UsageLedger()
    delta = ledger.add(None, None)
    assert (delta.prompt, delta.completion, delta.unavailable) == (0, 0, True)
    assert ledger.totals() == (0, 0)
    assert ledger.has_unavailable is True

    delta2 = ledger.add(12, 34)
    assert (delta2.prompt, delta2.completion, delta2.unavailable) == (12, 34, False)
    assert ledger.totals() == (12, 34)
    assert ledger.unavailable_turns == 1


def test_wb032_partial_none_counts_as_zero() -> None:
    ledger = UsageLedger()
    delta = ledger.add(5, None)
    assert (delta.prompt, delta.completion, delta.unavailable) == (5, 0, True)
    assert ledger.totals() == (5, 0)


def test_ledger_without_missing_usage() -> None:
    ledger = UsageLedger()
    ledger.add(1, 2)
    ledger.add(3, 4)
    assert ledger.has_unavailable is False
    assert ledger.totals() == (4, 6)
    assert [d.prompt for d in ledger.deltas] == [1, 3]


# --- WB-033：大数值不截断 ---
def test_wb033_large_values_not_truncated() -> None:
    ledger = UsageLedger()
    ledger.add(9_999_999, 9_999_999)
    assert ledger.totals() == (9_999_999, 9_999_999)


# --- F-012：恢复走公开方法，累计值覆盖且逐轮增量清空 ---
def test_usage_ledger_restore_replaces_totals_and_clears_deltas() -> None:
    ledger = UsageLedger()
    ledger.add(1, 2)
    ledger.add(None, None)
    assert ledger.deltas != ()

    ledger.restore(120, 340, 2)

    assert ledger.totals() == (120, 340)
    assert ledger.unavailable_turns == 2
    assert ledger.has_unavailable is True
    assert ledger.deltas == ()  # 逐轮增量不跨进程保存

    # 恢复后继续累加仍从快照累计值起算
    ledger.add(5, 6)
    assert ledger.totals() == (125, 346)
    assert ledger.unavailable_turns == 2

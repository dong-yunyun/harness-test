"""MOD-012 终端呈现（WB-047～WB-049）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from chat_harness import render
from chat_harness.session_store import SessionSnapshot
from chat_harness.config import Source
from chat_harness.errors import classify, Phase
from chat_harness.record import RecordState, RecordSummary
from chat_harness.session import UsageDelta
from support import drivers

FIXED_KEYS = [
    "turn",
    "time",
    "model",
    "base_url_source",
    "elapsed_ms",
    "first_delta_ms",
    "tokens_in",
    "tokens_out",
    "status",
]


def _event(**overrides: object) -> render.TurnEvent:
    base: dict[str, object] = {
        "turn": 1,
        "time": "2026-12-01T00:00:00Z",
        "model": "deepseek-flash",
        "base_url_source": "默认配置",
        "elapsed_ms": 812,
        "first_delta_ms": 210,
        "tokens_in": 18,
        "tokens_out": 61,
        "status": render.EventStatus.OK,
    }
    base.update(overrides)
    return render.TurnEvent(**base)  # type: ignore[arg-type]


def _fields(line: str) -> dict[str, str]:
    return drivers.event_fields(line)


# --- WB-047：固定键集 + 条件键 + status 四值 ---
def test_wb047_ok_event_fixed_keys() -> None:
    fields = _fields(render.event_line(_event()))
    for key in FIXED_KEYS:
        assert key in fields
    assert fields["status"] == "ok"
    assert "error_category" not in fields
    assert "error_hint" not in fields
    assert "retries" not in fields
    assert list(fields) == FIXED_KEYS


def test_wb047_retry_event_has_retries() -> None:
    fields = _fields(render.event_line(_event(status=render.EventStatus.RETRY, retries=2)))
    assert fields["status"] == "retry"
    assert fields["retries"] == "2"
    assert "error_category" not in fields


def test_wb047_degraded_event() -> None:
    fields = _fields(render.event_line(_event(status=render.EventStatus.DEGRADED)))
    assert fields["status"] == "degraded"


def test_wb047_error_event_has_category_and_hint() -> None:
    error = classify(429, b"", Phase.READ)
    fields = _fields(
        render.event_line(
            _event(
                status=render.EventStatus.ERROR,
                error_category=error.error_category,
                error_hint=error.error_hint,
            )
        )
    )
    assert fields["status"] == "error"
    assert fields["error_category"] == error.error_category
    assert fields["error_hint"] == error.next_step
    assert "sk-" not in render.event_line(
        _event(status=render.EventStatus.ERROR, error_category=error.error_category, error_hint=error.error_hint)
    )


def test_wb047_status_priority_error_over_retry_over_degraded() -> None:
    error_event = _event(status=render.EventStatus.ERROR, retries=2)
    assert error_event.resolved_status() == "error"
    retry_event = _event(status=render.EventStatus.DEGRADED, retries=1)
    assert retry_event.resolved_status() == "retry"
    degraded_event = _event(status=render.EventStatus.DEGRADED, retries=0)
    assert degraded_event.resolved_status() == "degraded"
    ok_event = _event()
    assert ok_event.resolved_status() == "ok"


# --- WB-048：错误块三段式与摘要三态 ---
def test_wb048_error_block_sections() -> None:
    for error in (
        classify(401, b"", Phase.READ),
        classify(500, b"", Phase.READ),
        classify(None, None, Phase.CONNECT),
    ):
        text = render.error_block(error)
        assert "错误类别：" in text
        assert "原因：" in text
        assert "下一步：" in text
        assert f"退出码：{error.exit_code}" in text


def test_wb048_hint_and_block_share_source() -> None:
    error = classify(503, b"", Phase.READ)
    assert error.next_step in render.error_block(error)


def test_wb048_summary_three_states(tmp_path: Path) -> None:
    writable = RecordSummary(
        written_turns=2,
        path=tmp_path / "session.jsonl",
        state=RecordState.WRITABLE,
    )
    text = render.summary(2, (18, 61), False, writable)
    assert "会话结束：2 轮，累计 79 tokens" in text
    assert "记录文件：" in text

    startup = RecordSummary(0, None, RecordState.DEGRADED_STARTUP)
    text = render.summary(0, (0, 0), False, startup)
    assert "本次会话无记录留存" in text
    assert "记录文件：" not in text

    mid = RecordSummary(2, tmp_path / "session.jsonl", RecordState.DEGRADED_MID, "第 2 轮后未再记录")
    text = render.summary(4, (30, 40), False, mid)
    assert "第 2 轮后未再记录" in text
    assert "记录文件：" in text


# --- WB-049：0 轮摘要与不可用标注 ---
def test_wb049_zero_turn_summary() -> None:
    summary = RecordSummary(0, None, RecordState.WRITABLE)
    text = render.summary(0, (0, 0), False, summary)
    assert "会话结束：0 轮，累计 0 tokens" in text
    assert "部分轮次用量不可用" not in text


def test_wb049_unavailable_annotation_only_when_flagged() -> None:
    summary = RecordSummary(1, None, RecordState.WRITABLE)
    with_flag = render.summary(1, (5, 5), True, summary)
    assert "部分轮次用量不可用" in with_flag
    without_flag = render.summary(1, (5, 5), False, summary)
    assert "部分轮次用量不可用" not in without_flag


# --- token 行 ---
def test_token_line_normal() -> None:
    delta = UsageDelta(prompt=18, completion=61, unavailable=False)
    text = render.token_line(delta, (18, 61), False)
    assert "tokens: 本轮 输入 18 / 输出 61" in text
    assert "累计 输入 18 / 输出 61" in text


def test_token_line_unavailable() -> None:
    delta = UsageDelta(prompt=0, completion=0, unavailable=True)
    text = render.token_line(delta, (0, 0), True)
    assert "用量不可用（服务端未返回）" in text


# --- 启动块 ---
def test_startup_block_contents() -> None:
    cfg = drivers.make_config(
        model="deepseek-flash",
        base_url="http://127.0.0.1:9/v1",
        model_source=Source.ENV,
        base_url_source=Source.ENV,
        key_source=Source.FILE,
    )
    text = render.startup_block(cfg)
    assert "模型：deepseek-flash（来源：环境变量 DEEPSEEK_MODEL）" in text
    assert "服务地址：http://127.0.0.1:9/v1（来源：环境变量 DEEPSEEK_BASE_URL）" in text
    assert "记录：默认开启（无开关" in text
    assert "/help" in text
    assert "sk-" not in text
    assert "密钥来源：本地配置" in text


# --- 降级文案 ---
def test_degrade_notices(tmp_path: Path) -> None:
    assert render.degrade_notice(render.DegradeKind.STREAM) == "已降级为整段输出"
    assert "记录不可写" in render.degrade_notice(render.DegradeKind.RECORD_STARTUP)
    mid = render.degrade_notice(
        render.DegradeKind.RECORD_MID, written_turns=2, path=tmp_path / "x.jsonl"
    )
    assert "此前 2 轮已写入" in mid


@pytest.mark.parametrize("delay", [1.0, 2.0])
def test_retry_notice(delay: float) -> None:
    text = render.retry_notice(1 if delay == 1.0 else 2, delay)
    assert "次重试" in text
    assert "等待" in text


# --- 会话呈现（REQ-20261202-001）：启动行/列表/切换/删除/损坏/降级 ---
def _snapshot(session_id: str = "session-20261202-120000-ab12", alias: str = "工作", turns: int = 2) -> SessionSnapshot:
    return SessionSnapshot(
        session_id=session_id,
        alias=alias,
        created_at="2026-12-02T12:00:00Z",
        updated_at="2026-12-02T12:05:00Z",
        last_used_at="2026-12-02T12:05:00Z",
        completed_turns=turns,
    )


def test_session_lines() -> None:
    snapshot = _snapshot()
    assert render.session_line(snapshot, render.SESSION_KIND_RESTORED) == (
        "已恢复上次会话：工作（session-20261202-120000-ab12，2 轮）"
    )
    assert render.session_line(snapshot, render.SESSION_KIND_SKIPPED) == (
        "已跳过恢复，新建会话：工作（session-20261202-120000-ab12，2 轮）"
    )
    assert render.session_line(snapshot) == (
        "已新建会话：工作（session-20261202-120000-ab12，2 轮）"
    )


def test_sessions_table_marks_current() -> None:
    current = _snapshot()
    other = _snapshot("session-20261202-115900-77aa", "生活", 0)
    text = render.sessions_table([current, other], current.session_id)
    assert "会话列表（共 2 个，* 为当前）：" in text
    assert "* 工作" in text
    assert "  生活" in text
    assert "session-20261202-115900-77aa" in text
    assert "2026-12-02T12:05:00Z" in text


def test_switch_notice_and_prompts() -> None:
    snapshot = _snapshot()
    assert render.switch_notice(snapshot) == (
        "已切换到会话：工作（session-20261202-120000-ab12，2 轮）；上下文与台账已恢复。"
    )
    assert render.select_prompt("switch") == render.SWITCH_PROMPT
    assert render.select_prompt("delete") == render.DELETE_SELECT_PROMPT
    assert render.select_cancelled("switch") == render.CANCEL_SWITCH_NOTICE
    assert render.select_cancelled("delete") == render.CANCEL_DELETE_NOTICE
    assert render.invalid_ordinal_notice("9", 2) == "序号无效：9（共 2 个）；可用 /list 查看"
    assert render.session_not_found_notice("abc") == "会话不存在：abc"


def test_delete_texts() -> None:
    snapshot = _snapshot()
    prompt = render.delete_confirm_prompt(snapshot)
    assert "将删除会话：工作（session-20261202-120000-ab12，2 轮）" in prompt
    assert "及其记录文件 session-20261202-120000-ab12.jsonl" in prompt
    assert "确认删除？(y/N)" in prompt
    assert render.delete_cancelled_notice(snapshot) == (
        "已取消删除：工作（session-20261202-120000-ab12）；未做任何改动"
    )
    assert render.delete_result(snapshot) == "已删除会话：工作（session-20261202-120000-ab12）"
    assert "可稍后手工删除" in render.delete_partial_notice("C:/x/session.jsonl")
    assert "未做任何改动" in render.delete_failed_notice(snapshot, "占用")
    assert "未执行删除" in render.session_vanished_notice(snapshot)


def test_corrupt_and_degrade_texts() -> None:
    assert "会话快照不可读：session-x（截断）" in render.switch_corrupt_notice("session-x", "截断")
    assert "原因未知" in render.switch_corrupt_notice("session-x", None)
    assert "已另存备份" in render.snapshot_corrupt_notice("session-x", "坏", Path("C:/b"))
    assert "已新建会话" in render.snapshot_corrupt_notice("session-x", "坏", None)
    assert "上次会话不可用" in render.stale_pointer_notice("session-x")
    assert render.snapshot_degrade_notice() == render.SNAPSHOT_DEGRADE_NOTICE
    assert render.pointer_failure_notice() == render.POINTER_FAILURE_NOTICE
    assert render.SWITCH_BLOCKED_NOTICE == "当前会话无法持久化，已取消切换"
    assert render.NEW_BLOCKED_NOTICE == "当前会话无法持久化，已取消新建"
    assert "不接受参数" in render.command_arg_notice("/help", "/help")
    assert "别名不合法：x" in render.invalid_alias_notice("x", "为空")


def test_summary_with_session_and_persistence_flag() -> None:
    summary = RecordSummary(2, Path("C:/x/session.jsonl"), RecordState.WRITABLE)
    text = render.summary(2, (6, 8), False, summary, snapshot=_snapshot(), persisted=True)
    assert "会话：工作（session-20261202-120000-ab12）" in text
    assert "未持久化" not in text
    degraded = render.summary(2, (6, 8), False, summary, snapshot=_snapshot(), persisted=False)
    assert "（会话未持久化）" in degraded

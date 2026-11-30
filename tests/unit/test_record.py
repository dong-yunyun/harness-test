"""MOD-011 会话记录落盘与三态降级（WB-041～WB-046）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from chat_harness.clock import FakeClock
from chat_harness.record import (
    AssistantMessage,
    OutcomeKind,
    RecordState,
    RecordWriter,
    serialize_line,
)
from chat_harness.session import Message

SESSION = "20261130-140000-ab12"


def _writer(record_dir: Path, **kwargs: object) -> RecordWriter:
    return RecordWriter.open(record_dir, SESSION, FakeClock(), **kwargs)  # type: ignore[arg-type]


def _turn(writer: RecordWriter, index: int = 1) -> object:
    return writer.record_turn(
        Message("user", f"问题{index}"),
        AssistantMessage(
            content=f"回答{index}",
            model="deepseek-flash",
            tokens_in=11,
            tokens_out=7,
        ),
    )


def _raise_at(stage: str):
    def _fault(actual: str) -> None:
        if actual == stage:
            raise OSError("注入的替换失败")

    return _fault


# --- WB-041：正常落盘 ---
def test_wb041_two_turns_write_four_lines(record_dir: Path) -> None:
    writer = _writer(record_dir)
    assert _turn(writer, 1).kind is OutcomeKind.WRITTEN  # type: ignore[union-attr]
    assert _turn(writer, 2).kind is OutcomeKind.WRITTEN  # type: ignore[union-attr]
    assert writer.written_turns == 2

    text = writer.target.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert len(lines) == 4
    # 中文不转义（ensure_ascii=False）
    assert "问题1" in text and "回答1" in text
    records = [json.loads(line) for line in lines]
    assert [r["role"] for r in records] == ["user", "assistant", "user", "assistant"]
    for record in records:
        assert set(record) >= {"ts", "session", "role", "content", "model"}
        assert record["session"] == SESSION
        assert record["model"] == "deepseek-flash"
    assistant = records[1]
    assert assistant["tokens"] == {"in": 11, "out": 7}
    assert assistant["usageStatus"] == "ok"
    assert "api_key" not in text


def test_wb041_serialize_line_is_single_line_json() -> None:
    line = serialize_line(
        ts="2026-11-30T14:00:01Z",
        session=SESSION,
        role="user",
        content="含\n换行的内容",
        model="deepseek-flash",
    )
    assert "\n" not in line
    obj = json.loads(line)
    assert obj["content"] == "含\n换行的内容"
    assert obj["ts"] == "2026-11-30T14:00:01Z"


# --- WB-042：替换失败且 N=0 ---
def test_wb042_replace_failure_at_zero_turns(record_dir: Path) -> None:
    writer = _writer(record_dir, fault=_raise_at("replace"))
    outcome = _turn(writer)
    assert outcome.kind is OutcomeKind.DEGRADED  # type: ignore[union-attr]
    assert writer.state is RecordState.DEGRADED_STARTUP
    assert not writer.target.exists()
    summary = writer.finalize()
    assert summary.path is None
    assert summary.state is RecordState.DEGRADED_STARTUP
    # 临时文件不残留
    assert not list(record_dir.glob("*.tmp"))


# --- WB-043：替换失败且 N≥1 ---
def test_wb043_replace_failure_with_written_turns(record_dir: Path) -> None:
    writer = _writer(record_dir)
    _turn(writer, 1)
    _turn(writer, 2)
    writer._fault = _raise_at("replace")  # type: ignore[attr-defined]
    outcome = _turn(writer, 3)
    assert outcome.kind is OutcomeKind.DEGRADED  # type: ignore[union-attr]
    assert writer.state is RecordState.DEGRADED_MID
    lines = writer.target.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 4  # 旧完整状态保留
    summary = writer.finalize()
    assert summary.path == writer.target
    assert summary.state is RecordState.DEGRADED_MID
    assert summary.note == "第 2 轮后未再记录"
    assert not list(record_dir.glob("*.tmp"))


# --- WB-044：降级后不重试写、提示只出现一次 ---
def test_wb044_no_retry_after_degrade(record_dir: Path) -> None:
    writer = _writer(record_dir)
    _turn(writer, 1)
    writer._fault = _raise_at("replace")  # type: ignore[attr-defined]
    first = _turn(writer, 2)
    assert first.notice  # type: ignore[union-attr]
    line_count = len(writer.target.read_text(encoding="utf-8").splitlines())
    second = _turn(writer, 3)
    third = _turn(writer, 4)
    assert second.kind is OutcomeKind.SKIPPED  # type: ignore[union-attr]
    assert third.kind is OutcomeKind.SKIPPED  # type: ignore[union-attr]
    assert second.notice is None  # type: ignore[union-attr]
    assert len(writer.target.read_text(encoding="utf-8").splitlines()) == line_count
    assert writer.written_turns == 1


# --- WB-045：临时文件命名唯一、成功/失败后清理 ---
def test_wb045_tmp_cleaned_on_success(record_dir: Path) -> None:
    writer = _writer(record_dir)
    _turn(writer)
    assert writer.target.exists()
    assert not list(record_dir.glob("*.tmp"))


def test_wb045_tmp_named_after_target(record_dir: Path) -> None:
    writer = _writer(record_dir)
    seen: list[str] = []

    def hook() -> None:
        seen.extend(p.name for p in record_dir.glob("*.tmp"))

    writer._replace_hook = hook  # type: ignore[attr-defined]
    _turn(writer)
    assert seen == [writer.target.name + ".tmp"]


# --- WB-046：路径仅在文件存在时给出 ---
def test_wb046_path_only_when_exists(record_dir: Path) -> None:
    writable = _writer(record_dir)
    assert writable.finalize().path is None  # 可写但尚无文件
    _turn(writable)
    assert writable.finalize().path == writable.target

    startup = _writer(record_dir / "readonly", fault=_raise_at("write"))
    startup.record_turn(Message("user", "u"), AssistantMessage("a", "m"))
    assert startup.finalize().path is None

    mid_dir = record_dir / "mid"
    mid = _writer(mid_dir)
    _turn(mid, 1)
    mid._fault = _raise_at("replace")  # type: ignore[attr-defined]
    _turn(mid, 2)
    summary = mid.finalize()
    assert summary.path is not None and summary.path.exists()


# --- 会话号与目录探测 ---
def test_session_id_and_filename(record_dir: Path) -> None:
    writer = _writer(record_dir)
    assert writer.target.name == f"session-{SESSION}.jsonl"


def test_open_degraded_when_dir_not_creatable(tmp_path: Path) -> None:
    blocked = tmp_path / "file-not-dir"
    blocked.write_text("x", encoding="utf-8")
    writer = RecordWriter.open(blocked / "records", SESSION, FakeClock())
    assert writer.state is RecordState.DEGRADED_STARTUP
    outcome = writer.record_turn(Message("user", "u"), AssistantMessage("a", "m"))
    assert outcome.kind is OutcomeKind.SKIPPED
    assert writer.finalize().path is None


def test_usage_unavailable_marked_in_record(record_dir: Path) -> None:
    writer = _writer(record_dir)
    writer.record_turn(
        Message("user", "u"),
        AssistantMessage("a", "m", usage_unavailable=True),
    )
    record = json.loads(writer.target.read_text(encoding="utf-8").splitlines()[1])
    assert record["usageStatus"] == "unavailable"
    assert record["tokens"] == {"in": 0, "out": 0}

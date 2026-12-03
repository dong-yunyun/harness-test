"""MOD-016 会话存储（TP-001～005、TP-008、TP-010、TP-011、TP-024、TP-027 的单元级覆盖）。

覆盖：ID/别名解析、快照 10 键白名单与 UTF-8/换行、原子写与降级、损坏隔离、
指针读写、删除（快照 + records，且不读取记录内容）、序号与别名解析优先级。
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from chat_harness import session_store as store_module
from chat_harness.clock import FakeClock
from chat_harness.session import Session, UsageLedger
from chat_harness.session_store import (
    OutcomeKind,
    SessionStore,
    apply,
    record_session_id,
    snapshot_of,
    validate_alias,
)

WALL = datetime(2026, 12, 2, 12, 0, 0, tzinfo=timezone.utc)


def make_store(tmp_path: Path, clock: FakeClock | None = None) -> tuple[SessionStore, FakeClock]:
    clock = clock or FakeClock(wall=WALL)
    return SessionStore(tmp_path / "sessions", tmp_path / "records", clock), clock


# --- TP-004 / 假设 A-01：别名合法性 ---
@pytest.mark.parametrize("alias", ["工作", "life", "会话-1", "a_b", "A1", "工作2", "2"])
def test_validate_alias_accepts(alias: str) -> None:
    # 设计 A-01 允许纯数字别名；resolve 的顺序保证它不会被序号遮蔽（见下）
    assert validate_alias(alias) == (True, None)


@pytest.mark.parametrize(
    "alias, token",
    [
        ("", "为空"),
        ("   ", "为空"),
        ("x" * 21, "20"),
        ("有 空格", "不允许"),
        ("a/b", "不允许"),
        ("a:b", "不允许"),
        ("a*b", "不允许"),
        ("a?b", "不允许"),
        ('a"b', "不允许"),
        ("a<b", "不允许"),
        ("a>b", "不允许"),
        ("a|b", "不允许"),
        ("a\x00b", "控制"),
        (".", "."),
        ("..", ".."),
        ("CON", "保留名"),
        ("con.txt", "保留名"),
        ("LPT1", "保留名"),
    ],
)
def test_validate_alias_rejects(alias: str, token: str) -> None:
    ok, reason = validate_alias(alias)
    assert ok is False
    assert token in (reason or "")


# --- TP-001：新建得到 session-<stamp>-<hex4>，快照名一致，10 键白名单 ---
def test_new_creates_snapshot_with_ten_keys(tmp_path: Path) -> None:
    store, clock = make_store(tmp_path)
    outcome = store.new("工作")

    assert outcome.kind is OutcomeKind.OK
    snapshot = outcome.snapshot
    assert snapshot is not None
    assert snapshot.session_id.startswith("session-20261202-120000-")
    assert len(snapshot.session_id.split("-")[-1]) == 4
    assert snapshot.alias == "工作"
    assert snapshot.completed_turns == 0 and snapshot.turn_no == 0
    path = store.snapshot_path(snapshot.session_id)
    assert path.exists()
    assert store.current() == snapshot.session_id

    raw_bytes = path.read_bytes()
    assert not raw_bytes.startswith(b"\xef\xbb\xbf")  # 无 BOM
    assert b"\r\n" not in raw_bytes  # newline="\n"
    text = raw_bytes.decode("utf-8")
    assert "工作" in text  # ensure_ascii=False
    payload = json.loads(text)
    assert set(payload) == set(store_module.SNAPSHOT_KEYS)
    assert payload["version"] == 1
    assert payload["messages"] == []
    assert set(payload["usage"]) == set(store_module.USAGE_KEYS)
    assert not list(store.sessions_dir.glob("*.tmp"))


def test_new_auto_alias_is_smallest_unused(tmp_path: Path) -> None:
    store, clock = make_store(tmp_path)
    first = store.new().snapshot
    clock.advance(1)
    second = store.new().snapshot
    assert first is not None and second is not None
    assert first.alias == "会话1"
    assert second.alias == "会话2"


def test_new_invalid_alias_is_rejected_without_creating(tmp_path: Path) -> None:
    store, _ = make_store(tmp_path)
    outcome = store.new("有 空格")
    assert outcome.kind is OutcomeKind.INVALID_ALIAS
    assert outcome.snapshot is None
    assert store.list_sessions() == []


def test_duplicate_alias_is_allowed(tmp_path: Path) -> None:
    store, clock = make_store(tmp_path)
    first = store.new("工作").snapshot
    clock.advance(1)
    second = store.new("工作").snapshot
    assert first is not None and second is not None
    assert first.session_id != second.session_id
    assert len(store.list_sessions()) == 2


# --- TP-002 / TP-003：别名解析与重名按最近使用 ---
def test_resolve_by_id_alias_and_ordinal(tmp_path: Path) -> None:
    store, clock = make_store(tmp_path)
    first = store.new("工作").snapshot
    clock.advance(1)
    second = store.new("生活").snapshot
    assert first is not None and second is not None

    assert store.resolve(first.session_id).snapshot.session_id == first.session_id  # type: ignore[union-attr]
    assert store.resolve("工作").snapshot.session_id == first.session_id  # type: ignore[union-attr]
    assert store.resolve("1").snapshot.session_id == second.session_id  # 最近使用在前  # type: ignore[union-attr]


def test_resolve_numeric_alias_beats_ordinal(tmp_path: Path) -> None:
    # 设计 §5.3：ID → 别名（含纯数字别名）→ 序号；别名存在时纯数字不再解释成序号
    store, clock = make_store(tmp_path)
    numeric = store.new("2").snapshot
    assert numeric is not None
    clock.advance(1)
    middle = store.new("生活").snapshot
    clock.advance(1)
    newest = store.new("工作").snapshot
    assert middle is not None and newest is not None

    # 列表按最近使用降序：工作、生活、别名 2 → 序号 2 指向「生活」
    assert [item.session_id for item in store.list_sessions()] == [
        newest.session_id,
        middle.session_id,
        numeric.session_id,
    ]
    hit = store.resolve("2")
    assert hit.kind is OutcomeKind.OK
    assert hit.snapshot.session_id == numeric.session_id  # 命中别名而非序号

    # 别名不存在时，纯数字才回退为序号（"3" → 列表第 3 个 = 别名 2 的会话）
    fallback = store.resolve("3")
    assert fallback.kind is OutcomeKind.OK
    assert fallback.snapshot.session_id == numeric.session_id

    # 无同名别名的纯数字仍按序号解析（"1" → 工作）
    ordinal = store.resolve("1")
    assert ordinal.kind is OutcomeKind.OK
    assert ordinal.snapshot.session_id == newest.session_id


def test_resolve_duplicate_alias_picks_most_recently_used(tmp_path: Path) -> None:
    store, clock = make_store(tmp_path)
    older = store.new("工作").snapshot
    assert older is not None
    clock.advance(5)
    newer = store.new("工作").snapshot
    assert newer is not None
    assert store.resolve("工作").snapshot.session_id == newer.session_id  # type: ignore[union-attr]

    # 让 older 变成最近使用：落盘时刷新 lastUsedAt
    loaded = store.load(older.session_id).snapshot
    assert loaded is not None
    clock.advance(5)
    refreshed = snapshot_of(Session(), UsageLedger(), base=loaded, now=clock.now())
    assert store.save(refreshed).kind is OutcomeKind.OK
    assert store.resolve("工作").snapshot.session_id == older.session_id  # type: ignore[union-attr]


def test_resolve_unknown_and_invalid_ordinal(tmp_path: Path) -> None:
    store, _ = make_store(tmp_path)
    store.new("工作")
    missing = store.resolve("不存在")
    assert missing.kind is OutcomeKind.NOT_FOUND
    assert missing.reason == "不存在"

    invalid = store.resolve("9")
    assert invalid.kind is OutcomeKind.INVALID_ORDINAL
    assert invalid.reason == "9" and invalid.next_step == "1"

    zero = store.resolve("0")
    assert zero.kind is OutcomeKind.INVALID_ORDINAL


# --- TP-005：快照保存/加载回环（消息、轮次、台账） ---
def test_save_and_load_roundtrip(tmp_path: Path) -> None:
    store, clock = make_store(tmp_path)
    created = store.new("工作").snapshot
    assert created is not None

    session = Session()
    session.append_turn("问题一", "回答一", "deepseek-flash")
    session.append_turn("问题二", "回答二", "deepseek-flash")
    session.begin_turn()
    ledger = UsageLedger()
    ledger.add(3, 4)
    ledger.add(None, None)

    clock.advance(3)
    saved = snapshot_of(session, ledger, base=created, now=clock.now())
    assert store.save(saved).kind is OutcomeKind.OK

    outcome = store.load(created.session_id)
    assert outcome.kind is OutcomeKind.OK
    snapshot = outcome.snapshot
    assert snapshot is not None
    assert snapshot.completed_turns == 2
    assert snapshot.turn_no == 1
    assert [m.role for m in snapshot.messages] == ["user", "assistant", "user", "assistant"]
    assert snapshot.messages[0].content == "问题一"
    assert (snapshot.in_total, snapshot.out_total, snapshot.unavailable_turns) == (3, 4, 1)
    assert snapshot.created_at == created.created_at
    assert snapshot.last_used_at > created.last_used_at

    restored_session = Session()
    restored_ledger = UsageLedger()
    apply(snapshot, restored_session, restored_ledger)
    assert restored_session.completed_turns == 2
    assert restored_session.build_messages("下一问")[-1].content == "下一问"
    assert restored_ledger.totals() == (3, 4)
    assert restored_ledger.has_unavailable is True
    assert restored_ledger.deltas == ()


# --- TP-007：写失败降级（不抛；后续不再写） ---
def test_write_failure_degrades_without_raising(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    clock = FakeClock(wall=WALL)
    store = SessionStore(blocker / "sessions", tmp_path / "records", clock)

    outcome = store.new()
    assert outcome.kind is OutcomeKind.WRITE_FAILED
    assert outcome.snapshot is not None  # 内存会话仍可用
    assert store.degraded is True
    assert store.current() is None
    assert store.save(outcome.snapshot).kind is OutcomeKind.WRITE_FAILED


# --- TP-011/TP-027：损坏快照识别与隔离 ---
def test_load_corrupt_variants(tmp_path: Path) -> None:
    store, _ = make_store(tmp_path)
    created = store.new("工作").snapshot
    assert created is not None
    path = store.snapshot_path(created.session_id)

    path.write_text("{不是 JSON", encoding="utf-8")
    assert store.load(created.session_id).kind is OutcomeKind.CORRUPT
    assert store.load(created.session_id).reason == "快照不是合法 JSON"

    path.write_text(json.dumps({"sessionId": created.session_id}), encoding="utf-8")
    assert store.load(created.session_id).reason == "快照字段集不符合 10 键白名单"

    store.save(created)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["sessionId"] = "session-20260101-000000-dead"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert store.load(created.session_id).reason == "快照会话 ID 与文件名不一致"

    assert store.load("not-an-id").kind is OutcomeKind.NOT_FOUND
    assert store.load("session-20260101-000000-ffff").kind is OutcomeKind.NOT_FOUND


def test_quarantine_keeps_original_content(tmp_path: Path) -> None:
    store, clock = make_store(tmp_path)
    created = store.new("工作").snapshot
    assert created is not None
    path = store.snapshot_path(created.session_id)
    path.write_text("{截断", encoding="utf-8")

    backup = store.quarantine(created.session_id)
    assert backup is not None and backup.exists()
    assert backup.name.startswith(f"{created.session_id}.json.corrupt-")
    assert backup.read_text(encoding="utf-8") == "{截断"
    assert not path.exists()


def test_list_sessions_skips_corrupt_and_sorts_by_last_used(tmp_path: Path) -> None:
    store, clock = make_store(tmp_path)
    first = store.new("工作").snapshot
    clock.advance(10)
    second = store.new("生活").snapshot
    assert first is not None and second is not None

    broken = store.snapshot_path("session-20260101-000000-dead")
    broken.write_text("{}", encoding="utf-8")

    listed = store.list_sessions()
    assert [item.session_id for item in listed] == [second.session_id, first.session_id]
    assert all(item.messages == () for item in listed)  # 列表不加载全量消息
    with_messages = store.list_sessions(with_messages=True)
    assert [item.session_id for item in with_messages] == [second.session_id, first.session_id]


# --- TP-024：删除快照与 records（不读取记录内容） ---
def test_delete_removes_snapshot_and_records(tmp_path: Path) -> None:
    store, _ = make_store(tmp_path)
    created = store.new("工作").snapshot
    assert created is not None
    records = store.records_path(created.session_id)
    records.parent.mkdir(parents=True, exist_ok=True)
    records.write_bytes(b"\xff\xfe not utf-8 \x00")  # 二进制垃圾：删除不得读取内容

    outcome = store.delete(created.session_id)
    assert outcome.kind is OutcomeKind.OK
    assert not store.snapshot_path(created.session_id).exists()
    assert not records.exists()
    assert store.current() is None


def test_delete_missing_is_not_found(tmp_path: Path) -> None:
    store, _ = make_store(tmp_path)
    assert store.delete("session-20260101-000000-ffff").kind is OutcomeKind.NOT_FOUND


def test_delete_records_failure_is_partial(tmp_path: Path) -> None:
    store, _ = make_store(tmp_path)
    created = store.new("工作").snapshot
    assert created is not None
    records = store.records_path(created.session_id)
    records.parent.mkdir(parents=True, exist_ok=True)
    records.mkdir()  # 目录占用同名路径 → unlink 失败
    (records / "child.txt").write_text("x", encoding="utf-8")

    outcome = store.delete(created.session_id)
    assert outcome.kind is OutcomeKind.PARTIAL_DELETE
    assert outcome.reason == str(records)
    assert not store.snapshot_path(created.session_id).exists()


# --- 指针与 records 会话号 ---
def test_pointer_roundtrip_and_corruption(tmp_path: Path) -> None:
    store, _ = make_store(tmp_path)
    assert store.current() is None
    created = store.new("工作").snapshot
    assert created is not None
    assert store.current() == created.session_id

    store.pointer_path.write_text("不是会话 ID", encoding="utf-8")
    assert store.current() is None
    store.pointer_path.unlink()
    assert store.current() is None

    assert store.set_current(created.session_id).kind is OutcomeKind.OK
    assert store.current() == created.session_id
    assert store.pointer_path.read_text(encoding="utf-8") == created.session_id + "\n"


def test_record_session_id_strips_literal_prefix() -> None:
    assert record_session_id("session-20261202-120000-ab12") == "20261202-120000-ab12"
    assert record_session_id("20261202-120000-ab12") == "20261202-120000-ab12"


# --- 快照不含密钥/模型名（C-11） ---
def test_snapshot_has_no_secret_fields(tmp_path: Path) -> None:
    store, clock = make_store(tmp_path)
    created = store.new("工作").snapshot
    assert created is not None
    session = Session()
    session.append_turn("你好", "回答", "deepseek-flash")
    ledger = UsageLedger()
    ledger.add(1, 1)
    clock.advance(60)
    store.save(snapshot_of(session, ledger, base=created, now=clock.now()))

    text = store.snapshot_path(created.session_id).read_text(encoding="utf-8")
    payload = json.loads(text)
    for key in ("apiKey", "api_key", "authorization", "model", "baseUrl", "base_url"):
        assert key not in payload
    assert "sk-" not in text
    assert "deepseek-flash" not in text


def test_timestamps_use_utc_second_format(tmp_path: Path) -> None:
    store, _ = make_store(tmp_path)
    created = store.new("工作").snapshot
    assert created is not None
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", created.created_at)
    assert created.created_at == "2026-12-02T12:00:00Z"
    assert created.updated_at == created.created_at == created.last_used_at



# --- 边界与错误分支（存储层） ---
def test_validate_alias_none() -> None:
    ok, reason = validate_alias(None)  # type: ignore[arg-type]
    assert ok is False and "为空" in (reason or "")


def test_resolve_empty_key(tmp_path: Path) -> None:
    store, _ = make_store(tmp_path)
    assert store.resolve("").kind is OutcomeKind.NOT_FOUND


def test_list_sessions_when_dir_is_file(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    store = SessionStore(blocker, tmp_path / "records", FakeClock(wall=WALL))
    assert store.list_sessions() == []


def test_set_current_failure_returns_write_failed(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    store = SessionStore(blocker, tmp_path / "records", FakeClock(wall=WALL))
    assert store.set_current("session-20260101-000000-abcd").kind is OutcomeKind.WRITE_FAILED


def test_snapshot_of_naive_datetime_uses_utc(tmp_path: Path) -> None:
    store, _ = make_store(tmp_path)
    base = store.new("工作").snapshot
    assert base is not None
    snapshot = snapshot_of(Session(), UsageLedger(), base=base, now=datetime(2026, 1, 2, 3, 4, 5))
    assert snapshot.updated_at == "2026-01-02T03:04:05Z"


@pytest.mark.parametrize(
    "mutate, reason_token",
    [
        (lambda p: p.update(messages="不是数组"), "messages 不是数组"),
        (lambda p: p.update(messages=[{"role": "user"}]), "role/content"),
        (lambda p: p.update(messages=[{"role": "user", "content": 1}]), "类型不符"),
        (lambda p: p.update(usage={"in": 1}), "usage"),
        (lambda p: p.update(turnNo="x"), "整数"),
        (lambda p: p.pop("alias"), "10 键"),
        (lambda p: p.update(alias=""), "别名缺失"),
    ],
)
def test_parse_rejects_malformed_payload(
    tmp_path: Path, mutate, reason_token: str
) -> None:
    store, _ = make_store(tmp_path)
    created = store.new("工作").snapshot
    assert created is not None
    path = store.snapshot_path(created.session_id)
    payload = json.loads(path.read_text(encoding="utf-8"))
    mutate(payload)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    outcome = store.load(created.session_id)
    assert outcome.kind is OutcomeKind.CORRUPT
    assert reason_token in (outcome.reason or "")


def test_load_non_object_payload(tmp_path: Path) -> None:
    store, _ = make_store(tmp_path)
    created = store.new("工作").snapshot
    assert created is not None
    store.snapshot_path(created.session_id).write_text("[1, 2]", encoding="utf-8")
    outcome = store.load(created.session_id)
    assert outcome.kind is OutcomeKind.CORRUPT
    assert outcome.reason == "快照不是 JSON 对象"


def test_load_unreadable_file_is_corrupt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store, _ = make_store(tmp_path)
    created = store.new("工作").snapshot
    assert created is not None

    def boom(*args, **kwargs):  # noqa: ANN002, ANN003 - 测试替身
        raise OSError("占用")

    monkeypatch.setattr(Path, "read_text", boom)
    outcome = store.load(created.session_id)
    assert outcome.kind is OutcomeKind.CORRUPT
    assert outcome.reason == "快照无法读取"

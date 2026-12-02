"""功能测试：多会话与持久化切换（TP-001～TP-033 主路径，离线驱动）。

驱动方式：`drivers.run_cli`（真实 `cli.main` + 进程内假传输 + 隔离的临时
`records/` 与 `sessions/`），不起网络、不写真实用户目录 `%USERPROFILE%\\.harness`。
时间由 `FakeClock` 控制，保证"最近使用"排序与 ID 可复现。
"""

from __future__ import annotations

import json
import re
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from chat_harness import lockfile
from chat_harness import session_store as store_module
from chat_harness.clock import FakeClock
from chat_harness.session import Session, UsageLedger
from chat_harness.session_store import SessionStore, snapshot_of
from support import drivers

WALL = datetime(2026, 12, 2, 12, 0, 0, tzinfo=timezone.utc)
ID_RE = re.compile(r"session-\d{8}-\d{6}-[0-9a-f]{4}")
USAGE = {"prompt_tokens": 3, "completion_tokens": 4}


class Killed(BaseException):
    """模拟进程在快照替换瞬间被强杀（BaseException 不被降级逻辑吞掉）。"""


class HookedInput(drivers.ScriptedInput):
    """脚本化输入：每读一行后回调（用于模拟"确认前被其它实例并发删除"）。"""

    def __init__(self, items, hook) -> None:
        super().__init__(items)
        self._hook = hook

    def readline(self) -> str:
        line = super().readline()
        self._hook(self.index)
        return line


def make_transport(count: int = 30) -> drivers.FakeTransport:
    responses = [
        drivers.FakeResponse(chunks=[drivers.sse_bytes("回复", usage=USAGE)])
        for _ in range(count)
    ]
    return drivers.FakeTransport(responses)


def run(
    base: Path,
    lines: list,
    *,
    clock: FakeClock | None = None,
    argv: tuple[str, ...] = (),
    transport: object | None = None,
    stdin: object | None = None,
    sessions_dir: Path | None = None,
):
    return drivers.run_cli(
        lines,
        transport=transport if transport is not None else make_transport(),
        record_dir=base / "records",
        clock=clock if clock is not None else FakeClock(wall=WALL),
        argv=list(argv),
        config_path=base / "absent.json",
        stdin=stdin,
        sessions_dir=sessions_dir,
    )


def sessions_dir(base: Path) -> Path:
    return base / "sessions"


def last_id(base: Path) -> str:
    return (sessions_dir(base) / ".last-session").read_text(encoding="utf-8").strip()


def snapshot(base: Path, session_id: str) -> dict:
    return json.loads((sessions_dir(base) / f"{session_id}.json").read_text(encoding="utf-8"))


def snapshot_ids(base: Path) -> list[str]:
    return sorted(path.stem for path in sessions_dir(base).glob("session-*.json"))


def snapshot_by_alias(base: Path, alias: str) -> dict:
    for path in sessions_dir(base).glob("session-*.json"):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload["alias"] == alias:
            return payload
    raise AssertionError(f"未找到别名 {alias} 的会话快照")


def record_paths(base: Path) -> list[Path]:
    directory = base / "records"
    return sorted(directory.glob("session-*.jsonl")) if directory.exists() else []


def once(base: Path, lines: list, **kwargs):
    """跑一段会话并断言退出码 0（命令级失败不改变退出码）。"""
    result = run(base, lines, **kwargs)
    assert result.code == 0, result.stdout + result.stderr
    return result


def seed_work_session(base: Path, clock: FakeClock, *, alias: str = "工作", turns: int = 1) -> str:
    """只留一个别名会话：新建并对话，再删掉启动时自动建的 会话1。"""
    once(base, [f"/new {alias}", *(["你好"] * turns), "/delete 会话1", "y", "/exit"], clock=clock)
    return snapshot_by_alias(base, alias)["sessionId"]


# --- TP-001：新建得到合法 ID；快照名、记录名与会话字段一致 ---
def test_tp001_session_id_and_record_mapping(tmp_path: Path) -> None:
    result = once(tmp_path, ["你好", "/exit"])
    session_id = last_id(tmp_path)

    assert ID_RE.fullmatch(session_id)
    assert f"已新建会话：会话1（{session_id}，0 轮）" in result.stdout
    assert (sessions_dir(tmp_path) / f"{session_id}.json").exists()

    records = record_paths(tmp_path)
    assert [path.name for path in records] == [f"{session_id}.jsonl"]
    payload = drivers.read_record(records[0])
    assert all(record["session"] == session_id[len("session-") :] for record in payload)


# --- TP-002：用别名切换成功 ---
def test_tp002_switch_by_alias(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    first = once(tmp_path, ["/new 工作", "你好", "/exit"], clock=clock)
    work_id = last_id(tmp_path)
    clock.advance(10)
    once(tmp_path, ["/exit"], clock=clock, argv=("--new-session",))

    switch = once(tmp_path, ["/switch 工作", "/exit"], clock=clock)
    assert f"已切换到会话：工作（{work_id}，1 轮）" in switch.stdout
    assert last_id(tmp_path) == work_id
    assert work_id in first.stdout


# --- TP-003：同别名按最近使用解析，提示回显 ID ---
def test_tp003_duplicate_alias_resolves_most_recent(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    once(tmp_path, ["/new 工作", "/exit"], clock=clock)
    clock.advance(10)
    once(tmp_path, ["/new 工作", "/exit"], clock=clock, argv=("--new-session",))
    newest = last_id(tmp_path)

    result = once(tmp_path, ["/switch 工作", "/list", "/exit"], clock=clock)
    assert f"已切换" in result.stdout
    assert f"（{newest}，0 轮）" in result.stdout
    assert last_id(tmp_path) == newest
    # 列表同时显示两个会话的 ID，可人工区分
    for session_id in snapshot_ids(tmp_path):
        assert session_id in result.stdout


# --- TP-004 / TP-015：非法别名被拒、状态不变；重名别名允许 ---
def test_tp004_invalid_alias_rejected_and_state_unchanged(tmp_path: Path) -> None:
    result = once(
        tmp_path,
        ["/new 工作", "/new 有 空格", "/new " + "x" * 21, "/list", "/exit"],
    )
    assert result.stdout.count("别名不合法") == 2
    assert "未创建会话" in result.stdout
    assert last_id(tmp_path) in result.stdout
    current = snapshot(tmp_path, last_id(tmp_path))
    assert current["alias"] == "工作"
    assert len(snapshot_ids(tmp_path)) == 2  # 会话1 + 工作；两次非法均未创建


# --- TP-005：2 轮退出后快照 10 键、4 条消息、用量与 token 行一致 ---
def test_tp005_snapshot_contract_after_two_turns(tmp_path: Path) -> None:
    result = once(tmp_path, ["第一问", "第二问", "/exit"])
    session_id = last_id(tmp_path)
    payload = snapshot(tmp_path, session_id)

    assert set(payload) == set(store_module.SNAPSHOT_KEYS)
    assert payload["version"] == 1
    assert len(payload["messages"]) == 4
    assert [m["role"] for m in payload["messages"]] == ["user", "assistant", "user", "assistant"]
    assert payload["completedTurns"] == 2 and payload["turnNo"] == 2
    assert payload["usage"] == {"in": 6, "out": 8, "unavailableTurns": 0}
    assert "tokens: 本轮 输入 3 / 输出 4　累计 输入 6 / 输出 8" in result.stdout
    # 记录字段仍是既有白名单（records 契约未变）
    records = drivers.read_record(record_paths(tmp_path)[0])
    for record in records:
        assert set(record) == {"ts", "session", "role", "content", "model"} | (
            {"tokens", "usageStatus"} if record["role"] == "assistant" else set()
        )


# --- TP-006：替换瞬间被强杀 → 快照仍是完整可解析 JSON ---
def test_tp006_kill_during_snapshot_replace_keeps_complete_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_replace = store_module.os.replace
    calls = {"json": 0}

    def flaky_replace(src, dst) -> None:
        if str(dst).endswith(".json"):
            calls["json"] += 1
            if calls["json"] == 2:
                raise Killed()
        real_replace(src, dst)

    monkeypatch.setattr(store_module.os, "replace", flaky_replace)
    with pytest.raises(Killed):
        run(tmp_path, ["第一问", "/exit"])
    monkeypatch.undo()

    session_id = last_id(tmp_path)
    payload = snapshot(tmp_path, session_id)  # 目标文件仍可完整解析
    assert payload["messages"] == []  # 崩溃发生在保存本轮之前 → 旧完整状态
    resumed = once(tmp_path, ["/exit"])
    assert "已恢复上次会话" in resumed.stdout


# --- TP-007：快照写失败 → 一次性降级提示、对话继续、退出码 0 ---
def test_tp007_snapshot_write_failure_degrades(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    result = run(tmp_path, ["你好", "/exit"], sessions_dir=blocker)

    assert result.code == 0
    assert result.stdout.count("会话快照写入失败") == 1  # 提示一次
    assert "回复" in result.stdout
    assert "（会话未持久化）" in result.stdout
    assert len(record_paths(tmp_path)) == 1  # records 不受影响


# --- TP-008：records 命名/字段/会话值不变（见 TP-001/TP-005 断言） ---
def test_tp008_records_shapes_unchanged(tmp_path: Path) -> None:
    once(tmp_path, ["你好", "/exit"])
    session_id = last_id(tmp_path)
    path = record_paths(tmp_path)[0]
    assert re.fullmatch(r"session-\d{8}-\d{6}-[0-9a-f]{4}\.jsonl", path.name)
    records = drivers.read_record(path)
    assert [r["role"] for r in records] == ["user", "assistant"]
    assert records[0]["session"] == session_id[len("session-") :]
    assert records[1]["tokens"] == {"in": 3, "out": 4}
    assert records[1]["usageStatus"] == "ok"
    assert not (tmp_path / "records" / f"{session_id}.json.tmp").exists()


# --- TP-009：重启续聊（前 2 轮、turn 连续、台账累计一致） ---
def test_tp009_restart_continues_session(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    first = once(tmp_path, ["第一问", "第二问", "/exit"], clock=clock)
    assert "已新建会话" in first.stdout
    session_id = last_id(tmp_path)

    clock.advance(60)
    transport = make_transport()
    second = once(tmp_path, ["第三问", "/exit"], clock=clock, transport=transport)

    assert f"已恢复上次会话：会话1（{session_id}，2 轮）" in second.stdout
    payload = transport.calls[0]["messages"]
    assert [message["content"] for message in payload] == [
        "第一问",
        "回复",
        "第二问",
        "回复",
        "第三问",
    ]
    fields = drivers.event_fields(drivers.event_lines(second.stdout)[0])
    assert fields["turn"] == "3"
    assert "累计 输入 9 / 输出 12" in second.stdout
    assert len(snapshot_ids(tmp_path)) == 1


# --- TP-010：无记录首启新建 ---
def test_tp010_first_start_creates_session(tmp_path: Path) -> None:
    result = once(tmp_path, ["/exit"])
    assert "已新建会话：会话1（" in result.stdout
    assert "0 轮" in result.stdout
    assert "会话结束：0 轮，累计 0 tokens" in result.stdout


# --- TP-011 / TP-028：指针缺失/悬空/损坏 → 新建 + 提示 + 原文件保留 ---
def test_tp011_missing_pointer_creates_new(tmp_path: Path) -> None:
    (sessions_dir(tmp_path)).mkdir(parents=True)
    result = once(tmp_path, ["/exit"])
    assert "已新建会话" in result.stdout


@pytest.mark.parametrize("pointer_text", ["session-20260101-000000-dead", "不是会话 ID"])
def test_tp011_stale_or_corrupt_pointer_creates_new(tmp_path: Path, pointer_text: str) -> None:
    clock = FakeClock(wall=WALL)
    once(tmp_path, ["你好", "/exit"], clock=clock)
    old_id = last_id(tmp_path)
    (sessions_dir(tmp_path) / ".last-session").write_text(pointer_text + "\n", encoding="utf-8")
    clock.advance(10)

    result = once(tmp_path, ["/exit"], clock=clock)
    assert "已新建会话" in result.stdout
    assert last_id(tmp_path) != old_id
    # 原会话快照未被删除（不静默丢数据）
    assert (sessions_dir(tmp_path) / f"{old_id}.json").exists()


def test_tp011_corrupt_snapshot_quarantined_and_new_session(tmp_path: Path) -> None:
    once(tmp_path, ["你好", "/exit"])
    session_id = last_id(tmp_path)
    path = sessions_dir(tmp_path) / f"{session_id}.json"
    path.write_text("{截断的快照", encoding="utf-8")

    result = once(tmp_path, ["/exit"])
    assert "会话快照不可读" in result.stdout
    assert "已另存备份" in result.stdout
    backups = list(sessions_dir(tmp_path).glob(f"{session_id}.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{截断的快照"
    assert not path.exists()
    assert "已新建会话" in result.stdout


# --- TP-012：--new-session 跳过恢复并新建 ---
def test_tp012_new_session_flag_skips_restore(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    once(tmp_path, ["你好", "/exit"], clock=clock)
    old_id = last_id(tmp_path)
    clock.advance(10)

    result = once(tmp_path, ["/exit"], clock=clock, argv=("--new-session",))
    assert "已跳过恢复，新建会话：会话2（" in result.stdout
    assert last_id(tmp_path) != old_id
    assert snapshot(tmp_path, old_id)["completedTurns"] == 1  # 旧会话原样保留


# --- TP-013：/new 带别名新建并切换 ---
def test_tp013_new_with_alias_switches(tmp_path: Path) -> None:
    result = once(tmp_path, ["/new 工作", "/list", "/exit"])
    session_id = last_id(tmp_path)
    assert f"已新建会话：工作（{session_id}，0 轮）" in result.stdout
    assert re.search(rf"\*\s+工作\s+{re.escape(session_id)}\s+0 轮", result.stdout)
    assert snapshot(tmp_path, session_id)["completedTurns"] == 0


# --- TP-014：无参 /new 自动别名 会话N ---
def test_tp014_new_without_alias_uses_auto_name(tmp_path: Path) -> None:
    result = once(tmp_path, ["/new", "/new", "/exit"])
    # 启动会话1 → /new 会话2 → /new 会话3
    for alias in ("会话1", "会话2", "会话3"):
        assert f"已新建会话：{alias}（" in result.stdout
    assert len(snapshot_ids(tmp_path)) == 3


# --- TP-016：/list 排序、当前标记、别名/ID/轮次/时间 ---
def test_tp016_list_contents(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    work_id = seed_work_session(tmp_path, clock, turns=1)
    clock.advance(10)
    once(tmp_path, ["/new 生活", "你好", "/exit"], clock=clock, argv=("--new-session",))
    life_id = snapshot_by_alias(tmp_path, "生活")["sessionId"]
    clock.advance(10)

    result = once(tmp_path, ["/list", "/exit"], clock=clock)
    assert "会话列表（共 3 个，* 为当前）：" in result.stdout
    # 最近使用在最前：生活（最后写入）→ 会话1（新建）→ 工作
    table = result.stdout.split("会话列表", 1)[1].splitlines()
    first_row = next(line for line in table if "生活" in line)
    assert "*" in first_row and life_id in first_row and "1 轮" in first_row
    work_row = next(line for line in table if "工作" in line)
    assert work_id in work_row and "1 轮" in work_row
    assert table.index(first_row) < table.index(work_row)
    assert re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", result.stdout)


# --- TP-017：/switch 恢复消息、轮次、台账，A→B→A 不串 ---
def test_tp017_switch_restores_messages_and_ledger(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    once(tmp_path, ["第一问", "/new 工作", "第二问", "/exit"], clock=clock)
    session_a = snapshot_by_alias(tmp_path, "会话1")["sessionId"]
    session_b = snapshot_by_alias(tmp_path, "工作")["sessionId"]
    clock.advance(10)

    transport = make_transport()
    result = once(
        tmp_path,
        ["/switch 会话1", "第三问", "/switch 工作", "第四问", "/exit"],
        clock=clock,
        transport=transport,
    )
    assert result.stderr == ""
    assert f"已切换到会话：会话1（{session_a}，1 轮）" in result.stdout
    # A 的请求只带 A 的历史 + 新消息
    first_call = [message["content"] for message in transport.calls[0]["messages"]]
    assert first_call == ["第一问", "回复", "第三问"]
    # A 的台账从 3/4 起算（切换恢复台账，不串 B 的用量）
    assert "tokens: 本轮 输入 3 / 输出 4　累计 输入 6 / 输出 8" in result.stdout
    # B 的请求只带 B 的历史 + 新消息
    second_call = [message["content"] for message in transport.calls[1]["messages"]]
    assert second_call == ["第二问", "回复", "第四问"]
    fields = [drivers.event_fields(line) for line in drivers.event_lines(result.stdout)]
    assert [field["turn"] for field in fields] == ["2", "2"]
    assert session_b != session_a


# --- TP-018：无参 /switch 走编号列表；回车取消、越界/非数字提示且不切换 ---
def test_tp018_switch_with_number(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    work_id = seed_work_session(tmp_path, clock)
    clock.advance(10)
    once(tmp_path, ["/exit"], clock=clock, argv=("--new-session",))  # 新会话成为当前

    result = once(tmp_path, ["/switch", "2", "/exit"], clock=clock)
    assert "请输入要切换的会话序号或 ID（回车取消）：" in result.stdout
    assert f"已切换到会话：工作（{work_id}，1 轮）" in result.stdout
    assert last_id(tmp_path) == work_id


def test_tp018_switch_cancel_and_invalid(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    once(tmp_path, ["/exit"], clock=clock)
    original = last_id(tmp_path)

    cancelled = once(tmp_path, ["/switch", "", "/exit"], clock=clock)
    assert "已取消切换" in cancelled.stdout
    assert last_id(tmp_path) == original

    out_of_range = once(tmp_path, ["/switch", "9", "/exit"], clock=clock)
    assert "序号无效：9（共 1 个）；可用 /list 查看" in out_of_range.stdout
    assert last_id(tmp_path) == original

    unknown = once(tmp_path, ["/switch abc", "/exit"], clock=clock)
    assert "会话不存在：abc" in unknown.stdout
    assert last_id(tmp_path) == original


# --- TP-002 / F-011：纯数字别名优先于序号，别名不存在时才按序号解析 ---
def test_switch_numeric_alias_beats_ordinal(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    once(tmp_path, ["/new 2", "/exit"], clock=clock)
    numeric_id = last_id(tmp_path)
    clock.advance(10)
    once(tmp_path, ["/exit"], clock=clock, argv=("--new-session",))
    middle_id = last_id(tmp_path)
    clock.advance(10)
    once(tmp_path, ["/exit"], clock=clock, argv=("--new-session",))
    # 列表顺序（最近使用在前）：最新、middle、别名 2 → 序号 2 指向 middle
    assert middle_id != numeric_id

    result = once(tmp_path, ["/switch 2", "/exit"], clock=clock)
    assert f"已切换到会话：2（{numeric_id}，" in result.stdout
    assert last_id(tmp_path) == numeric_id  # 命中别名 2，而非序号 2


# --- TP-019：切换前先落盘当前会话（真实 /switch 成功路径） ---
def test_tp019_switch_persists_current_first(tmp_path: Path) -> None:
    from chat_harness import app as app_module
    from chat_harness.record import RecordWriter

    clock = FakeClock(wall=WALL)
    store = SessionStore(tmp_path / "sessions", tmp_path / "records", clock)
    work = store.new("工作").snapshot
    assert work is not None
    clock.advance(10)
    life = store.new("生活").snapshot
    assert life is not None
    store.set_current(work.session_id)  # 当前会话是 A（工作）

    # A 在内存里完成了一轮但尚未落盘（正常对话会立即落盘，这里直接构造该时序）
    session = Session()
    session.append_turn("第一问", "回复", "deepseek-flash")
    session.begin_turn()
    ledger = UsageLedger()
    ledger.add(3, 4)
    writer = RecordWriter.open(
        tmp_path / "records", store_module.record_session_id(work.session_id), clock
    )
    deps = app_module.Deps(
        config=drivers.make_config(),
        session=session,
        ledger=ledger,
        record=writer,
        clock=clock,
        transport=make_transport(),
        store=store,
        snapshot=work,
    )

    saves = []
    original_save = store.save

    def spy(snapshot):  # noqa: ANN001 - 测试替身
        saves.append(snapshot)
        return original_save(snapshot)

    store.save = spy  # type: ignore[method-assign]
    try:
        result = drivers.run_app(["/switch 生活", "/exit"], deps=deps)
    finally:
        store.save = original_save  # type: ignore[method-assign]

    assert result.code == 0
    assert "已切换到会话：生活（" in result.stdout
    # ① 切换前先落盘 A：第一次 save 是 A，且带着尚未落盘的那一轮
    assert saves[0].session_id == work.session_id
    assert [message.content for message in saves[0].messages] == ["第一问", "回复"]
    assert saves[0].completed_turns == 1
    # ② A 的磁盘快照已含最新轮
    persisted_work = snapshot(tmp_path, work.session_id)
    assert [message["content"] for message in persisted_work["messages"]] == ["第一问", "回复"]
    assert persisted_work["completedTurns"] == 1
    # ③ .last-session 已指向 B（生活）
    assert last_id(tmp_path) == life.session_id


def test_tp019_switch_blocked_when_snapshot_write_fails(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    once(tmp_path, ["/new 工作", "/exit"], clock=clock)
    work_id = last_id(tmp_path)

    store = SessionStore(tmp_path / "sessions", tmp_path / "records", clock)
    original_save = store.save

    def broken_save(snapshot):  # noqa: ANN001 - 测试替身
        return store_module.StoreOutcome(store_module.OutcomeKind.WRITE_FAILED, snapshot)

    store.save = broken_save  # type: ignore[method-assign]
    try:
        from chat_harness import app as app_module
        from chat_harness.record import RecordWriter

        writer = RecordWriter.open(tmp_path / "records", "x", clock)
        deps = app_module.Deps(
            config=drivers.make_config(),
            session=Session(),
            ledger=UsageLedger(),
            record=writer,
            clock=clock,
            transport=make_transport(),
            store=store,
            snapshot=store.load(work_id).snapshot,
        )
        result = drivers.run_app(["/switch 会话1", "/exit"], deps=deps)
        assert "当前会话无法持久化，已取消切换" in result.stdout
        assert "已切换到会话" not in result.stdout
    finally:
        store.save = original_save  # type: ignore[method-assign]


# --- TP-020：切换清空未发送输入缓冲 ---
def test_tp020_switch_clears_input_buffer(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    once(tmp_path, ["/new 工作", "/exit"], clock=clock)
    clock.advance(10)
    once(tmp_path, ["/exit"], clock=clock, argv=("--new-session",))

    long_text = "长" * 4001
    result = once(tmp_path, ["/switch 工作", long_text, "/switch 会话1", "", "/exit"], clock=clock)
    assert "上限 4000，实际 4001 字符" in result.stdout
    assert "已原样重新提交" not in result.stdout  # 缓冲被切换清空
    assert "输入为空，未发送。可输入 /help" in result.stdout


# --- TP-021：仅小写 y 删除；其余输入一律取消 ---
@pytest.mark.parametrize("confirm", ["Y", "是", "yes", "n", "", "y ", "Ｙ"])
def test_tp021_delete_requires_lowercase_y(tmp_path: Path, confirm: str) -> None:
    clock = FakeClock(wall=WALL)
    once(tmp_path, ["/new 工作", "/exit"], clock=clock)
    target = last_id(tmp_path)
    clock.advance(10)
    once(tmp_path, ["/exit"], clock=clock, argv=("--new-session",))

    result = once(tmp_path, ["/delete 工作", confirm, "/exit"], clock=clock)
    assert "将删除会话：工作（" in result.stdout
    assert "已取消删除：工作（" in result.stdout
    assert "未做任何改动" in result.stdout
    assert (sessions_dir(tmp_path) / f"{target}.json").exists()


def test_tp021_delete_with_lowercase_y(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    once(tmp_path, ["/new 工作", "你好", "/exit"], clock=clock)
    target = last_id(tmp_path)
    clock.advance(10)
    once(tmp_path, ["/exit"], clock=clock, argv=("--new-session",))

    result = once(tmp_path, ["/delete 工作", "y", "/exit"], clock=clock)
    assert f"已删除会话：工作（{target}）" in result.stdout
    assert not (sessions_dir(tmp_path) / f"{target}.json").exists()


# --- TP-022：删当前自动切最近使用的其他会话 ---
def test_tp022_delete_current_switches_to_most_recent(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    work_id = seed_work_session(tmp_path, clock)
    clock.advance(10)
    once(tmp_path, ["/new 生活", "/exit"], clock=clock, argv=("--new-session",))
    life_id = snapshot_by_alias(tmp_path, "生活")["sessionId"]
    clock.advance(10)
    # 让"工作"成为最近使用的其他会话
    once(tmp_path, ["/switch 工作", "/exit"], clock=clock)
    clock.advance(10)

    result = once(tmp_path, ["/switch 生活", "/delete 生活", "y", "/exit"], clock=clock)
    assert f"已删除会话：生活（{life_id}）" in result.stdout
    assert f"已切换到会话：工作（{work_id}，1 轮）" in result.stdout
    assert last_id(tmp_path) == work_id


# --- TP-023：删最后一个自动新建空白会话 ---
def test_tp023_delete_last_creates_blank_session(tmp_path: Path) -> None:
    once(tmp_path, ["你好", "/exit"])
    target = last_id(tmp_path)

    result = once(tmp_path, ["/delete 会话1", "y", "/exit"])
    assert f"已删除会话：会话1（{target}）" in result.stdout
    assert "已新建会话：会话1（" in result.stdout  # 别名 会话1 已释放，可重新使用
    assert last_id(tmp_path) != target
    assert snapshot(tmp_path, last_id(tmp_path))["messages"] == []
    assert snapshot(tmp_path, last_id(tmp_path))["alias"] == "会话1"


# --- TP-024：删除后 <id>.json 与 <id>.jsonl 均不存在；记录删除失败给部分成功提示 ---
def test_tp024_delete_removes_snapshot_and_records(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    once(tmp_path, ["/new 工作", "你好", "/exit"], clock=clock)
    target = last_id(tmp_path)
    assert (tmp_path / "records" / f"{target}.jsonl").exists()
    clock.advance(10)
    once(tmp_path, ["/exit"], clock=clock, argv=("--new-session",))

    once(tmp_path, ["/delete 工作", "y", "/exit"], clock=clock)
    assert not (sessions_dir(tmp_path) / f"{target}.json").exists()
    assert not (tmp_path / "records" / f"{target}.jsonl").exists()


def test_tp024_partial_delete_when_records_locked(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    once(tmp_path, ["/new 工作", "你好", "/exit"], clock=clock)
    target = last_id(tmp_path)
    records = tmp_path / "records" / f"{target}.jsonl"
    records.unlink()
    records.mkdir()  # 目录占用同名路径 → 记录删除失败
    (records / "child.txt").write_text("x", encoding="utf-8")
    clock.advance(10)

    result = once(tmp_path, ["/delete 工作", "y", "/exit"], clock=clock)
    assert f"已删除会话：工作（{target}）" in result.stdout
    assert "会话已删除，但记录文件删除失败：" in result.stdout
    assert "可稍后手工删除" in result.stdout
    assert not (sessions_dir(tmp_path) / f"{target}.json").exists()


# --- TP-025：删非当前不影响其他会话与记录 ---
def test_tp025_delete_non_current_keeps_others(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    once(tmp_path, ["/new 工作", "你好", "/exit"], clock=clock)
    work_id = last_id(tmp_path)
    clock.advance(10)
    once(tmp_path, ["/new 生活", "/exit"], clock=clock, argv=("--new-session",))
    life_id = last_id(tmp_path)
    clock.advance(10)

    result = once(tmp_path, ["/delete 工作", "y", "/exit"], clock=clock)
    assert f"已删除会话：工作（{work_id}）" in result.stdout
    assert last_id(tmp_path) == life_id  # 当前会话不变
    assert (sessions_dir(tmp_path) / f"{life_id}.json").exists()
    assert snapshot(tmp_path, life_id)["alias"] == "生活"


# --- TP-026：/reset 立即落盘 ---
def test_tp026_reset_persists_immediately(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    once(tmp_path, ["第一问", "/reset", "/exit"], clock=clock)
    session_id = last_id(tmp_path)
    payload = snapshot(tmp_path, session_id)
    assert payload["messages"] == []
    assert payload["completedTurns"] == 1  # 轮次统计不清零
    assert len(record_paths(tmp_path)[0].read_text(encoding="utf-8").splitlines()) == 2

    clock.advance(10)
    transport = make_transport()
    restored = once(tmp_path, ["/exit"], clock=clock, transport=transport)
    assert "已恢复上次会话" in restored.stdout
    assert transport.calls == []  # 重启不恢复旧上下文（无请求）
    assert "会话结束：1 轮" in restored.stdout


# --- TP-027：损坏快照隔离（见 TP-011）与备份路径可核 ---
def test_tp027_corrupt_backup_path_printed(tmp_path: Path) -> None:
    once(tmp_path, ["/exit"])
    session_id = last_id(tmp_path)
    (sessions_dir(tmp_path) / f"{session_id}.json").write_text("not json", encoding="utf-8")
    result = once(tmp_path, ["/exit"])
    backup = list(sessions_dir(tmp_path).glob(f"{session_id}.json.corrupt-*"))[0]
    assert str(backup) in result.stdout
    assert result.code == 0


# --- TP-029：两实例同目录/同会话 → 提示含会话 ID、不阻断、无半文件 ---
def test_tp029_second_instance_hint(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    once(tmp_path, ["你好", "/exit"], clock=clock)
    session_id = last_id(tmp_path)
    foreign = lockfile.acquire(tmp_path / "records", session_id)
    try:
        second = once(tmp_path, ["/exit"], clock=clock)
        assert "另一个会话" in second.stdout
        assert session_id in second.stdout
        assert second.stdout.count("另一个会话") == 1
        assert "错误类别" not in second.stderr
        assert (tmp_path / "records" / lockfile.LOCK_FILENAME).exists()  # 他人锁不得删除
    finally:
        foreign.release()
    for session_file in sessions_dir(tmp_path).glob("session-*.json"):
        json.loads(session_file.read_text(encoding="utf-8"))  # 无半文件


# --- TP-030：命令错误单行提示、不退出、不产生请求、不新增错误类目 ---
def test_tp030_command_errors_are_single_line(tmp_path: Path) -> None:
    transport = make_transport()
    result = once(
        tmp_path,
        ["/switch 9", "/switch abc", "/delete 9", "/switch 1 2", "/help extra", "/exit"],
        transport=transport,
    )
    assert transport.calls == []
    assert result.stderr == ""
    assert "错误类别" not in result.stdout
    assert "序号无效：9（共 1 个）" in result.stdout
    assert "会话不存在：abc" in result.stdout
    assert "会话不存在：1 2" in result.stdout
    assert "命令 /help 不接受参数（用法：/help）" in result.stdout
    assert result.code == 0


# --- TP-031：/help、--help、README 同源含四命令与 --new-session ---
def test_tp031_help_and_readme_include_session_commands(tmp_path: Path) -> None:
    from chat_harness import cli

    help_run = once(tmp_path, ["/help", "/exit"])
    for token in ("/new", "/list", "/switch", "/delete", "--new-session"):
        assert token in help_run.stdout

    out = drivers.TTYStringIO()
    err = drivers.TTYStringIO()
    code = cli.main(["--help"], stdin=drivers.ScriptedInput([]), stdout=out, stderr=err, env={})
    assert code == 0
    for token in ("/new", "/list", "/switch", "/delete", "--new-session"):
        assert token in out.getvalue()

    readme = (Path(__file__).resolve().parents[2] / "README.md").read_text(encoding="utf-8")
    for token in ("/new", "/list", "/switch", "/delete", "--new-session"):
        assert token in readme


# --- TP-032：无参 /delete 编号列表 → 序号/ID → 回显 → 仅 y 删除 ---
def test_tp032_delete_without_argument(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    work_id = seed_work_session(tmp_path, clock)
    clock.advance(10)
    once(tmp_path, ["/exit"], clock=clock, argv=("--new-session",))  # 当前=会话1
    clock.advance(10)

    result = once(tmp_path, ["/delete", "2", "y", "/exit"], clock=clock)
    assert "请输入要删除的序号或会话 ID（回车取消）：" in result.stdout
    assert "将删除会话：工作（" in result.stdout and "及其记录文件" in result.stdout
    assert f"已删除会话：工作（{work_id}）" in result.stdout


def test_tp032_delete_selection_inputs(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    once(tmp_path, ["/exit"], clock=clock)
    original = last_id(tmp_path)

    cancelled = once(tmp_path, ["/delete", "", "/exit"], clock=clock)
    assert "已取消删除" in cancelled.stdout

    invalid = once(tmp_path, ["/delete", "9", "/exit"], clock=clock)
    assert "序号无效：9（共 1 个）；可用 /list 查看" in invalid.stdout

    unknown = once(tmp_path, ["/delete", "abc", "/exit"], clock=clock)
    assert "会话不存在：abc" in unknown.stdout

    assert last_id(tmp_path) == original
    assert len(snapshot_ids(tmp_path)) == 1


def test_tp032_target_deleted_before_confirm(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    once(tmp_path, ["/new 工作", "/exit"], clock=clock)
    target = last_id(tmp_path)

    def hook(consumed: int) -> None:
        if consumed == 2:  # 读到确认行后、执行删除前，模拟其它实例删掉目标
            (sessions_dir(tmp_path) / f"{target}.json").unlink()

    stdin = HookedInput(["/delete 工作", "y", "/exit"], hook)
    result = once(tmp_path, ["unused"], clock=clock, stdin=stdin)
    assert "会话不存在：工作（" in result.stdout
    assert "（可能已被其它实例删除）；未执行删除" in result.stdout


# --- NFR：/list 与 /switch 解析在 100 会话规模下 ≤100ms；快照 ≤2MB ---
def test_nfr_list_and_resolve_under_100ms(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    store = SessionStore(tmp_path / "sessions", tmp_path / "records", clock)
    for _ in range(100):
        store.new()
        clock.advance(1)

    timings: list[float] = []
    for _ in range(5):
        started = time.monotonic()
        listed = store.list_sessions()
        store.resolve(listed[len(listed) // 2].session_id)
        timings.append(time.monotonic() - started)
    assert len(listed) == 100
    assert statistics.median(timings) < 0.1


def test_nfr_snapshot_size_for_500_turns(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    store = SessionStore(tmp_path / "sessions", tmp_path / "records", clock)
    base = store.new("工作").snapshot
    assert base is not None
    session = Session()
    ledger = UsageLedger()
    for index in range(500):
        session.append_turn(f"问题{index}：" + "问" * 20, f"回答{index}：" + "答" * 20, "deepseek-flash")
        ledger.add(3, 4)
    store.save(snapshot_of(session, ledger, base=base, now=clock.now()))
    assert store.snapshot_path(base.session_id).stat().st_size < 2 * 1024 * 1024


# --- §4.4 边界：恢复的历史 ≥32000 字符 → 启动提示建议 /reset（不静默截断） ---
def test_restored_long_history_notice(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    store = SessionStore(tmp_path / "sessions", tmp_path / "records", clock)
    base = store.new("工作").snapshot
    assert base is not None
    session = Session()
    session.append_turn("问" * 16001, "答" * 16000, "deepseek-flash")
    ledger = UsageLedger()
    store.save(snapshot_of(session, ledger, base=base, now=clock.now()))

    result = once(tmp_path, ["/exit"], clock=clock)
    assert "已恢复的历史较长（32001/32000 字符）" in result.stdout
    assert "建议 /reset" in result.stdout


# --- 假设 A-08：会话数超过建议上限只提示、不拒绝 ---
def test_sessions_limit_is_only_a_hint(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    store = SessionStore(tmp_path / "sessions", tmp_path / "records", clock)
    for _ in range(store_module.RECOMMENDED_MAX_SESSIONS + 1):
        store.new()
        clock.advance(1)

    result = once(tmp_path, ["/list", "/exit"], clock=clock)
    assert "会话数较多（101 个，建议不超过 100 个）" in result.stdout
    assert "/delete" in result.stdout  # 只提示入口，不拦截

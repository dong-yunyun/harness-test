"""独立验收级功能测试（测试角色）：REQ-20261202-001 多会话与持久化切换。

与开发用例（`tests/functional/test_sessions.py`、`tests/unit/test_session_store.py`）
**相互独立**：本文件按 `design-simple.md` §2/§4 的验收语义重新设计用例，断言对象是
外部可观察行为（终端文案、磁盘快照/指针/records、请求载荷、退出码），不引用开发用例的
断言与构造方式。用例编号与 `test-plan.md` §4 的 `TC-*` 一一对应。

全部离线：进程内假传输 + `FakeClock` + 注入的临时 `records/`、`sessions/`；
绝不写真实 `%USERPROFILE%\\.harness`（每个用例都显式传 `sessions_dir`/`record_dir`）。
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from chat_harness import cli as cli_module
from chat_harness import lockfile
from chat_harness import session_store as store_module
from chat_harness.clock import FakeClock
from chat_harness.session import Session, UsageLedger
from chat_harness.session_store import SessionStore
from chat_harness.session_store import snapshot_of as build_snapshot
from support import drivers

WALL = datetime(2026, 12, 3, 1, 0, 0, tzinfo=timezone.utc)
USAGE = {"prompt_tokens": 3, "completion_tokens": 4}
ID_PATTERN = re.compile(r"session-\d{8}-\d{6}-[0-9a-f]{4}")
ISO_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")


class Interrupted(BaseException):
    """模拟进程在落盘瞬间被强杀：`BaseException` 不会被降级逻辑吞掉。"""


class ProbeInput(drivers.ScriptedInput):
    """脚本化输入 + 探针：每读到一行后、该行被处理前回调（用于观察磁盘中间态）。"""

    def __init__(self, items, probe) -> None:
        super().__init__(items)
        self._probe = probe

    def readline(self) -> str:
        line = super().readline()
        self._probe(self.index)
        return line


# --- 驱动与断言辅助（不依赖被测模块内部实现） ---
def transport_with(*, count: int = 60, text: str = "回复") -> drivers.FakeTransport:
    return drivers.FakeTransport(
        [
            drivers.FakeResponse(chunks=[drivers.sse_bytes(text, usage=USAGE)])
            for _ in range(count)
        ]
    )


def run_harness(
    base: Path,
    lines,
    *,
    clock: FakeClock | None = None,
    argv=(),
    transport: object | None = None,
    sessions_dir: Path | None = None,
    stdin: object | None = None,
):
    return drivers.run_cli(
        lines,
        transport=transport if transport is not None else transport_with(),
        record_dir=Path(base) / "records",
        clock=clock if clock is not None else FakeClock(wall=WALL),
        argv=tuple(argv),
        config_path=Path(base) / "absent-config.json",
        stdin=stdin,
        sessions_dir=Path(sessions_dir) if sessions_dir is not None else None,
    )


def accepted(run) -> object:
    assert run.code == 0, f"退出码 {run.code}\nstdout=\n{run.stdout}\nstderr=\n{run.stderr}"
    return run


def sessions_root(base: Path) -> Path:
    return Path(base) / "sessions"


def records_root(base: Path) -> Path:
    return Path(base) / "records"


def pointer(base: Path) -> str:
    return (sessions_root(base) / ".last-session").read_text(encoding="utf-8").strip()


def snapshot_payload(base: Path, session_id: str) -> dict:
    return json.loads((sessions_root(base) / f"{session_id}.json").read_text(encoding="utf-8"))


def snapshot_ids(base: Path) -> list[str]:
    return sorted(path.stem for path in sessions_root(base).glob("session-*.json"))


def all_snapshots(base: Path) -> list[dict]:
    return [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(sessions_root(base).glob("session-*.json"))
    ]


def aliases_of(base: Path) -> list[str]:
    return [payload.get("alias") for payload in all_snapshots(base)]


def alias_id(base: Path, alias: str) -> str:
    matches = [payload for payload in all_snapshots(base) if payload.get("alias") == alias]
    assert matches, f"未找到别名 {alias} 的会话；现有别名 {aliases_of(base)}"
    return matches[0]["sessionId"]


def alias_of(base: Path, session_id: str) -> str:
    for payload in all_snapshots(base):
        if payload["sessionId"] == session_id:
            return str(payload["alias"])
    raise AssertionError(f"快照不存在：{session_id}")


def expected_order(base: Path) -> list[str]:
    """按设计口径独立计算列表顺序：lastUsedAt 降序 → updatedAt 降序 → ID 升序。

    `/list` 与无参选择共用同一顺序；同一 `lastUsedAt` 的并列项由 ID 兜底，
    用该口径做基准可避免依赖随机十六进制后缀的偶然顺序。
    """
    payloads = all_snapshots(base)
    payloads.sort(key=lambda payload: payload["sessionId"])
    payloads.sort(key=lambda payload: payload["updatedAt"], reverse=True)
    payloads.sort(key=lambda payload: payload["lastUsedAt"], reverse=True)
    return [payload["sessionId"] for payload in payloads]


def record_files(base: Path) -> list[Path]:
    root = records_root(base)
    return sorted(root.glob("session-*.jsonl")) if root.exists() else []


def record_rows(path: Path) -> list[dict]:
    text = Path(path).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def read_tree(directory: Path) -> dict[str, bytes]:
    root = Path(directory)
    return {path.name: path.read_bytes() for path in sorted(root.iterdir()) if path.is_file()}


def table_rows(stdout: str) -> list[dict]:
    """解析 `/list`（及无参选择）打印的会话表行，返回结构化行。

    行格式（`render.sessions_table`，设计 §4.3）：`<序号>  {*|空格} <别名>   <ID>  <轮次> 轮  <时间>`。
    当前会话行在别名前多一个 `*` 记号（mark 列），非当前行该位置被空白合并，
    因此 `*` 只在"紧邻 ID 之前"的倒数第二个 token 上；别名恒为 ID 前一个 token。
    """
    rows: list[dict] = []
    for line in stdout.splitlines():
        head = re.match(r"^\s+(\d+)\s+(.*)$", line)
        if head is None:
            continue
        tokens = head.group(2).split()
        position = next(
            (index for index, token in enumerate(tokens) if ID_PATTERN.fullmatch(token)), None
        )
        if position is None or len(tokens) < position + 4:
            continue
        marked = position >= 2 and tokens[position - 2] == "*"
        rows.append(
            {
                "index": int(head.group(1)),
                "mark": "*" if marked else " ",
                "alias": tokens[position - 1],
                "id": tokens[position],
                "turns": int(tokens[position + 1]),
                "last_used": tokens[position + 3],
            }
        )
    return rows


def seed_history_session(base: Path, clock: FakeClock, total_chars: int, *, alias: str = "历史") -> str:
    """直接构造一份"历史消息总字符数 = total_chars"的会话快照（上下文边界用）。"""
    store = SessionStore(sessions_root(base), records_root(base), clock)
    created = store.new(alias).snapshot
    assert created is not None
    session = Session()
    session.begin_turn()
    session.append_turn("问" * (total_chars - 2), "回复", "deepseek-flash")
    ledger = UsageLedger()
    ledger.add(3, 4)
    store.save(build_snapshot(session, ledger, base=created, now=clock.now()))
    return created.session_id


# =========================================================================
# A. 会话标识与别名（REQ-001）
# =========================================================================
# TC-001 / TP-001 / REQ-001
def test_tc001_session_id_format_and_file_mapping(tmp_path: Path) -> None:
    run = accepted(run_harness(tmp_path, ["你好", "/exit"]))
    session_id = pointer(tmp_path)
    assert ID_PATTERN.fullmatch(session_id), session_id
    assert f"已新建会话：会话1（{session_id}，0 轮）" in run.stdout
    assert (sessions_root(tmp_path) / f"{session_id}.json").exists()
    assert [path.name for path in record_files(tmp_path)] == [f"{session_id}.jsonl"]
    assert snapshot_payload(tmp_path, session_id)["sessionId"] == session_id


# TC-002 / TP-002 / REQ-001
def test_tc002_switch_by_alias_restores_and_moves_pointer(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["/new 工作", "你好", "/exit"], clock=clock))
    work_id = pointer(tmp_path)
    clock.advance(10)
    accepted(run_harness(tmp_path, ["/exit"], clock=clock, argv=("--new-session",)))

    switch = accepted(run_harness(tmp_path, ["/switch 工作", "/list", "/exit"], clock=clock))
    assert f"已切换到会话：工作（{work_id}，1 轮）" in switch.stdout
    assert pointer(tmp_path) == work_id
    rows = table_rows(switch.stdout)
    marked = [row for row in rows if row["mark"] == "*"]
    assert len(marked) == 1 and marked[0]["id"] == work_id and marked[0]["alias"] == "工作"


# TC-003 / TP-003 / REQ-001
def test_tc003_duplicate_alias_resolves_most_recently_used(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["/new 工作", "/exit"], clock=clock))
    clock.advance(10)
    accepted(run_harness(tmp_path, ["/new 工作", "/exit"], clock=clock, argv=("--new-session",)))
    clock.advance(10)

    expected = max(
        (payload for payload in all_snapshots(tmp_path) if payload["alias"] == "工作"),
        key=lambda payload: (payload["lastUsedAt"], payload["updatedAt"], payload["sessionId"]),
    )
    run = accepted(run_harness(tmp_path, ["/switch 工作", "/list", "/exit"], clock=clock))
    assert f"（{expected['sessionId']}，0 轮）" in run.stdout
    assert pointer(tmp_path) == expected["sessionId"]
    # 列表同时显示两个同名别名的不同 ID（可人工区分）
    duplicate_ids = {
        payload["sessionId"] for payload in all_snapshots(tmp_path) if payload["alias"] == "工作"
    }
    assert len(duplicate_ids) == 2
    for session_id in duplicate_ids:
        assert session_id in run.stdout


# TC-004 / TP-004、TP-015 / REQ-001、REQ-004
@pytest.mark.parametrize("bad_alias", ["有 空格", "a/b", "a:b", ".", "..", "CON", "x" * 21])
def test_tc004_illegal_alias_is_rejected_without_side_effects(
    tmp_path: Path, bad_alias: str
) -> None:
    run = accepted(run_harness(tmp_path, ["/new 工作", f"/new {bad_alias}", "/list", "/exit"]))
    assert run.stdout.count("别名不合法") == 1
    assert "未创建会话" in run.stdout
    assert "已新建会话：工作（" in run.stdout
    assert bad_alias.strip() not in aliases_of(tmp_path)
    assert pointer(tmp_path) == alias_id(tmp_path, "工作")
    assert len(snapshot_ids(tmp_path)) == 2  # 启动的 会话1 + 工作


# TC-005 / REQ-001（假设 A-01 边界）
def test_tc005_alias_length_boundary_20_accepted_21_rejected(tmp_path: Path) -> None:
    run = accepted(
        run_harness(tmp_path, [f"/new {'备' * 20}", f"/new {'备' * 21}", "/exit"])
    )
    assert f"已新建会话：{'备' * 20}（" in run.stdout
    assert run.stdout.count("别名不合法") == 1
    assert "备" * 20 in aliases_of(tmp_path)
    assert "备" * 21 not in aliases_of(tmp_path)


# TC-006 / TP-018（解析优先级）/ REQ-001、REQ-004
def test_tc006_numeric_alias_beats_ordinal_then_falls_back(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["/new 2", "/exit"], clock=clock))
    numeric_alias_id = pointer(tmp_path)
    clock.advance(10)
    accepted(run_harness(tmp_path, ["/exit"], clock=clock, argv=("--new-session",)))
    clock.advance(10)
    accepted(run_harness(tmp_path, ["/exit"], clock=clock, argv=("--new-session",)))
    clock.advance(10)

    # 解析发生在任何落盘之前：以 run 前的磁盘顺序（设计口径）作为期望基准
    first_in_order = expected_order(tmp_path)[0]
    run = accepted(run_harness(tmp_path, ["/switch 2", "/switch 1", "/exit"], clock=clock))
    # "2" 命中的是别名 2，而不是列表第 2 项
    assert f"已切换到会话：2（{numeric_alias_id}，" in run.stdout
    # 没有别名 "1" 时，纯数字回退为序号 → 列表第 1 项（最近使用的那一个）
    assert f"已切换到会话：{alias_of(tmp_path, first_in_order)}（{first_in_order}，" in run.stdout
    assert pointer(tmp_path) == first_in_order


# TC-007 / REQ-001（假设 A-01：大小写敏感）
def test_tc007_alias_is_case_sensitive(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["/new Work", "/exit"], clock=clock))
    work_id = pointer(tmp_path)
    clock.advance(10)
    accepted(run_harness(tmp_path, ["/exit"], clock=clock, argv=("--new-session",)))

    run = accepted(run_harness(tmp_path, ["/switch work", "/switch Work", "/exit"], clock=clock))
    assert "会话不存在：work" in run.stdout
    assert f"已切换到会话：Work（{work_id}，" in run.stdout
    assert pointer(tmp_path) == work_id


# TC-008 / REQ-001（参数切分：首尾空白被裁掉）
def test_tc008_alias_surrounding_whitespace_is_trimmed(tmp_path: Path) -> None:
    run = accepted(run_harness(tmp_path, ["/new   工作   ", "/exit"]))
    assert "已新建会话：工作（" in run.stdout
    assert "工作" in aliases_of(tmp_path)


# =========================================================================
# B. 持久化（REQ-002）
# =========================================================================
# TC-010 / TP-005 / REQ-002
def test_tc010_snapshot_contract_after_two_turns(tmp_path: Path) -> None:
    run = accepted(run_harness(tmp_path, ["第一问", "第二问", "/exit"]))
    session_id = pointer(tmp_path)
    payload = snapshot_payload(tmp_path, session_id)

    assert list(payload) == list(store_module.SNAPSHOT_KEYS)
    assert payload["version"] == 1
    assert payload["sessionId"] == session_id
    assert payload["completedTurns"] == 2 and payload["turnNo"] == 2
    assert [message["role"] for message in payload["messages"]] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]
    assert [message["content"] for message in payload["messages"]] == [
        "第一问",
        "回复",
        "第二问",
        "回复",
    ]
    assert all(set(message) == {"role", "content"} for message in payload["messages"])
    assert payload["usage"] == {"in": 6, "out": 8, "unavailableTurns": 0}
    assert "tokens: 本轮 输入 3 / 输出 4　累计 输入 6 / 输出 8" in run.stdout


# TC-011 / REQ-002（每成功轮即落盘，而不是只在退出时落盘）
def test_tc011_each_successful_turn_is_persisted_immediately(tmp_path: Path) -> None:
    captured: dict[str, dict] = {}

    def probe(consumed: int) -> None:
        if consumed == 2:  # 第一轮已处理、`/exit` 尚未处理
            captured["payload"] = snapshot_payload(tmp_path, pointer(tmp_path))

    stdin = ProbeInput(["第一问", "/exit"], probe)
    accepted(run_harness(tmp_path, [], stdin=stdin))
    assert captured["payload"]["completedTurns"] == 1
    assert [m["content"] for m in captured["payload"]["messages"]] == ["第一问", "回复"]


# TC-012 / TP-026 / REQ-002、C-09
def test_tc012_reset_persists_immediately_and_restart_keeps_context_empty(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["第一问", "/reset", "/exit"], clock=clock))
    session_id = pointer(tmp_path)
    payload = snapshot_payload(tmp_path, session_id)
    assert payload["messages"] == []
    assert payload["completedTurns"] == 1 and payload["turnNo"] == 1  # 轮次统计不清零
    assert len(record_rows(record_files(tmp_path)[0])) == 2  # records 不动

    clock.advance(10)
    transport = transport_with()
    resumed = accepted(run_harness(tmp_path, ["/exit"], clock=clock, transport=transport))
    assert "已恢复上次会话" in resumed.stdout
    assert transport.calls == []  # 重启不恢复旧上下文（没有请求）
    assert "会话结束：1 轮" in resumed.stdout


# TC-013 / TP-006 / REQ-002（原子替换：替换前被强杀 → 旧快照仍完整）
def test_tc013_kill_before_atomic_replace_keeps_complete_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_replace = os.replace
    counter = {"json": 0}

    def flaky(src, dst) -> None:
        if str(dst).endswith(".json"):
            counter["json"] += 1
            if counter["json"] == 2:  # 启动写 #1；第一轮快照写 #2 → 强杀
                raise Interrupted()
        real_replace(src, dst)

    monkeypatch.setattr(store_module.os, "replace", flaky)
    try:
        with pytest.raises(Interrupted):
            run_harness(tmp_path, ["第一问", "/exit"])
    finally:
        monkeypatch.undo()

    session_id = pointer(tmp_path)
    payload = snapshot_payload(tmp_path, session_id)  # 目标文件仍是完整可解析 JSON
    assert payload["messages"] == []  # 崩溃发生在保存本轮之前 → 旧完整状态
    resumed = accepted(run_harness(tmp_path, ["/exit"]))
    assert "已恢复上次会话" in resumed.stdout


# TC-014 / TP-007 / REQ-002（写失败降级：一次性提示、对话继续、退出码 0）
def test_tc014_snapshot_write_failure_degrades_once_and_continues(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    run = run_harness(tmp_path, ["你好", "/exit"], sessions_dir=blocker)

    assert run.code == 0
    assert run.stdout.count("会话快照写入失败") == 1
    assert "回复" in run.stdout
    assert "（会话未持久化）" in run.stdout
    assert len(record_files(tmp_path)) == 1  # records 不受影响


# TC-015 / REQ-002（降级后不允许新建，避免丢内存会话）
def test_tc015_new_is_blocked_after_snapshot_degrade(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    run = accepted(run_harness(tmp_path, ["/new 工作", "/exit"], sessions_dir=blocker))
    assert "当前会话无法持久化，已取消新建" in run.stdout
    assert "已新建会话：工作（" not in run.stdout
    assert "会话：会话1（" in run.stdout  # 当前会话未改变


# TC-017 / TP-008 / REQ-002、REQ-005（records 契约不变 + 切换后重绑到目标会话）
def test_tc017_records_contract_and_rebinding_on_switch(tmp_path: Path) -> None:
    accepted(
        run_harness(
            tmp_path,
            ["第一问", "/new 工作", "第二问", "/switch 会话1", "第三问", "/exit"],
        )
    )
    session_a = alias_id(tmp_path, "会话1")
    session_b = alias_id(tmp_path, "工作")
    files = {path.stem: path for path in record_files(tmp_path)}
    assert set(files) == {session_a, session_b}

    rows_a = record_rows(files[session_a])
    rows_b = record_rows(files[session_b])
    # 只写不读：切回 A 时记录文件按本次运行重写，不含 B 的内容
    assert [row["content"] for row in rows_a if row["role"] == "user"] == ["第三问"]
    assert [row["content"] for row in rows_b if row["role"] == "user"] == ["第二问"]
    for session_id, rows in ((session_a, rows_a), (session_b, rows_b)):
        for row in rows:
            expected = {"ts", "session", "role", "content", "model"}
            if row["role"] == "assistant":
                expected |= {"tokens", "usageStatus"}
            assert set(row) == expected
            assert row["session"] == session_id[len("session-") :]
    assert rows_b[1]["tokens"] == {"in": 3, "out": 4}
    assert rows_b[1]["usageStatus"] == "ok"


# TC-018 / C-11 / REQ-005（安全：快照不含密钥/模型/地址字段）
def test_tc018_snapshot_has_no_credential_model_or_endpoint(tmp_path: Path) -> None:
    accepted(run_harness(tmp_path, ["你好", "/exit"]))
    session_id = pointer(tmp_path)
    raw = (sessions_root(tmp_path) / f"{session_id}.json").read_text(encoding="utf-8")
    payload = snapshot_payload(tmp_path, session_id)

    for forbidden in ("api_key", "apiKey", "authorization", "model", "baseUrl", "base_url"):
        assert forbidden not in payload
    assert "sk-" not in raw
    assert "deepseek-flash" not in raw
    assert "api.deepseek.com" not in raw


# TC-019 / REQ-005（兼容性：UTF-8 无 BOM、`\n` 换行、indent=2、中文不受损）
def test_tc019_snapshot_encoding_and_newlines(tmp_path: Path) -> None:
    accepted(run_harness(tmp_path, ["/new 工作", "中文消息🙂", "/exit"]))
    session_id = pointer(tmp_path)
    path = sessions_root(tmp_path) / f"{session_id}.json"
    raw = path.read_bytes()

    assert not raw.startswith(b"\xef\xbb\xbf")  # 无 BOM
    assert b"\r\n" not in raw  # newline="\n"
    assert "工作".encode("utf-8") in raw  # 中文原样（ensure_ascii=False）
    text = raw.decode("utf-8")
    assert '\n  "version": 1,' in text  # indent=2
    assert text.endswith("\n")
    assert "中文消息🙂" in text
    # 别名不进入文件名（文件名纯 ASCII、保持 session-<stamp>-<hex4>.json）
    assert "工作" not in path.name


# TC-020 / REQ-002（正常退出后无 .tmp/半文件残留）
def test_tc020_no_temporary_files_after_clean_exit(tmp_path: Path) -> None:
    accepted(run_harness(tmp_path, ["你好", "/exit"]))
    session_id = pointer(tmp_path)
    assert set(read_tree(sessions_root(tmp_path))) == {f"{session_id}.json", ".last-session"}
    assert set(read_tree(records_root(tmp_path))) == {f"{session_id}.jsonl"}
    assert not list(sessions_root(tmp_path).glob("*.tmp"))
    assert not list(records_root(tmp_path).glob("*.tmp"))


# =========================================================================
# C. 启动恢复（REQ-003）
# =========================================================================
# TC-021 / TP-009 / REQ-003
def test_tc021_restart_continues_messages_turn_number_and_ledger(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["第一问", "第二问", "/exit"], clock=clock))
    session_id = pointer(tmp_path)
    clock.advance(60)

    transport = transport_with()
    second = accepted(run_harness(tmp_path, ["第三问", "/exit"], clock=clock, transport=transport))
    assert f"已恢复上次会话：会话1（{session_id}，2 轮）" in second.stdout
    assert [message["content"] for message in transport.calls[0]["messages"]] == [
        "第一问",
        "回复",
        "第二问",
        "回复",
        "第三问",
    ]
    fields = drivers.event_fields(drivers.event_lines(second.stdout)[0])
    assert fields["turn"] == "3"
    assert "累计 输入 9 / 输出 12" in second.stdout
    payload = snapshot_payload(tmp_path, session_id)
    assert payload["completedTurns"] == 3 and payload["turnNo"] == 3


# TC-022 / TP-010 / REQ-003
def test_tc022_first_start_creates_a_blank_session(tmp_path: Path) -> None:
    run = accepted(run_harness(tmp_path, ["/exit"]))
    session_id = pointer(tmp_path)
    assert f"已新建会话：会话1（{session_id}，0 轮）" in run.stdout
    assert snapshot_payload(tmp_path, session_id)["messages"] == []
    assert "会话结束：0 轮，累计 0 tokens" in run.stdout


# TC-023 / TP-011、TP-028 / REQ-003
@pytest.mark.parametrize("mode", ["missing", "stale", "garbage"])
def test_tc023_pointer_anomalies_fall_back_to_new_session(tmp_path: Path, mode: str) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["你好", "/exit"], clock=clock))
    old_id = pointer(tmp_path)
    pointer_path = sessions_root(tmp_path) / ".last-session"
    if mode == "missing":
        pointer_path.unlink()
    elif mode == "stale":
        pointer_path.write_text("session-20260101-000000-dead\n", encoding="utf-8")
    else:
        pointer_path.write_text("这不是会话 ID\n", encoding="utf-8")
    clock.advance(10)

    run = accepted(run_harness(tmp_path, ["/exit"], clock=clock))
    assert "已新建会话" in run.stdout
    assert pointer(tmp_path) != old_id
    assert (sessions_root(tmp_path) / f"{old_id}.json").exists()  # 原文件保留
    if mode == "stale":
        assert "上次会话不可用" in run.stdout


# TC-024 / TP-027 / REQ-003
def test_tc024_corrupt_snapshot_is_quarantined_then_new_session(tmp_path: Path) -> None:
    accepted(run_harness(tmp_path, ["你好", "/exit"]))
    session_id = pointer(tmp_path)
    original = "{这不是合法 JSON"
    (sessions_root(tmp_path) / f"{session_id}.json").write_text(original, encoding="utf-8")

    run = accepted(run_harness(tmp_path, ["/exit"]))
    assert "会话快照不可读" in run.stdout
    assert "已另存备份" in run.stdout
    backups = list(sessions_root(tmp_path).glob(f"{session_id}.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == original
    assert not (sessions_root(tmp_path) / f"{session_id}.json").exists()
    assert str(backups[0]) in run.stdout
    assert "已新建会话" in run.stdout


# TC-025 / TP-012 / REQ-003
def test_tc025_new_session_flag_skips_restore(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["你好", "/exit"], clock=clock))
    old_id = pointer(tmp_path)
    clock.advance(10)

    run = accepted(run_harness(tmp_path, ["/exit"], clock=clock, argv=("--new-session",)))
    assert "已跳过恢复，新建会话：会话2（" in run.stdout
    assert pointer(tmp_path) != old_id
    assert snapshot_payload(tmp_path, old_id)["completedTurns"] == 1  # 旧会话原样保留


# TC-026 / TP-009 / REQ-003（两次重启后轮号仍连续）
def test_tc026_turn_number_stays_continuous_across_restarts(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["第一问", "/exit"], clock=clock))
    clock.advance(10)
    accepted(run_harness(tmp_path, ["第二问", "/exit"], clock=clock))
    session_id = pointer(tmp_path)
    payload = snapshot_payload(tmp_path, session_id)
    assert payload["turnNo"] == 2 and payload["completedTurns"] == 2

    clock.advance(10)
    third = accepted(run_harness(tmp_path, ["第三问", "/exit"], clock=clock))
    assert drivers.event_fields(drivers.event_lines(third.stdout)[0])["turn"] == "3"


# TC-027 / REQ-003、REQ-004（损坏快照不进入列表，且不影响其它会话）
def test_tc027_list_skips_corrupt_snapshot(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    store = SessionStore(sessions_root(tmp_path), records_root(tmp_path), clock)
    first = store.new("工作").snapshot
    clock.advance(1)
    second = store.new("生活").snapshot
    assert first is not None and second is not None
    store.set_current(first.session_id)
    (sessions_root(tmp_path) / f"{second.session_id}.json").write_text("{}", encoding="utf-8")

    run = accepted(run_harness(tmp_path, ["/list", "/exit"], clock=clock))
    assert second.session_id not in run.stdout
    assert first.session_id in run.stdout
    assert "共 1 个" in run.stdout
    assert (sessions_root(tmp_path) / f"{second.session_id}.json").exists()  # 未被动过


# TC-028 / TP-031 / REQ-005（`--help` 不装载配置：无密钥也正常退出 0）
def test_tc028_help_flag_works_without_api_key() -> None:
    out = drivers.TTYStringIO()
    err = drivers.TTYStringIO()
    code = cli_module.main(
        ["--help"], stdin=drivers.ScriptedInput([]), stdout=out, stderr=err, env={}
    )
    assert code == 0
    text = out.getvalue()
    for token in ("/help", "/reset", "/exit", "/new", "/list", "/switch", "/delete", "--new-session"):
        assert token in text
    assert "配置错误" not in err.getvalue()


# =========================================================================
# D. 四命令（REQ-004）
# =========================================================================
# TC-030 / TP-013 / REQ-004
def test_tc030_new_with_alias_creates_and_switches(tmp_path: Path) -> None:
    run = accepted(run_harness(tmp_path, ["/new 工作", "/list", "/exit"]))
    work_id = alias_id(tmp_path, "工作")
    assert f"已新建会话：工作（{work_id}，0 轮）" in run.stdout
    rows = table_rows(run.stdout)
    marked = [row for row in rows if row["mark"] == "*"]
    assert len(marked) == 1 and marked[0]["id"] == work_id
    assert snapshot_payload(tmp_path, work_id)["completedTurns"] == 0
    assert snapshot_payload(tmp_path, alias_id(tmp_path, "会话1"))["completedTurns"] == 0


# TC-031 / TP-014 / REQ-004
def test_tc031_auto_alias_reuses_smallest_free_number(tmp_path: Path) -> None:
    run = accepted(
        run_harness(
            tmp_path,
            ["/new", "/new", "/delete 会话2", "y", "/new", "/exit"],
        )
    )
    assert run.stdout.count("已新建会话：会话2（") == 2
    assert "已新建会话：会话3（" in run.stdout
    assert sorted(aliases_of(tmp_path)) == ["会话1", "会话2", "会话3"]


# TC-032 / TP-015 / REQ-004（非法别名零写入：不落盘、不刷新最近使用时间）
def test_tc032_illegal_alias_writes_nothing_to_disk(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["/new 工作", "/exit"], clock=clock))
    before = read_tree(sessions_root(tmp_path))
    before_pointer = pointer(tmp_path)
    captured: dict[str, dict] = {}

    def probe(consumed: int) -> None:
        if consumed == 1:
            clock.advance(60)  # 若发生落盘，时间戳必然变化 → 可被下方断言识别
        elif consumed == 2:
            captured["tree"] = read_tree(sessions_root(tmp_path))

    stdin = ProbeInput(["/new 有 空格", "/exit"], probe)
    run = accepted(run_harness(tmp_path, [], clock=clock, stdin=stdin))
    assert run.stdout.count("别名不合法") == 1
    assert captured["tree"] == before  # 未重写任何快照/指针
    assert pointer(tmp_path) == before_pointer
    # 反证：退出时的正常落盘确实会改变快照内容（证明上面的比较有判别力）
    assert read_tree(sessions_root(tmp_path)) != before


# TC-033 / TP-016 / REQ-004
def test_tc033_list_orders_by_recent_use_and_marks_current(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["/exit"], clock=clock))
    clock.advance(1)
    accepted(run_harness(tmp_path, ["/exit"], clock=clock, argv=("--new-session",)))
    clock.advance(1)
    accepted(run_harness(tmp_path, ["/new 工作", "你好", "/exit"], clock=clock))
    clock.advance(1)

    order = expected_order(tmp_path)  # `/list` 不落盘：run 前顺序即渲染顺序
    run = accepted(run_harness(tmp_path, ["/list", "/exit"], clock=clock))
    assert "会话列表（共 3 个，* 为当前）：" in run.stdout
    rows = table_rows(run.stdout)
    assert [row["index"] for row in rows] == [1, 2, 3]
    assert [row["id"] for row in rows] == order
    assert [row["alias"] for row in rows] == [alias_of(tmp_path, session_id) for session_id in order]
    turns = {
        payload["sessionId"]: payload["completedTurns"] for payload in all_snapshots(tmp_path)
    }
    assert [row["turns"] for row in rows] == [turns[session_id] for session_id in order]
    assert turns[alias_id(tmp_path, "工作")] == 1
    assert sorted(turns.values()) == [0, 0, 1]  # 0 轮会话按 "0 轮" 展示
    marked = [row for row in rows if row["mark"] == "*"]
    assert len(marked) == 1 and marked[0]["id"] == pointer(tmp_path)
    assert all(ISO_PATTERN.fullmatch(row["last_used"]) for row in rows)


# TC-034 / TP-030 / REQ-004
def test_tc034_list_rejects_argument(tmp_path: Path) -> None:
    run = accepted(run_harness(tmp_path, ["/list extra", "/exit"]))
    assert "命令 /list 不接受参数（用法：/list）" in run.stdout


# TC-035 / TP-017 / REQ-004（A→B→A：消息、轮次、台账均不串）
def test_tc035_switch_roundtrip_keeps_context_and_ledger_separate(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["第一问", "/new 工作", "第二问", "/exit"], clock=clock))
    session_a = alias_id(tmp_path, "会话1")
    session_b = alias_id(tmp_path, "工作")
    clock.advance(10)

    transport = transport_with()
    run = accepted(
        run_harness(
            tmp_path,
            ["/switch 会话1", "第三问", "/switch 工作", "第四问", "/exit"],
            clock=clock,
            transport=transport,
        )
    )
    assert [m["content"] for m in transport.calls[0]["messages"]] == ["第一问", "回复", "第三问"]
    assert [m["content"] for m in transport.calls[1]["messages"]] == ["第二问", "回复", "第四问"]
    turns = [
        drivers.event_fields(line)["turn"] for line in drivers.event_lines(run.stdout)
    ]
    assert turns == ["2", "2"]
    assert run.stdout.count("累计 输入 6 / 输出 8") == 2  # 两个会话各自只有自己的 3/4 起始台账
    assert snapshot_payload(tmp_path, session_a)["completedTurns"] == 2
    assert snapshot_payload(tmp_path, session_b)["completedTurns"] == 2


# TC-036 / TP-002、TP-017 / REQ-004（按会话 ID 精确切换）
def test_tc036_switch_by_session_id(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["/new 工作", "你好", "/exit"], clock=clock))
    work_id = pointer(tmp_path)
    clock.advance(10)
    accepted(run_harness(tmp_path, ["/exit"], clock=clock, argv=("--new-session",)))

    run = accepted(run_harness(tmp_path, [f"/switch {work_id}", "/exit"], clock=clock))
    assert f"已切换到会话：工作（{work_id}，1 轮）" in run.stdout
    assert pointer(tmp_path) == work_id


# TC-037 / TP-018 / REQ-004（无参 /switch → 编号列表 → 序号）
def test_tc037_switch_without_argument_by_ordinal(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["/exit"], clock=clock))
    clock.advance(10)
    accepted(run_harness(tmp_path, ["/exit"], clock=clock, argv=("--new-session",)))
    clock.advance(10)
    accepted(run_harness(tmp_path, ["/new 工作", "/exit"], clock=clock))
    clock.advance(10)

    order = expected_order(tmp_path)  # 选择发生在落盘之前 → run 前顺序即列表顺序
    target = order[1]
    run = accepted(run_harness(tmp_path, ["/switch", "2", "/exit"], clock=clock))
    assert "请输入要切换的会话序号或 ID（回车取消）：" in run.stdout
    assert f"已切换到会话：{alias_of(tmp_path, target)}（{target}，0 轮）" in run.stdout
    assert pointer(tmp_path) == target


# TC-038 / TP-018 / REQ-004（无参 /switch → 输入会话 ID）
def test_tc038_switch_without_argument_by_id(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["/new 工作", "你好", "/exit"], clock=clock))
    work_id = pointer(tmp_path)
    clock.advance(10)
    accepted(run_harness(tmp_path, ["/exit"], clock=clock, argv=("--new-session",)))

    run = accepted(run_harness(tmp_path, ["/switch", work_id, "/exit"], clock=clock))
    assert f"已切换到会话：工作（{work_id}，1 轮）" in run.stdout
    assert pointer(tmp_path) == work_id


# TC-039 / TP-018、TP-030 / REQ-004
def test_tc039_switch_cancel_out_of_range_and_unknown_keep_current(tmp_path: Path) -> None:
    transport = transport_with()
    accepted(run_harness(tmp_path, ["/exit"], transport=transport))  # 先建出唯一会话
    original = pointer(tmp_path)
    run = accepted(
        run_harness(
            tmp_path,
            ["/switch", "", "/switch 9", "/switch abc", "/exit"],
            transport=transport,
        )
    )
    assert "已取消切换" in run.stdout
    assert "序号无效：9（共 1 个）；可用 /list 查看" in run.stdout
    assert "会话不存在：abc" in run.stdout
    assert pointer(tmp_path) == original
    assert len(snapshot_ids(tmp_path)) == 1
    assert transport.calls == []  # 命令失败不产生请求
    assert run.stderr == ""


# TC-040 / §4.4 / REQ-004（切换指向损坏快照）
def test_tc040_switch_to_corrupt_snapshot_is_refused(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    store = SessionStore(sessions_root(tmp_path), records_root(tmp_path), clock)
    valid = store.new("工作").snapshot
    clock.advance(1)
    broken = store.new("生活").snapshot
    assert valid is not None and broken is not None
    store.set_current(valid.session_id)
    (sessions_root(tmp_path) / f"{broken.session_id}.json").write_text("{坏", encoding="utf-8")

    by_id = accepted(run_harness(tmp_path, [f"/switch {broken.session_id}", "/exit"], clock=clock))
    assert "会话快照不可读" in by_id.stdout
    assert "未切换" in by_id.stdout
    assert pointer(tmp_path) == valid.session_id
    # 损坏快照不进入索引，按别名解析表现为"不存在"（不误判成别的会话）
    by_alias = accepted(run_harness(tmp_path, ["/switch 生活", "/exit"], clock=clock))
    assert "会话不存在：生活" in by_alias.stdout
    assert pointer(tmp_path) == valid.session_id


# TC-041 / TP-021 / REQ-004（仅小写 y 才删除）
@pytest.mark.parametrize("confirm", ["Y", "是", "yes", "n", "", "y ", "Ｙ"])
def test_tc041_delete_requires_lowercase_y(tmp_path: Path, confirm: str) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["/new 工作", "你好", "/exit"], clock=clock))
    target = pointer(tmp_path)
    clock.advance(10)
    accepted(run_harness(tmp_path, ["/exit"], clock=clock, argv=("--new-session",)))

    run = accepted(run_harness(tmp_path, ["/delete 工作", confirm, "/exit"], clock=clock))
    assert "将删除会话：工作（" in run.stdout
    assert "已取消删除：工作（" in run.stdout
    assert "未做任何改动" in run.stdout
    assert (sessions_root(tmp_path) / f"{target}.json").exists()
    assert (records_root(tmp_path) / f"{target}.jsonl").exists()


# TC-042 / TP-024 / REQ-004
def test_tc042_delete_with_lowercase_y_removes_snapshot_and_records(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["/new 工作", "你好", "/exit"], clock=clock))
    target = pointer(tmp_path)
    assert (records_root(tmp_path) / f"{target}.jsonl").exists()
    clock.advance(10)
    accepted(run_harness(tmp_path, ["/exit"], clock=clock, argv=("--new-session",)))
    survivor = pointer(tmp_path)

    run = accepted(run_harness(tmp_path, ["/delete 工作", "y", "/exit"], clock=clock))
    assert f"已删除会话：工作（{target}）" in run.stdout
    assert not (sessions_root(tmp_path) / f"{target}.json").exists()
    assert not (records_root(tmp_path) / f"{target}.jsonl").exists()
    assert pointer(tmp_path) == survivor


# TC-043 / TP-022 / REQ-004（删当前 → 切到最近使用的其他会话）
def test_tc043_delete_current_switches_to_most_recent_other(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["/new 工作", "你好", "/exit"], clock=clock))
    work_id = pointer(tmp_path)
    clock.advance(10)
    accepted(run_harness(tmp_path, ["/new 生活", "/exit"], clock=clock, argv=("--new-session",)))
    clock.advance(10)
    accepted(run_harness(tmp_path, ["/switch 工作", "/exit"], clock=clock))
    clock.advance(10)
    accepted(run_harness(tmp_path, ["/exit"], clock=clock, argv=("--new-session",)))
    clock.advance(10)

    doomed = pointer(tmp_path)
    remaining = [session_id for session_id in expected_order(tmp_path) if session_id != doomed]
    expected = remaining[0]  # 删除前按设计口径算出的"最近使用的其他会话"
    run = accepted(run_harness(tmp_path, [f"/delete {doomed}", "y", "/exit"], clock=clock))
    assert "已删除会话：" in run.stdout
    assert f"已切换到会话：{alias_of(tmp_path, expected)}（{expected}，" in run.stdout
    assert pointer(tmp_path) == expected
    assert alias_of(tmp_path, expected) in {"工作", "生活"}
    assert not (sessions_root(tmp_path) / f"{doomed}.json").exists()
    assert (sessions_root(tmp_path) / f"{work_id}.json").exists()


# TC-044 / TP-023 / REQ-004（删最后一个 → 自动新建空白会话）
def test_tc044_delete_last_creates_blank_session(tmp_path: Path) -> None:
    accepted(run_harness(tmp_path, ["你好", "/exit"]))
    old_id = pointer(tmp_path)
    old_records = records_root(tmp_path) / f"{old_id}.jsonl"
    assert old_records.exists()

    run = accepted(run_harness(tmp_path, ["/delete 会话1", "y", "/exit"]))
    assert f"已删除会话：会话1（{old_id}）" in run.stdout
    assert "已新建会话：会话1（" in run.stdout
    new_id = pointer(tmp_path)
    assert new_id != old_id
    payload = snapshot_payload(tmp_path, new_id)
    assert payload["messages"] == [] and payload["completedTurns"] == 0
    assert payload["alias"] == "会话1"
    assert not old_records.exists()


# TC-045 / TP-025 / REQ-004（删非当前：其他会话与记录不受影响）
def test_tc045_delete_non_current_keeps_other_session_and_records(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["/new 工作", "你好", "/exit"], clock=clock))
    work_id = pointer(tmp_path)
    clock.advance(10)
    accepted(run_harness(tmp_path, ["你好", "/exit"], clock=clock, argv=("--new-session",)))
    current_id = pointer(tmp_path)
    current_records = records_root(tmp_path) / f"{current_id}.jsonl"
    before = current_records.read_bytes()
    clock.advance(10)

    run = accepted(run_harness(tmp_path, ["/delete 工作", "y", "/exit"], clock=clock))
    assert f"已删除会话：工作（{work_id}）" in run.stdout
    assert pointer(tmp_path) == current_id
    assert (sessions_root(tmp_path) / f"{current_id}.json").exists()
    assert current_records.read_bytes() == before  # 当前会话记录未被牵连
    assert not (records_root(tmp_path) / f"{work_id}.jsonl").exists()


# TC-046 / TP-024 / REQ-004（records 删除失败 → 部分成功、退出码不变）
def test_tc046_partial_delete_when_records_cannot_be_removed(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["/new 工作", "你好", "/exit"], clock=clock))
    target = pointer(tmp_path)
    records = records_root(tmp_path) / f"{target}.jsonl"
    records.unlink()
    records.mkdir()  # 同名目录占用 → unlink 失败
    (records / "child.txt").write_text("x", encoding="utf-8")
    clock.advance(10)

    run = run_harness(tmp_path, ["/delete 工作", "y", "/exit"], clock=clock)
    assert run.code == 0
    assert f"已删除会话：工作（{target}）" in run.stdout
    assert "会话已删除，但记录文件删除失败：" in run.stdout
    assert "可稍后手工删除" in run.stdout
    assert not (sessions_root(tmp_path) / f"{target}.json").exists()


# TC-047 / TP-032 / REQ-004（无参 /delete → 序号）
def test_tc047_delete_without_argument_by_ordinal(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["/exit"], clock=clock))
    first_id = pointer(tmp_path)
    clock.advance(10)
    accepted(run_harness(tmp_path, ["/exit"], clock=clock, argv=("--new-session",)))
    current_id = pointer(tmp_path)
    clock.advance(10)

    run = accepted(run_harness(tmp_path, ["/delete", "2", "y", "/exit"], clock=clock))
    assert "请输入要删除的序号或会话 ID（回车取消）：" in run.stdout
    assert f"将删除会话：会话1（{first_id}，0 轮）及其记录文件 {first_id}.jsonl" in run.stdout
    assert f"已删除会话：会话1（{first_id}）" in run.stdout
    assert pointer(tmp_path) == current_id
    assert not (sessions_root(tmp_path) / f"{first_id}.json").exists()


# TC-048 / TP-032 / REQ-004（无参 /delete → 会话 ID）
def test_tc048_delete_without_argument_by_session_id(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["/new 工作", "你好", "/exit"], clock=clock))
    work_id = pointer(tmp_path)
    clock.advance(10)
    accepted(run_harness(tmp_path, ["/exit"], clock=clock, argv=("--new-session",)))
    current_id = pointer(tmp_path)
    clock.advance(10)

    run = accepted(run_harness(tmp_path, ["/delete", work_id, "y", "/exit"], clock=clock))
    assert f"将删除会话：工作（{work_id}，1 轮）" in run.stdout
    assert f"已删除会话：工作（{work_id}）" in run.stdout
    assert not (sessions_root(tmp_path) / f"{work_id}.json").exists()
    assert pointer(tmp_path) == current_id


# TC-049 / TP-032 / REQ-004
def test_tc049_delete_selection_cancel_and_invalid_input(tmp_path: Path) -> None:
    accepted(run_harness(tmp_path, ["/exit"]))
    original = pointer(tmp_path)
    run = accepted(run_harness(tmp_path, ["/delete", "", "/delete 9", "/delete abc", "/exit"]))
    assert "已取消删除" in run.stdout
    assert "序号无效：9（共 1 个）；可用 /list 查看" in run.stdout
    assert "会话不存在：abc" in run.stdout
    assert len(snapshot_ids(tmp_path)) == 1
    assert pointer(tmp_path) == original  # 三次操作都没有删除/切换


# TC-050 / TP-032 / REQ-004（确认前被并发删除）
def test_tc050_delete_vanished_before_confirm_aborts(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["/new 工作", "/exit"], clock=clock))
    target = pointer(tmp_path)
    other_id = alias_id(tmp_path, "会话1")

    def probe(consumed: int) -> None:
        if consumed == 2:  # 已读到确认行 y、尚未执行删除
            (sessions_root(tmp_path) / f"{target}.json").unlink()

    stdin = ProbeInput(["/delete 工作", "y", "/exit"], probe)
    run = accepted(run_harness(tmp_path, [], clock=clock, stdin=stdin))
    assert "会话不存在：工作（" in run.stdout
    assert "（可能已被其它实例删除）；未执行删除" in run.stdout
    assert "会话列表（共 1 个" in run.stdout  # 刷新列表
    assert (sessions_root(tmp_path) / f"{other_id}.json").exists()  # 不误删其它会话


# TC-051 / TP-030、TP-032 / REQ-004
def test_tc051_delete_unknown_target_does_nothing(tmp_path: Path) -> None:
    accepted(run_harness(tmp_path, ["/exit"]))
    original = pointer(tmp_path)
    run = accepted(run_harness(tmp_path, ["/delete 没有这个会话", "/exit"]))
    assert "会话不存在：没有这个会话" in run.stdout
    assert pointer(tmp_path) == original
    assert len(snapshot_ids(tmp_path)) == 1


# TC-052 / §4.4 / REQ-004（删除目标为损坏快照：不删文件）
def test_tc052_delete_corrupt_target_does_not_unlink(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    store = SessionStore(sessions_root(tmp_path), records_root(tmp_path), clock)
    valid = store.new("工作").snapshot
    clock.advance(1)
    broken = store.new("坏").snapshot
    assert valid is not None and broken is not None
    store.set_current(valid.session_id)
    broken_path = sessions_root(tmp_path) / f"{broken.session_id}.json"
    broken_path.write_text("{坏", encoding="utf-8")

    run = accepted(run_harness(tmp_path, [f"/delete {broken.session_id}", "/exit"], clock=clock))
    assert "会话快照不可读" in run.stdout
    assert broken_path.exists()
    assert pointer(tmp_path) == valid.session_id


# =========================================================================
# E. 切换语义（REQ-004：TP-019、TP-020）
# =========================================================================
# TC-055 / TP-019 / REQ-004（切换前先把当前会话落盘）
def test_tc055_switch_persists_current_session_before_switching(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_save = store_module.SessionStore.save
    skipped = {"done": False}

    def sneaky_save(self, snapshot):  # noqa: ANN001 - 测试替身
        if snapshot.messages and not skipped["done"]:
            # 制造"内存已有轮次、磁盘尚未落盘"的窗口（返回 ok 但不写）
            skipped["done"] = True
            return store_module.StoreOutcome(store_module.OutcomeKind.OK, snapshot)
        return real_save(self, snapshot)

    monkeypatch.setattr(store_module.SessionStore, "save", sneaky_save)
    try:
        run = accepted(
            run_harness(tmp_path, ["/new 工作", "第一问", "/switch 会话1", "/exit"])
        )
    finally:
        monkeypatch.undo()

    work_id = alias_id(tmp_path, "工作")
    first_id = alias_id(tmp_path, "会话1")
    assert skipped["done"] is True
    assert "已切换到会话：会话1（" in run.stdout
    # 切换的第一步把"工作"的最新轮次写进磁盘，然后才切走
    payload = snapshot_payload(tmp_path, work_id)
    assert [message["content"] for message in payload["messages"]] == ["第一问", "回复"]
    assert payload["completedTurns"] == 1
    assert pointer(tmp_path) == first_id


# TC-056 / TP-019 / REQ-004（落盘失败 → 拒绝切换，内存与指针均不变）
def test_tc056_switch_is_refused_when_current_cannot_be_persisted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_save = store_module.SessionStore.save

    def broken_save(self, snapshot):  # noqa: ANN001 - 测试替身
        if snapshot.messages:
            return store_module.StoreOutcome(store_module.OutcomeKind.WRITE_FAILED, snapshot)
        return real_save(self, snapshot)

    monkeypatch.setattr(store_module.SessionStore, "save", broken_save)
    transport = transport_with()
    try:
        run = accepted(
            run_harness(
                tmp_path,
                ["/new 工作", "第一问", "/switch 会话1", "第二问", "/exit"],
                transport=transport,
            )
        )
    finally:
        monkeypatch.undo()

    work_id = alias_id(tmp_path, "工作")
    assert "当前会话无法持久化，已取消切换" in run.stdout
    assert "已切换到会话" not in run.stdout
    assert pointer(tmp_path) == work_id
    assert run.stdout.count("会话快照写入失败") == 1  # 只提示一次
    # 内存上下文保持不变：第二轮仍带第一轮历史
    assert [m["content"] for m in transport.calls[1]["messages"]] == ["第一问", "回复", "第二问"]
    # 磁盘上仍是旧完整快照（未写入失败轮）
    assert snapshot_payload(tmp_path, work_id)["messages"] == []


# TC-057 / TP-020 / REQ-004（切换清空输入缓冲）
def test_tc057_switch_clears_pending_input_buffer(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["/new 工作", "/exit"], clock=clock))
    clock.advance(10)
    accepted(run_harness(tmp_path, ["/exit"], clock=clock, argv=("--new-session",)))
    clock.advance(10)

    transport = transport_with()
    run = accepted(
        run_harness(
            tmp_path,
            ["/switch 工作", "长" * 4001, "/switch 会话1", "", "/exit"],
            clock=clock,
            transport=transport,
        )
    )
    assert "上限 4000，实际 4001 字符" in run.stdout
    assert "输入为空，未发送。可输入 /help" in run.stdout
    assert "已原样重新提交" not in run.stdout  # 缓冲已被切换清空
    assert transport.calls == []


# TC-058 / §5.2 / REQ-004（切换清空流式降级标记：新会话重新提示降级）
def test_tc058_switch_resets_stream_degrade_flag(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    json_reply = drivers.FakeResponse(
        content_type="application/json; charset=utf-8",
        chunks=[drivers.json_bytes("整段回复", usage=USAGE)],
    )
    transport = drivers.FakeTransport([json_reply, json_reply])
    accepted(run_harness(tmp_path, ["/new 工作", "/exit"], clock=clock))
    clock.advance(10)
    accepted(run_harness(tmp_path, ["/exit"], clock=clock, argv=("--new-session",)))
    clock.advance(10)

    run = accepted(
        run_harness(
            tmp_path,
            ["/switch 工作", "第一问", "/switch 会话1", "第二问", "/exit"],
            clock=clock,
            transport=transport,
        )
    )
    assert run.stdout.count("已降级为整段输出") == 2
    assert run.stdout.count("整段回复") == 2


# =========================================================================
# F. 契约、锁与文档（REQ-005）
# =========================================================================
# TC-060 / TP-029 / REQ-005（第二实例：提示含会话 ID 与 PID、不阻断、不删他人锁）
def test_tc060_second_instance_hint_contains_session_and_pid(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["你好", "/exit"], clock=clock))
    session_id = pointer(tmp_path)
    foreign = lockfile.acquire(records_root(tmp_path), session_id)
    assert foreign.created is True
    try:
        second = accepted(run_harness(tmp_path, ["/exit"], clock=clock))
        assert "另一个会话" in second.stdout
        assert session_id in second.stdout
        assert f"PID {os.getpid()}" in second.stdout
        assert second.stderr == ""
        assert (records_root(tmp_path) / lockfile.LOCK_FILENAME).exists()  # 他人锁不得删除
    finally:
        foreign.release()
    for path in sessions_root(tmp_path).glob("session-*.json"):
        json.loads(path.read_text(encoding="utf-8"))  # 无半文件


# TC-061 / TP-029 / REQ-005（锁内容 = 会话 ID + PID；切换后改写）
def test_tc061_lock_file_tracks_current_session_and_rewrites_on_switch(tmp_path: Path) -> None:
    captured: dict[str, str] = {}

    def probe(consumed: int) -> None:
        lock_path = records_root(tmp_path) / lockfile.LOCK_FILENAME
        if consumed == 2 and lock_path.exists():  # 已执行 /new 工作
            captured["after_new"] = lock_path.read_text(encoding="utf-8")
        elif consumed == 3 and lock_path.exists():  # 已执行 /switch 会话1
            captured["after_switch"] = lock_path.read_text(encoding="utf-8")

    stdin = ProbeInput(["/new 工作", "/switch 会话1", "/exit"], probe)
    accepted(run_harness(tmp_path, [], stdin=stdin))
    work_id = alias_id(tmp_path, "工作")
    first_id = alias_id(tmp_path, "会话1")
    pid_line = str(os.getpid())
    assert captured["after_new"] == f"{work_id}\n{pid_line}\n"
    assert captured["after_switch"] == f"{first_id}\n{pid_line}\n"


# TC-062 / TP-030 / REQ-005（命令错误：单行提示、不退出、不发请求、不新增错误类目）
def test_tc062_command_errors_are_single_line_and_harmless(tmp_path: Path) -> None:
    transport = transport_with()
    run = accepted(
        run_harness(
            tmp_path,
            [
                "/switch 9",
                "/switch abc",
                "/new 有 空格",
                "/delete 9",
                "/help extra",
                "/list extra",
                "/exit",
            ],
            transport=transport,
        )
    )
    assert transport.calls == []
    assert run.stderr == ""
    assert "错误类别" not in run.stdout
    assert "序号无效：9（共 1 个）" in run.stdout
    assert "会话不存在：abc" in run.stdout
    assert "别名不合法" in run.stdout
    assert "命令 /help 不接受参数（用法：/help）" in run.stdout
    assert "命令 /list 不接受参数（用法：/list）" in run.stdout
    assert len(snapshot_ids(tmp_path)) == 1


# TC-063 / TP-031 / REQ-005
def test_tc063_help_lists_all_seven_commands(tmp_path: Path) -> None:
    run = accepted(run_harness(tmp_path, ["/help", "/exit"]))
    for token in ("/help", "/reset", "/exit", "/new", "/list", "/switch", "/delete"):
        assert token in run.stdout
    assert "--new-session" in run.stdout
    assert "不接受参数" in run.stdout
    assert "sessions\\" in run.stdout


# TC-064 / TP-033 / REQ-005（文档契约：README/AGENTS 与命令、目录、删除语义一致）
def test_tc064_docs_match_command_and_delete_contract() -> None:
    root = Path(__file__).resolve().parents[2]
    for name in ("README.md", "AGENTS.md"):
        text = (root / name).read_text(encoding="utf-8")
        for token in ("/new", "/list", "/switch", "/delete", "--new-session"):
            assert token in text, f"{name} 缺少 {token}"
        assert ".last-session" in text
        assert "sessions" in text
        assert "records 一并删除" in text
        assert "不可恢复" in text
    readme = (root / "README.md").read_text(encoding="utf-8")
    for forbidden in ("/rename", "/session ", "/clear"):
        assert forbidden not in readme


# TC-065 / REQ-004（命令集固定为七个：未定义命令不产生副作用）
def test_tc065_undefined_commands_have_no_side_effects(tmp_path: Path) -> None:
    accepted(run_harness(tmp_path, ["/exit"]))
    original = pointer(tmp_path)
    run = accepted(run_harness(tmp_path, ["/rename 工作", "/session", "/close", "/exit"]))
    assert run.stdout.count("不支持的命令") == 3
    assert pointer(tmp_path) == original
    assert len(snapshot_ids(tmp_path)) == 1


# =========================================================================
# G. 边界与回归
# =========================================================================
# TC-070 / REQ-005（输入长度边界：4000 接受、4001 拒绝并暂存；超长优先于命令判定）
def test_tc070_input_length_boundary(tmp_path: Path) -> None:
    transport = transport_with()
    long_message = "a" * 4000
    overlong_command = "/" + "x" * 4000
    run = accepted(
        run_harness(tmp_path, [long_message, overlong_command, "", "/exit"], transport=transport)
    )
    assert len(transport.calls) == 1
    assert len(transport.calls[0]["messages"][-1]["content"]) == 4000
    assert "上限 4000，实际 4001 字符" in run.stdout
    assert "已原样重新提交保留内容（4001 字符）" in run.stdout
    assert "不支持的命令" not in run.stdout  # 超长判定优先于命令判定


# TC-071 / REQ-002（上下文边界：恰好 32000 可发送，32001 拒绝且不截断）
def test_tc071_context_boundary(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    seed_history_session(tmp_path, clock, 31999, alias="边界")
    transport = transport_with()
    ok_run = accepted(run_harness(tmp_path, ["!", "/exit"], clock=clock, transport=transport))
    assert "上下文超出上限" not in ok_run.stdout
    assert len(transport.calls) == 1

    over_root = tmp_path / "over"
    over_root.mkdir()
    seed_history_session(over_root, FakeClock(wall=WALL), 32000, alias="边界")
    over_transport = transport_with()
    over_run = accepted(
        run_harness(over_root, ["!", "/exit"], clock=FakeClock(wall=WALL), transport=over_transport)
    )
    assert "上下文超出上限（32001/32000 字符）：建议 /reset 清空上下文后重新提问" in over_run.stdout
    assert over_transport.calls == []  # 不静默截断，也不发请求


# TC-072 / §4.4 / REQ-003（恢复历史超长 → 启动提示建议 /reset）
def test_tc072_restored_long_history_notice(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    seed_history_session(tmp_path, clock, 32001, alias="历史")
    run = accepted(run_harness(tmp_path, ["/exit"], clock=clock))
    assert "已恢复的历史较长（32001/32000 字符）" in run.stdout
    assert "建议 /reset" in run.stdout


# TC-075 / REQ-002（已知限制回归：同会话重启续聊时 records 按本次运行重写）
def test_tc075_records_are_rewritten_per_run_not_appended(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    accepted(run_harness(tmp_path, ["第一问", "第二问", "/exit"], clock=clock))
    session_id = pointer(tmp_path)
    record_path = records_root(tmp_path) / f"{session_id}.jsonl"
    assert len(record_rows(record_path)) == 4

    clock.advance(10)
    accepted(run_harness(tmp_path, ["第三问", "/exit"], clock=clock))
    rows = record_rows(record_path)
    assert len(rows) == 2  # 本次运行重写（记录只写不读）
    assert [row["content"] for row in rows if row["role"] == "user"] == ["第三问"]
    # 会话内容本身由快照完整保留
    payload = snapshot_payload(tmp_path, session_id)
    assert payload["completedTurns"] == 3
    assert [m["content"] for m in payload["messages"] if m["role"] == "user"] == [
        "第一问",
        "第二问",
        "第三问",
    ]


# TC-077 / REQ-005（回归：`/reset` 不清输入缓冲，输入判定优先级不变）
def test_tc077_reset_does_not_clear_input_buffer(tmp_path: Path) -> None:
    transport = transport_with()
    run = accepted(
        run_harness(tmp_path, ["长" * 4001, "/reset", "", "/exit"], transport=transport)
    )
    assert "上下文已清空（会话记录保留）" in run.stdout
    assert "已原样重新提交保留内容（4001 字符）" in run.stdout
    assert "输入为空，未发送" not in run.stdout
    assert transport.calls == []


# TC-078 / TP-013 / REQ-004（退出摘要含会话别名/ID 与记录文件路径）
def test_tc078_exit_summary_contains_session_and_record_path(tmp_path: Path) -> None:
    run = accepted(run_harness(tmp_path, ["/new 工作", "你好", "/exit"]))
    work_id = alias_id(tmp_path, "工作")
    assert f"会话结束：1 轮，累计 7 tokens　会话：工作（{work_id}）" in run.stdout
    assert "记录文件：" in run.stdout
    assert f"{work_id}.jsonl" in run.stdout

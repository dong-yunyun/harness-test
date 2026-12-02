"""功能测试：会话记录落盘、降级、崩溃一致性与退出摘要（DTC-015、DTC-018、DTC-031～DTC-034、DTC-041、DTC-042）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from chat_harness import lockfile
from chat_harness import transport as transport_module
from support import drivers, stub_server

FAKE_KEY = "sk-fake-key"


class _Killed(BaseException):
    """模拟"进程在替换瞬间被强杀"（BaseException 不触发降级清理）。"""


def fast_transport() -> transport_module.Transport:
    return transport_module.Transport(
        transport_module.Timeouts(connect=2.0, attempt=5.0, idle=2.0)
    )


def env_for(stub: stub_server.StubHandle) -> dict[str, str]:
    return {
        "DEEPSEEK_API_KEY": FAKE_KEY,
        "DEEPSEEK_MODEL": "deepseek-flash",
        "DEEPSEEK_BASE_URL": stub.base_url,
    }


@pytest.fixture()
def stub(make_stub) -> stub_server.StubHandle:
    return make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.sse_turn(["回复内容"], usage={"prompt_tokens": 11, "completion_tokens": 7})
            ],
            repeat_last=True,
        )
    )


def run_session(stub, tmp_path: Path, lines: list, **kwargs):
    return drivers.run_cli(
        lines,
        transport=fast_transport(),
        record_dir=tmp_path / "records",
        env=env_for(stub),
        config_path=tmp_path / "absent.json",
        **kwargs,
    )


# --- DTC-018（TP-018）：/exit 摘要与真实路径 ---
def test_dtc018_exit_summary_and_path(stub, tmp_path: Path) -> None:
    run = run_session(stub, tmp_path, ["第一问", "第二问", "/exit"])
    assert run.code == 0
    assert "会话结束：2 轮，累计 36 tokens" in run.stdout
    files = list((tmp_path / "records").glob("session-*.jsonl"))
    assert len(files) == 1
    assert str(files[0]) in run.stdout
    assert files[0].read_text(encoding="utf-8")  # 可读


# --- DTC-031（TP-031）：记录字段、成对、无 .tmp、无密钥 ---
def test_dtc031_record_content(stub, tmp_path: Path) -> None:
    run = run_session(stub, tmp_path, ["第一问", "第二问", "/exit"])
    assert run.code == 0
    files = list((tmp_path / "records").glob("session-*.jsonl"))
    records = drivers.read_record(files[0])
    assert len(records) == 4
    assert [r["role"] for r in records] == ["user", "assistant", "user", "assistant"]
    for record in records:
        assert {"ts", "session", "role", "content", "model"} <= set(record)
    assistant = [r for r in records if r["role"] == "assistant"]
    assert all("tokens" in r for r in assistant)
    text = files[0].read_text(encoding="utf-8")
    assert FAKE_KEY not in text
    assert not list((tmp_path / "records").glob("*.tmp"))
    assert json.loads(files[0].read_text(encoding="utf-8").splitlines()[0])["role"] == "user"


# --- DTC-015（TP-015）：重启由快照恢复会话；记录文件不被当作上下文读取 ---
def test_dtc015_restart_restores_from_snapshot_not_record(stub, tmp_path: Path) -> None:
    first = run_session(stub, tmp_path, ["我的名字是 A", "/exit"])
    assert first.code == 0
    record_files = list((tmp_path / "records").glob("session-*.jsonl"))
    assert len(record_files) == 1
    record_files[0].unlink()  # 删掉记录文件：若能恢复，说明来源是快照而不是记录

    second = run_session(stub, tmp_path, ["我叫什么", "/exit"])
    assert second.code == 0
    assert "已恢复上次会话" in second.stdout
    body = stub.last_body()
    assert [message["content"] for message in body["messages"]] == [
        "我的名字是 A",
        "回复内容",
        "我叫什么",
    ]
    # 记录只写不读：重启后该会话记录文件由本次运行的轮次重新生成
    files = list((tmp_path / "records").glob("session-*.jsonl"))
    assert len(files) == 1
    assert len(drivers.read_record(files[0])) == 2


# --- DTC-032（TP-032）：记录目录不可写 → 只读降级、退出码 0 ---
def test_dtc032_readonly_record_dir(stub, tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    run = drivers.run_cli(
        ["第一问", "第二问", "/exit"],
        transport=fast_transport(),
        record_dir=blocker / "records",
        env=env_for(stub),
        config_path=tmp_path / "absent.json",
    )
    assert run.code == 0
    assert "记录不可写：已降级为只读记录模式，本次会话不会留存" in run.stdout
    assert run.stdout.count("记录不可写：已降级为只读记录模式") == 1  # 不重复提示
    assert "本次会话无记录留存" in run.stdout
    assert "记录文件：" not in run.stdout
    assert "回复内容" in run.stdout  # 会话正常


# --- DTC-033（TP-033）：替换瞬间被强杀 → 目标文件保持旧完整状态 ---
def test_dtc033_kill_during_replace(stub, tmp_path: Path) -> None:
    calls = {"replace": 0}

    def replacement_hook() -> None:
        calls["replace"] += 1
        if calls["replace"] == 2:
            raise _Killed()

    with pytest.raises(_Killed):
        run_session(
            stub, tmp_path, ["第一问", "第二问", "第三问"], replace_hook=replacement_hook
        )
    files = list((tmp_path / "records").glob("session-*.jsonl"))
    assert len(files) == 1
    records = drivers.read_record(files[0])
    assert len(records) == 2  # 只有第一轮的 user+assistant
    assert [r["role"] for r in records] == ["user", "assistant"]
    # .tmp 可残留但不影响解析
    assert records[0]["content"] == "第一问"


# --- DTC-041(a)（TP-041）：替换失败且 N≥1 ---
def test_dtc041a_replace_failure_with_written_turns(stub, tmp_path: Path) -> None:
    state = {"replace": 0}

    def fault(stage: str) -> None:
        if stage == "replace":
            state["replace"] += 1
            if state["replace"] >= 3:
                raise OSError("注入替换失败")

    run = run_session(stub, tmp_path, ["第一问", "第二问", "第三问", "第四问", "/exit"], fault=fault)
    assert run.code == 0
    files = list((tmp_path / "records").glob("session-*.jsonl"))
    records = drivers.read_record(files[0])
    assert len(records) == 4  # 仅前两轮写入
    assert "记录写入失败：后续轮次不再记录；此前 2 轮已写入" in run.stdout
    assert str(files[0]) in run.stdout
    assert "第 2 轮后未再记录" in run.stdout
    assert "回复内容" in run.stdout  # 会话继续


# --- DTC-041(b)（TP-041）：替换失败且 N=0 ---
def test_dtc041b_replace_failure_at_zero_turns(stub, tmp_path: Path) -> None:
    def fault(stage: str) -> None:
        if stage == "replace":
            raise OSError("注入替换失败")

    run = run_session(stub, tmp_path, ["第一问", "/exit"], fault=fault)
    assert run.code == 0
    assert "记录不可写：已降级为只读记录模式，本次会话不会留存" in run.stdout
    assert "本次会话无记录留存" in run.stdout
    assert not list((tmp_path / "records").glob("session-*.jsonl"))
    assert not list((tmp_path / "records").glob("*.tmp"))
    assert "记录文件：" not in run.stdout


# --- DTC-042（TP-042）：就绪态退出后文件完整、新会话不补写旧文件 ---
def test_dtc042_complete_record_after_exit(stub, tmp_path: Path) -> None:
    run = run_session(stub, tmp_path, ["第一问", "第二问", "/exit"])
    assert run.code == 0
    files = list((tmp_path / "records").glob("session-*.jsonl"))
    assert len(files) == 1
    records = drivers.read_record(files[0])
    assert len(records) == 4
    assert [r["role"] for r in records] == ["user", "assistant", "user", "assistant"]

    # 新会话写新文件，旧文件不被补写（默认恢复上次会话，这里用 --new-session 显式新建）
    run2 = run_session(stub, tmp_path, ["第三问", "/exit"], argv=["--new-session"])
    assert run2.code == 0
    assert len(drivers.read_record(files[0])) == 4
    files2 = [p for p in (tmp_path / "records").glob("session-*.jsonl") if p != files[0]]
    assert len(files2) == 1
    assert len(drivers.read_record(files2[0])) == 2


# --- DTC-034（TP-034）：第二实例提示（含会话 ID）、两会话各自独立文件 ---
def test_dtc034_second_instance_hint(stub, tmp_path: Path) -> None:
    records = tmp_path / "records"
    records.mkdir(parents=True)
    other = lockfile.acquire(records, "session-20261130-140000-aaaa")
    try:
        run = drivers.run_cli(
            ["第一问", "/exit"],
            transport=fast_transport(),
            record_dir=records,
            env=env_for(stub),
            config_path=tmp_path / "absent.json",
        )
        assert run.code == 0
        assert "另一个会话" in run.stdout
        assert "session-20261130-140000-aaaa" in run.stdout  # 提示含占用者会话 ID
        assert "回复内容" in run.stdout
    finally:
        other.release()

    # 第二个会话显式新建（--new-session）：两个会话的文件互不交错
    second = drivers.run_cli(
        ["第二问", "/exit"],
        transport=fast_transport(),
        record_dir=records,
        env=env_for(stub),
        config_path=tmp_path / "absent.json",
        argv=["--new-session"],
    )
    assert second.code == 0
    files = sorted(records.glob("session-*.jsonl"))
    assert len(files) == 2
    sessions = {drivers.read_record(path)[0]["session"] for path in files}
    assert len(sessions) == 2
    assert not (records / lockfile.LOCK_FILENAME).exists()  # 自建锁已释放

"""验收测试 C：控制命令与会话记录（含原子性/降级三态）。

覆盖：TC-025～TC-039（TP-007/TP-008/TP-010/TP-017～TP-019/TP-031～TP-034/TP-041/TP-042；
REQ-004/REQ-009）。判定依据：澄清件 §6.4 边界表、REQ-009 验收标准、design-p2 §7.3 记录
状态机（N=0 / N≥1 / 可写）与 WB-046「路径仅在文件存在时给出」。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from chat_harness import lockfile
from support import acceptance as acc, drivers, stub_server

FAKE_KEY = acc.FAKE_KEY
FILENAME_RE = re.compile(r"^session-(\d{8}-\d{6}-[0-9a-f]{4})\.jsonl$")
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _record_path_from_stdout(stdout: str) -> Path:
    for line in stdout.splitlines():
        if line.startswith("记录文件："):
            raw = line.split("记录文件：", 1)[1]
            return Path(raw.split("（", 1)[0].strip())
    raise AssertionError(f"未打印记录文件路径；stdout=\n{stdout}")


# --- TC-025 / TP-007 / REQ-004：空输入不发送、会话继续 ---
def test_tc025_empty_input_not_sent(run_harness, ok_stub) -> None:
    run = run_harness(["", "你好", "/exit"], base_url=ok_stub.base_url)

    assert run.code == 0
    assert "输入为空，未发送。可输入 /help" in run.stdout
    assert ok_stub.request_count == 1  # 只有"你好"被发送
    assert ok_stub.last_body()["messages"][-1]["content"] == "你好"


# --- TC-026 / TP-008 / REQ-004：超长拒绝 + 原文回显 + 缓冲原样重提 + 发送后清缓冲 ---
def test_tc026_too_long_input_is_rejected_and_retained(run_harness, ok_stub) -> None:
    long_text = "首" + "中" * 3999 + "尾"  # 4001 字符
    assert len(long_text) == 4001

    run = run_harness([long_text, "", "短消息", "", "/exit"], base_url=ok_stub.base_url)

    assert run.code == 0
    # ① 首次拒绝：给出上限与实际字数，并回显原文全文（首尾标记可见）
    assert run.stdout.count("上限 4000，实际 4001 字符") == 2  # 首次拒绝 + 回车重提再拒
    assert long_text in run.stdout
    assert "首" in run.stdout and "尾" in run.stdout
    # ② 未截断发送、0 请求
    assert ok_stub.request_count == 1
    # ③ 短消息发送成功后缓冲被清空：再回车是"空输入"而不是重提
    assert "输入为空，未发送" in run.stdout
    assert ok_stub.last_body()["messages"][-1]["content"] == "短消息"


# --- TC-027 / TP-010 / REQ-009：未定义命令不发送、记录不变（/delete 已是合法命令） ---
def test_tc027_undefined_commands_keep_record(run_harness, ok_stub, tmp_path: Path) -> None:
    run = run_harness(["第一问", "/rename", "/usage", "/exit"], base_url=ok_stub.base_url)

    assert run.code == 0
    assert run.stdout.count("不支持的命令，可用命令见 /help") == 2
    assert ok_stub.request_count == 1
    files = acc.record_files(acc.records_dir(tmp_path))
    assert len(files) == 1
    assert len(acc.read_jsonl(files[0])) == 2  # 记录仍在且行数不变


# --- TC-028 / TP-017 / REQ-004 / REQ-009：/help 内容与"无记录开关" ---
def test_tc028_help_lists_commands(run_harness, ok_stub) -> None:
    run = run_harness(["/help", "/exit"], base_url=ok_stub.base_url)

    assert run.code == 0
    for token in (
        "/help",
        "/reset",
        "/exit",
        "/new",
        "/list",
        "/switch",
        "/delete",
        "--model",
        "--base-url",
        "--help",
        "--new-session",
    ):
        assert token in run.stdout
    for forbidden in ("/usage", "/clear", "记录开关", "关闭记录"):
        assert forbidden not in run.stdout
    assert ok_stub.request_count == 0


# --- TC-029 / TP-018 / REQ-004 / REQ-009：/exit 摘要与真实记录路径 ---
def test_tc029_exit_summary_and_real_path(run_harness, ok_stub) -> None:
    run = run_harness(["第一问", "第二问", "/exit"], base_url=ok_stub.base_url)

    assert run.code == 0
    assert "会话结束：2 轮，累计 36 tokens" in acc.summary_line(run.stdout)
    path = _record_path_from_stdout(run.stdout)
    assert path.exists() and path.is_file()
    assert path.read_text(encoding="utf-8").strip() != ""


# --- TC-030 / TP-019 / REQ-004：/usage、/clear、/rename、/model 等一律不受支持 ---
def test_tc030_only_seven_commands_exist(run_harness, ok_stub, tmp_path: Path) -> None:
    commands = ["/usage", "/clear", "/model", "/rename", "/HELP", "/delete_all"]
    run = run_harness(["第一问", *commands, "/help extra", "/exit"], base_url=ok_stub.base_url)

    assert run.code == 0
    assert run.stdout.count("不支持的命令，可用命令见 /help") == len(commands)
    assert "命令 /help 不接受参数（用法：/help）" in run.stdout
    assert "上下文已清空" not in run.stdout  # 大小写/带参数不当命令
    assert "可用命令与启动参数" not in run.stdout  # 未输出帮助正文
    assert ok_stub.request_count == 1
    assert len(acc.read_jsonl(acc.record_files(acc.records_dir(tmp_path))[0])) == 2


# --- TC-031 / TP-031 / REQ-009 / REQ-010：记录字段、成对、命名、无密钥、无 .tmp ---
def test_tc031_record_file_contract(run_harness, ok_stub, tmp_path: Path) -> None:
    run = run_harness(["第一问", "第二问", "/exit"], base_url=ok_stub.base_url)

    assert run.code == 0
    directory = acc.records_dir(tmp_path)
    files = acc.record_files(directory)
    assert len(files) == 1
    match = FILENAME_RE.match(files[0].name)
    assert match, f"记录文件名不符合会话可区分命名：{files[0].name}"
    session_id = match.group(1)

    records = acc.read_jsonl(files[0])
    assert len(records) == 4
    assert [record["role"] for record in records] == ["user", "assistant", "user", "assistant"]
    for record in records:
        assert {"ts", "session", "role", "content", "model"} <= set(record)
        assert TS_RE.match(record["ts"]), record["ts"]
        assert record["session"] == session_id
        assert record["model"] == "deepseek-flash"
    for assistant in (record for record in records if record["role"] == "assistant"):
        assert assistant["tokens"] == {"in": 11, "out": 7}
        assert assistant["usageStatus"] == "ok"

    text = files[0].read_text(encoding="utf-8")
    assert "第一问" in text and "第二问" in text  # ensure_ascii=False，中文不转义
    acc.assert_no_complete_key(text, "记录文件")
    assert FAKE_KEY not in text
    assert not list(directory.glob("*.tmp"))  # 正常路径无 .tmp 残留


# --- TC-032 / TP-032 / REQ-009：记录目录不可写 → 只读降级、会话继续、退出码 0 ---
def test_tc032_readonly_record_dir_degrades(run_harness, ok_stub, tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")

    run = run_harness(
        ["第一问", "第二问", "/exit"],
        base_url=ok_stub.base_url,
        record_dir=blocker / "records",
    )

    assert run.code == 0
    assert run.stdout.count("记录不可写：已降级为只读记录模式，本次会话不会留存") == 1
    assert "本次会话无记录留存" in run.stdout
    assert "记录文件：" not in run.stdout
    assert "你好，这是验收桩回复。" in run.stdout  # 会话正常
    assert not (blocker / "records").exists()


# --- TC-033 / TP-033 / REQ-009 / NFR4：替换瞬间被强杀 → 目标文件保持旧完整状态 ---
def test_tc033_kill_during_atomic_replace(run_harness, ok_stub, tmp_path: Path) -> None:
    calls = {"replace": 0}

    def replace_hook() -> None:
        calls["replace"] += 1
        if calls["replace"] == 2:
            raise acc.Killed()

    with pytest.raises(acc.Killed):
        run_harness(["第一问", "第二问", "第三问"], base_url=ok_stub.base_url, replace_hook=replace_hook)

    files = acc.record_files(acc.records_dir(tmp_path))
    assert len(files) == 1
    records = acc.read_jsonl(files[0])
    assert len(records) == 2  # 只有第 1 轮 user+assistant，成对、无半行
    assert [record["role"] for record in records] == ["user", "assistant"]
    assert records[0]["content"] == "第一问"


# --- TC-034 / TP-034 / REQ-009：第二实例仅提示；两会话各自独立文件；只删自建锁 ---
def test_tc034_second_instance_hint_and_isolation(run_harness, ok_stub, tmp_path: Path) -> None:
    directory = tmp_path / "records"
    directory.mkdir()

    first = run_harness(["第一问", "/exit"], base_url=ok_stub.base_url, record_dir=directory)
    assert first.code == 0
    assert not (directory / lockfile.LOCK_FILENAME).exists()  # 自建锁已释放

    foreign = lockfile.acquire(directory, "session-20260101-000000-abcd")
    try:
        second = run_harness(
            ["第二问", "/exit"],
            base_url=ok_stub.base_url,
            record_dir=directory,
            argv=["--new-session"],
        )
        assert second.code == 0
        assert second.stdout.count("另一个会话") == 1  # 明确提示、不阻断
        assert "session-20260101-000000-abcd" in second.stdout  # 提示含占用者会话 ID
        assert (directory / lockfile.LOCK_FILENAME).exists()  # 他人锁不得删除
    finally:
        foreign.release()

    files = acc.record_files(directory)
    assert len(files) == 2
    sessions = set()
    for path in files:
        records = acc.read_jsonl(path)
        assert [record["role"] for record in records] == ["user", "assistant"]
        sessions.add(records[0]["session"])
    assert len(sessions) == 2  # 两会话互不交错


# --- TC-035 / TP-041(a) / REQ-009：中途失败 N≥1 → 保留旧文件 + 一次性提示 ---
def test_tc035_record_mid_failure_keeps_previous(run_harness, ok_stub, tmp_path: Path) -> None:
    state = {"replace": 0}

    def fault(stage: str) -> None:
        if stage != "replace":
            return
        state["replace"] += 1
        if state["replace"] >= 3:
            raise OSError("注入替换失败")

    run = run_harness(
        ["第一问", "第二问", "第三问", "第四问", "/exit"],
        base_url=ok_stub.base_url,
        fault=fault,
    )

    assert run.code == 0
    assert run.stdout.count("记录写入失败：后续轮次不再记录；此前 2 轮已写入") == 1
    files = acc.record_files(acc.records_dir(tmp_path))
    assert len(files) == 1
    assert len(acc.read_jsonl(files[0])) == 4  # 仅前两轮
    assert str(files[0]) in run.stdout
    assert "第 2 轮后未再记录" in run.stdout
    assert run.stdout.count("你好，这是验收桩回复。") == 4  # 第 3、4 轮对话仍正常


# --- TC-036 / TP-041(b) / REQ-009：中途失败 N=0 → 启动期口径，不生成文件、不给路径 ---
def test_tc036_record_failure_at_zero_turns(run_harness, ok_stub, tmp_path: Path) -> None:
    def fault(stage: str) -> None:
        if stage == "replace":
            raise OSError("注入替换失败")

    run = run_harness(["第一问", "/exit"], base_url=ok_stub.base_url, fault=fault)

    assert run.code == 0
    assert run.stdout.count("记录不可写：已降级为只读记录模式，本次会话不会留存") == 1
    assert "本次会话无记录留存" in run.stdout
    assert "记录文件：" not in run.stdout
    assert acc.record_files(acc.records_dir(tmp_path)) == []


# --- TC-037 / TP-042 / REQ-009：正常退出后文件完整；新会话不补写、不重复 ---
def test_tc037_record_complete_and_not_rewritten(run_harness, ok_stub, tmp_path: Path) -> None:
    first = run_harness(["第一问", "第二问", "/exit"], base_url=ok_stub.base_url)
    assert first.code == 0
    files = acc.record_files(acc.records_dir(tmp_path))
    assert len(files) == 1
    old = files[0]
    assert len(acc.read_jsonl(old)) == 4

    second = run_harness(["第三问", "/exit"], base_url=ok_stub.base_url, argv=["--new-session"])
    assert second.code == 0
    assert len(acc.read_jsonl(old)) == 4  # 旧文件不被补写
    new_files = [path for path in acc.record_files(acc.records_dir(tmp_path)) if path != old]
    assert len(new_files) == 1
    assert len(acc.read_jsonl(new_files[0])) == 2  # 新会话写新文件

    # 就绪态被强杀（非替换瞬间）：文件仍为完整 2:2，重启后不补写
    crash_dir = tmp_path / "crash-records"
    with pytest.raises(acc.Killed):
        run_harness([], base_url=ok_stub.base_url, stdin=acc.CrashInput(["第四问", "第五问"]), record_dir=crash_dir)
    crashed = acc.record_files(crash_dir)
    assert len(crashed) == 1
    records = acc.read_jsonl(crashed[0])
    assert [record["role"] for record in records] == ["user", "assistant", "user", "assistant"]
    assert len(records) == 4

    after = run_harness(
        ["第六问", "/exit"],
        base_url=ok_stub.base_url,
        record_dir=crash_dir,
        argv=["--new-session"],
    )
    assert after.code == 0
    assert len(acc.read_jsonl(crashed[0])) == 4  # 不补写、不重复
    assert len(acc.record_files(crash_dir)) == 2


# --- TC-038（独立边界）/ REQ-004：EOF、提示处 Ctrl+C、重复 /reset 的收尾语义 ---
def test_tc038_eof_interrupt_and_repeated_reset(run_harness, ok_stub) -> None:
    eof_run = run_harness(["第一问", drivers.ScriptedInput.EOF], base_url=ok_stub.base_url, argv=["--new-session"])
    assert eof_run.code == 0
    assert "会话结束：1 轮" in acc.summary_line(eof_run.stdout)

    interrupt_run = run_harness(
        ["第一问", drivers.ScriptedInput.INTERRUPT], base_url=ok_stub.base_url, argv=["--new-session"]
    )
    assert interrupt_run.code == 0
    assert "会话结束：1 轮" in acc.summary_line(interrupt_run.stdout)

    reset_run = run_harness(["/reset", "/reset", "/exit"], base_url=ok_stub.base_url, argv=["--new-session"])
    assert reset_run.code == 0
    assert reset_run.stdout.count("上下文已清空（会话记录保留）") == 2  # 幂等且每次确认
    assert "会话结束：0 轮，累计 0 tokens" in acc.summary_line(reset_run.stdout)
    assert ok_stub.request_count == 2  # 只有前两次运行各 1 次请求


# --- TC-039（独立边界）/ REQ-004：/reset 不清输入缓冲（缓冲与上下文无关） ---
def test_tc039_reset_does_not_clear_input_buffer(run_harness, ok_stub) -> None:
    long_text = "首" + "中" * 3999 + "尾"
    run = run_harness([long_text, "/reset", "", "/exit"], base_url=ok_stub.base_url)

    assert run.code == 0
    assert "上下文已清空（会话记录保留）" in run.stdout
    assert "已原样重新提交保留内容（4001 字符）" in run.stdout  # 缓冲跨越 /reset 仍有效
    assert ok_stub.request_count == 0

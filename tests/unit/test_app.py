"""MOD-001/MOD-013 入口编排与交互循环（WB-050～WB-053、WB-006）。

说明（与 design-p2 §2.3 的差异，已记入 dev-report）：设计 §2.3 的 12 个 unit 文件清单
未给 MOD-001/MOD-013 安排文件，但其白盒用例（WB-006/050/051/052/053）是可注入驱动的
单元级验证，且 `unit` 命令带 `--cov-fail-under=70`，故单独成文以保证覆盖与可追溯。
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from chat_harness import app as app_module
from chat_harness import cli
from chat_harness import session_store as store_module
from chat_harness.clock import FakeClock
from chat_harness.record import RecordWriter
from chat_harness.session import Session, UsageLedger
from chat_harness.transport import TransportError
from support import drivers

SESSION_ID = "20261130-140000-ab12"


def _deps(
    tmp_path: Path,
    transport: object,
    clock: FakeClock | None = None,
    *,
    record_dir: Path | None = None,
    replace_hook: object = None,
) -> app_module.Deps:
    clock = clock or FakeClock()
    target = record_dir if record_dir is not None else tmp_path / "records"
    writer = RecordWriter.open(target, SESSION_ID, clock, replace_hook=replace_hook)  # type: ignore[arg-type]
    store = store_module.SessionStore(tmp_path / "sessions", target, clock)
    outcome = store.new()
    return app_module.Deps(
        config=drivers.make_config(),
        session=Session(),
        ledger=UsageLedger(),
        record=writer,
        clock=clock,
        transport=transport,
        store=store,
        snapshot=outcome.snapshot,
    )


def _ok_turn() -> drivers.FakeResponse:
    return drivers.FakeResponse(
        chunks=[drivers.sse_bytes("回复", usage={"prompt_tokens": 3, "completion_tokens": 4})]
    )


def _status(code: int, body: bytes = b"") -> drivers.FakeResponse:
    return drivers.FakeResponse(status=code, body=body, chunks=[])


# --- WB-050：主流程端到端（启动 → 2 轮 → /exit） ---
def test_wb050_main_flow(tmp_path: Path) -> None:
    transport = drivers.FakeTransport([_ok_turn(), _ok_turn()])
    deps = _deps(tmp_path, transport)
    run = drivers.run_app(["第一问", "第二问", "/exit"], deps=deps)

    assert run.code == 0
    assert "模型：deepseek-flash（来源：默认配置）" in run.stdout
    assert "记录：默认开启（无开关" in run.stdout
    assert "可输入消息，输入 /help 查看命令。" in run.stdout
    assert len(drivers.event_lines(run.stdout)) == 2
    assert "tokens: 本轮 输入 3 / 输出 4" in run.stdout
    assert "会话结束：2 轮，累计 14 tokens" in run.stdout
    assert "记录文件：" in run.stdout
    assert len(drivers.read_record(deps.record.target)) == 4
    assert deps.session.completed_turns == 2


def test_wb050_event_line_fields_for_success(tmp_path: Path) -> None:
    transport = drivers.FakeTransport([_ok_turn()])
    deps = _deps(tmp_path, transport)
    run = drivers.run_app(["你好", "/exit"], deps=deps)
    fields = drivers.event_fields(drivers.event_lines(run.stdout)[0])
    assert fields["status"] == "ok"
    assert fields["turn"] == "1"
    assert fields["model"] == "deepseek-flash"
    assert fields["base_url_source"] == "默认配置"
    assert fields["tokens_in"] == "3"
    assert "error_category" not in fields
    assert "retries" not in fields


# --- WB-051：致命分支退出码表驱动 ---
@pytest.mark.parametrize(
    "responses, expected_code, category_token",
    [
        ([_status(401, b'{"error":{"message":"bad key"}}')], 3, "鉴权失败"),
        ([_status(500, b"{}") for _ in range(3)], 8, "服务端错误"),
        ([_status(429, b"{}") for _ in range(3)], 6, "触发限流"),
        ([TransportError(TransportError.CONNECT)], 4, "网络错误"),
        ([_status(400, b'{"error":{"message":"Model Not Exist"}}')], 5, "模型错误"),
        ([_status(422, b'{"error":{"message":"bad"}}')], 10, "请求错误"),
        ([TransportError(TransportError.READ_TIMEOUT) for _ in range(3)], 9, "超时"),
        ([drivers.FakeResponse(content_type="application/json", chunks=[b"not json"])], 1, "内部错误"),
    ],
)
def test_wb051_fatal_exit_codes(
    tmp_path: Path,
    responses: list,
    expected_code: int,
    category_token: str,
) -> None:
    deps = _deps(tmp_path, drivers.FakeTransport(responses))
    run = drivers.run_app(["触发错误", "/exit"], deps=deps)
    assert run.code == expected_code
    assert "错误类别：" in run.stderr
    assert category_token in run.stderr
    assert f"退出码：{expected_code}" in run.stderr
    # 失败轮不写记录、不追加上下文、事件行为 error
    assert not deps.record.target.exists()
    assert deps.session.messages == []
    fields = drivers.event_fields(drivers.event_lines(run.stdout)[0])
    assert fields["status"] == "error"
    assert "error_category" in fields and "error_hint" in fields


def test_wb051_error_hint_matches_block(tmp_path: Path) -> None:
    deps = _deps(tmp_path, drivers.FakeTransport([_status(401, b"{}")]))
    run = drivers.run_app(["x", "/exit"], deps=deps)
    fields = drivers.event_fields(drivers.event_lines(run.stdout)[0])
    assert f"下一步：{fields['error_hint']}" in run.stderr


# --- WB-052：未捕获异常兜底 → 退出码 1，已写记录保留 ---
def test_wb052_internal_error_keeps_previous_record(tmp_path: Path) -> None:
    transport = drivers.FakeTransport([_ok_turn(), RuntimeError("boom")])
    deps = _deps(tmp_path, transport)
    run = drivers.run_app(["第一轮", "第二轮", "/exit"], deps=deps)

    assert run.code == 1
    assert "内部错误" in run.stderr
    lines = drivers.read_record(deps.record.target)
    assert len(lines) == 2  # 第一轮 2 行保留
    assert lines[0]["role"] == "user"
    assert lines[1]["role"] == "assistant"
    events = drivers.event_lines(run.stdout)
    assert drivers.event_fields(events[-1])["status"] == "error"


# --- WB-053：EOF 与提示处 Ctrl+C 均正常退出 ---
def test_wb053_eof_exits_zero(tmp_path: Path) -> None:
    deps = _deps(tmp_path, drivers.FakeTransport([]))
    run = drivers.run_app([drivers.ScriptedInput.EOF], deps=deps)
    assert run.code == 0
    assert "会话结束：0 轮，累计 0 tokens" in run.stdout


def test_wb053_ctrl_c_at_prompt_exits_zero(tmp_path: Path) -> None:
    deps = _deps(tmp_path, drivers.FakeTransport([]))
    run = drivers.run_app([drivers.ScriptedInput.INTERRUPT], deps=deps)
    assert run.code == 0
    assert "会话结束：" in run.stdout


def test_ctrl_c_during_turn_keeps_session(tmp_path: Path) -> None:
    transport = drivers.FakeTransport([KeyboardInterrupt(), _ok_turn()])
    deps = _deps(tmp_path, transport)
    run = drivers.run_app(["第一轮", "第二轮", "/exit"], deps=deps)
    assert run.code == 0
    assert "已取消本轮请求" in run.stdout
    assert deps.session.completed_turns == 1
    assert len(drivers.read_record(deps.record.target)) == 2


# --- 交互控制：/help、/reset、空输入、未定义命令、超长、上下文超限 ---
def test_commands_and_guards_do_not_hit_network(tmp_path: Path) -> None:
    transport = drivers.FakeTransport([_ok_turn()])
    deps = _deps(tmp_path, transport)
    long_text = "长" * 4001
    run = drivers.run_app(
        [
            "/help",
            "/reset",
            "",
            "   ",
            "/usage",
            long_text,
            "",
            "正常消息",
            "/exit",
        ],
        deps=deps,
    )
    assert run.code == 0
    assert "/help" in run.stdout and "/reset" in run.stdout
    assert "上下文已清空（会话记录保留）" in run.stdout
    assert "输入为空，未发送。可输入 /help" in run.stdout
    assert "不支持的命令，可用命令见 /help" in run.stdout
    assert "上限 4000，实际 4001 字符，未发送" in run.stdout
    # 只有最后一条"正常消息"发出了请求
    assert len(transport.calls) == 1
    assert transport.calls[0]["messages"][-1]["content"] == "正常消息"


def test_context_limit_rejects_without_request(tmp_path: Path) -> None:
    transport = drivers.FakeTransport([])
    deps = _deps(tmp_path, transport)
    deps.session.append_turn("历" * 16000, "史" * 16000, "deepseek-flash")
    run = drivers.run_app(["追加" * 500, "/exit"], deps=deps)
    assert run.code == 0
    assert "上下文超出上限" in run.stdout
    assert transport.calls == []
    assert len(deps.session.messages) == 2  # 历史未被截断


# --- 记录降级（启动期）经 app 呈现，不影响退出码 ---
def test_record_degraded_startup_notice_and_summary(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    deps = _deps(tmp_path, drivers.FakeTransport([_ok_turn()]), record_dir=blocker / "records")
    run = drivers.run_app(["你好", "/exit"], deps=deps)
    assert run.code == 0
    assert "记录不可写：已降级为只读记录模式" in run.stdout
    assert "本次会话无记录留存" in run.stdout
    assert "记录文件：" not in run.stdout


# --- WB-006 / 启动参数：cli.main 层 ---
def test_wb006_help_skips_config_loading(tmp_path: Path) -> None:
    out = drivers.TTYStringIO()
    err = drivers.TTYStringIO()
    code = cli.main(["--help"], stdin=drivers.ScriptedInput([]), stdout=out, stderr=err, env={})
    assert code == 0
    assert "可用命令与启动参数" in out.getvalue()
    assert "/help" in out.getvalue()
    assert "--base-url" in out.getvalue()
    assert err.getvalue() == ""


def test_cli_unknown_argument_is_config_error(tmp_path: Path) -> None:
    out = drivers.TTYStringIO()
    err = drivers.TTYStringIO()
    code = cli.main(
        ["--record", "off"],
        stdin=drivers.ScriptedInput([]),
        stdout=out,
        stderr=err,
        env={"DEEPSEEK_API_KEY": "sk-x"},
    )
    assert code == 2
    assert "配置错误" in err.getvalue()
    assert "退出码：2" in err.getvalue()
    assert "--help" in err.getvalue()


def test_cli_missing_option_value(tmp_path: Path) -> None:
    out = drivers.TTYStringIO()
    err = drivers.TTYStringIO()
    code = cli.main(["--model"], stdin=drivers.ScriptedInput([]), stdout=out, stderr=err, env={})
    assert code == 2
    assert "缺少取值" in err.getvalue()


def test_cli_missing_api_key(tmp_path: Path) -> None:
    out = drivers.TTYStringIO()
    err = drivers.TTYStringIO()
    code = cli.main(
        [],
        stdin=drivers.ScriptedInput([]),
        stdout=out,
        stderr=err,
        env={},
        config_path=tmp_path / "absent.json",
        record_dir=tmp_path / "records",
    )
    assert code == 2
    assert "缺少 DEEPSEEK_API_KEY" in err.getvalue()
    assert "下一步：设置该环境变量后重试" in err.getvalue()
    assert out.getvalue() == ""


def test_cli_non_interactive_stdin(tmp_path: Path) -> None:
    import io

    out = drivers.TTYStringIO()
    err = drivers.TTYStringIO()
    pipe = io.StringIO("hi\n")
    code = cli.main(
        [],
        stdin=pipe,
        stdout=out,
        stderr=err,
        env={"DEEPSEEK_API_KEY": "sk-x"},
        config_path=tmp_path / "absent.json",
        record_dir=tmp_path / "records",
    )
    assert code == 7
    assert "仅支持交互模式" in err.getvalue() or "非交互" in err.getvalue()


def test_cli_runs_full_session_and_writes_record(tmp_path: Path) -> None:
    transport = drivers.FakeTransport([_ok_turn()])
    run = drivers.run_cli(
        ["你好", "/exit"],
        transport=transport,
        record_dir=tmp_path / "records",
        config_path=tmp_path / "absent.json",
    )
    assert run.code == 0
    files = list((tmp_path / "records").glob("session-*.jsonl"))
    assert len(files) == 1
    assert len(drivers.read_record(files[0])) == 2


# --- REQ-20261202-001：会话命令分发（/new、/list、/switch、/delete） ---
def test_app_new_list_switch_delete(tmp_path: Path) -> None:
    deps = _deps(tmp_path, drivers.FakeTransport([]))
    run = drivers.run_app(
        ["/new 工作", "/list", "/switch 工作", "/delete 工作", "n", "/exit"], deps=deps
    )
    assert run.code == 0
    assert "已新建会话：工作（" in run.stdout
    assert "会话列表（共 2 个，* 为当前）：" in run.stdout
    assert "已切换到会话：工作（" in run.stdout
    assert "将删除会话：工作（" in run.stdout
    assert "已取消删除：工作（" in run.stdout


def test_app_new_invalid_alias_and_missing_target(tmp_path: Path) -> None:
    deps = _deps(tmp_path, drivers.FakeTransport([]))
    run = drivers.run_app(
        ["/new 有 空格", "/new " + "x" * 21, "/switch 不存在", "/delete 不存在", "/exit"],
        deps=deps,
    )
    assert run.code == 0
    assert run.stdout.count("别名不合法") == 2
    assert run.stdout.count("会话不存在：不存在") == 2


def test_app_new_invalid_alias_skips_persist_and_timestamps(tmp_path: Path) -> None:
    """F-013：非法别名在落盘之前被拦截——磁盘无新文件，当前快照 lastUsedAt 不变。"""
    deps = _deps(tmp_path, drivers.FakeTransport([]))
    assert deps.store is not None and deps.snapshot is not None
    sessions = tmp_path / "sessions"
    before_files = sorted(path.name for path in sessions.iterdir())
    assert isinstance(deps.clock, FakeClock)
    deps.clock.advance(60)  # 若发生落盘，lastUsedAt 会变成新时间
    before_last_used = deps.snapshot.last_used_at

    out = drivers.TTYStringIO()
    err = io.StringIO()
    io_bundle = app_module.AppIO(stdin=drivers.ScriptedInput([]), stdout=out, stderr=err)
    app_module._handle_new("有 空格", io_bundle, deps)

    assert "别名不合法" in out.getvalue()
    assert "未创建会话" in out.getvalue()
    assert err.getvalue() == ""
    # 未产生任何文件写入（既没有新快照，也没有重写当前快照或指针）
    assert sorted(path.name for path in sessions.iterdir()) == before_files
    assert deps.snapshot.last_used_at == before_last_used
    assert deps.store.degraded is False
    stored = json.loads(
        (sessions / f"{deps.snapshot.session_id}.json").read_text(encoding="utf-8")
    )
    assert stored["lastUsedAt"] == before_last_used


def test_app_help_with_extra_argument_is_rejected(tmp_path: Path) -> None:
    deps = _deps(tmp_path, drivers.FakeTransport([]))
    run = drivers.run_app(["/help extra", "/reset now", "/exit now", "/exit"], deps=deps)
    assert run.code == 0
    assert "命令 /help 不接受参数（用法：/help）" in run.stdout
    assert "命令 /reset 不接受参数（用法：/reset）" in run.stdout
    assert "命令 /exit 不接受参数（用法：/exit）" in run.stdout
    assert "可用命令与启动参数" not in run.stdout  # /help 未被执行
    assert "上下文已清空" not in run.stdout


def test_app_switch_corrupt_target(tmp_path: Path) -> None:
    deps = _deps(tmp_path, drivers.FakeTransport([]))
    assert deps.store is not None
    broken = deps.store.new("坏快照").snapshot
    assert broken is not None
    deps.store.snapshot_path(broken.session_id).write_text("{坏", encoding="utf-8")

    run = drivers.run_app([f"/switch {broken.session_id}", "/exit"], deps=deps)
    assert run.code == 0
    assert f"会话快照不可读：{broken.session_id}" in run.stdout
    assert "未切换" in run.stdout


def test_app_switch_blocked_when_persist_fails(tmp_path: Path) -> None:
    deps = _deps(tmp_path, drivers.FakeTransport([]))
    assert deps.store is not None
    target = deps.store.new("工作").snapshot
    assert target is not None
    original = deps.store.save

    def broken_save(snapshot):  # noqa: ANN001 - 测试替身
        return store_module.StoreOutcome(store_module.OutcomeKind.WRITE_FAILED, snapshot)

    deps.store.save = broken_save  # type: ignore[method-assign]
    try:
        run = drivers.run_app(["/switch 工作", "/exit"], deps=deps)
    finally:
        deps.store.save = original  # type: ignore[method-assign]
    assert run.code == 0
    assert "当前会话无法持久化，已取消切换" in run.stdout
    assert "已切换到会话" not in run.stdout
    assert "会话快照写入失败" in run.stdout  # 一次性降级提示
    assert "（会话未持久化）" in run.stdout


def test_app_delete_partial_and_vanished(tmp_path: Path) -> None:
    deps = _deps(tmp_path, drivers.FakeTransport([]))
    assert deps.store is not None
    target = deps.store.new("工作").snapshot
    assert target is not None
    original = deps.store.delete
    deps.store.delete = lambda session_id: store_module.StoreOutcome(  # type: ignore[method-assign]
        store_module.OutcomeKind.PARTIAL_DELETE, None, str(tmp_path / "records" / "x.jsonl")
    )
    try:
        run = drivers.run_app(["/delete 工作", "y", "/exit"], deps=deps)
    finally:
        deps.store.delete = original  # type: ignore[method-assign]
    assert "已删除会话：工作（" in run.stdout
    assert "会话已删除，但记录文件删除失败：" in run.stdout
    assert "可稍后手工删除" in run.stdout


def test_app_delete_vanished_before_confirm(tmp_path: Path) -> None:
    deps = _deps(tmp_path, drivers.FakeTransport([]))
    assert deps.store is not None
    target = deps.store.new("工作").snapshot
    assert target is not None
    original = deps.store.delete
    deps.store.delete = lambda session_id: store_module.StoreOutcome(  # type: ignore[method-assign]
        store_module.OutcomeKind.NOT_FOUND, None, "快照不存在"
    )
    try:
        run = drivers.run_app(["/delete 工作", "y", "/exit"], deps=deps)
    finally:
        deps.store.delete = original  # type: ignore[method-assign]
    assert "（可能已被其它实例删除）；未执行删除" in run.stdout


def test_app_store_missing_notices(tmp_path: Path) -> None:
    deps = _deps(tmp_path, drivers.FakeTransport([]))
    deps.store = None
    run = drivers.run_app(["/new 工作", "/list", "/switch", "/delete", "/exit"], deps=deps)
    assert run.code == 0
    assert run.stdout.count("会话存储不可用") == 4


def test_app_pointer_failure_notice(tmp_path: Path) -> None:
    deps = _deps(tmp_path, drivers.FakeTransport([]))
    assert deps.store is not None
    deps.store.set_current = lambda session_id: store_module.StoreOutcome(  # type: ignore[method-assign]
        store_module.OutcomeKind.WRITE_FAILED, None, "指针写入失败"
    )
    deps.store.new("工作")
    run = drivers.run_app(["/new 生活", "/exit"], deps=deps)
    assert run.code == 0
    assert "会话指针更新失败" in run.stdout


def test_app_delete_last_creates_blank_session(tmp_path: Path) -> None:
    deps = _deps(tmp_path, drivers.FakeTransport([]))
    assert deps.store is not None
    run = drivers.run_app(["/delete 会话1", "y", "/exit"], deps=deps)
    assert run.code == 0
    assert "已删除会话：会话1（" in run.stdout
    assert "已新建会话：会话1（" in run.stdout
    assert deps.session.messages == []


def test_cli_startup_restore_and_new_session_flag(tmp_path: Path) -> None:
    clock = FakeClock()
    first = drivers.run_cli(
        ["你好", "/exit"],
        transport=drivers.FakeTransport([_ok_turn()]),
        record_dir=tmp_path / "records",
        clock=clock,
        config_path=tmp_path / "absent.json",
    )
    assert first.code == 0
    assert "已新建会话：会话1（" in first.stdout

    restored = drivers.run_cli(
        ["/exit"],
        transport=drivers.FakeTransport([]),
        record_dir=tmp_path / "records",
        clock=clock,
        config_path=tmp_path / "absent.json",
    )
    assert restored.code == 0
    assert "已恢复上次会话：会话1（" in restored.stdout
    assert "1 轮" in restored.stdout

    fresh = drivers.run_cli(
        ["/exit"],
        transport=drivers.FakeTransport([]),
        record_dir=tmp_path / "records",
        clock=clock,
        config_path=tmp_path / "absent.json",
        argv=["--new-session"],
    )
    assert fresh.code == 0
    assert "已跳过恢复，新建会话：会话2（" in fresh.stdout


def test_cli_startup_stale_and_corrupt_pointer(tmp_path: Path) -> None:
    clock = FakeClock()
    drivers.run_cli(
        ["/exit"],
        transport=drivers.FakeTransport([]),
        record_dir=tmp_path / "records",
        clock=clock,
        config_path=tmp_path / "absent.json",
    )
    sessions = tmp_path / "sessions"
    (sessions / ".last-session").write_text("session-20260101-000000-dead\n", encoding="utf-8")
    stale = drivers.run_cli(
        ["/exit"],
        transport=drivers.FakeTransport([]),
        record_dir=tmp_path / "records",
        clock=clock,
        config_path=tmp_path / "absent.json",
    )
    assert stale.code == 0
    assert "上次会话不可用：session-20260101-000000-dead" in stale.stdout

    (sessions / ".last-session").write_text("不是会话 ID\n", encoding="utf-8")
    corrupt = drivers.run_cli(
        ["/exit"],
        transport=drivers.FakeTransport([]),
        record_dir=tmp_path / "records",
        clock=clock,
        config_path=tmp_path / "absent.json",
    )
    assert corrupt.code == 0
    assert "已新建会话" in corrupt.stdout

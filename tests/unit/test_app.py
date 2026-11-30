"""MOD-001/MOD-013 入口编排与交互循环（WB-050～WB-053、WB-006）。

说明（与 design-p2 §2.3 的差异，已记入 dev-report）：设计 §2.3 的 12 个 unit 文件清单
未给 MOD-001/MOD-013 安排文件，但其白盒用例（WB-006/050/051/052/053）是可注入驱动的
单元级验证，且 `unit` 命令带 `--cov-fail-under=70`，故单独成文以保证覆盖与可追溯。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from chat_harness import app as app_module
from chat_harness import cli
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
    return app_module.Deps(
        config=drivers.make_config(),
        session=Session(),
        ledger=UsageLedger(),
        record=writer,
        clock=clock,
        transport=transport,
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
            "/delete",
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

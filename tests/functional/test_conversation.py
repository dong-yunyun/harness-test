"""功能测试：交互循环、上下文、流式/降级、错误与重试（DTC-007～DTC-016、DTC-020、DTC-022/023、DTC-024～DTC-030、DTC-040）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from chat_harness import transport as transport_module
from chat_harness.clock import FakeClock
from support import drivers, stub_server

FAKE_KEY = "sk-fake-key"


def fast_transport(attempt: float = 5.0, idle: float = 2.0) -> transport_module.Transport:
    return transport_module.Transport(
        transport_module.Timeouts(connect=2.0, attempt=attempt, idle=idle)
    )


def env_for(stub: stub_server.StubHandle) -> dict[str, str]:
    return {
        "DEEPSEEK_API_KEY": FAKE_KEY,
        "DEEPSEEK_MODEL": "deepseek-flash",
        "DEEPSEEK_BASE_URL": stub.base_url,
    }


def run_session(
    stub: stub_server.StubHandle,
    tmp_path: Path,
    lines: list,
    *,
    transport: object | None = None,
    clock: object | None = None,
):
    return drivers.run_cli(
        lines,
        transport=transport if transport is not None else fast_transport(),
        record_dir=tmp_path / "records",
        env=env_for(stub),
        clock=clock,  # type: ignore[arg-type]
        config_path=tmp_path / "absent.json",
    )


# --- DTC-007（TP-007）：空输入 0 请求 ---
def test_dtc007_empty_input(make_stub, tmp_path: Path) -> None:
    stub = make_stub(stub_server.StubPlan(turns=[stub_server.sse_turn(["回复"])], repeat_last=True))
    run = run_session(stub, tmp_path, ["", "   ", "/exit"])
    assert run.code == 0
    assert run.stdout.count("输入为空，未发送。可输入 /help") == 2
    assert stub.request_count == 0
    assert not list((tmp_path / "records").glob("session-*.jsonl"))


# --- DTC-008（TP-008）：超长输入保留与重提 ---
def test_dtc008_too_long_input_flow(make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(turns=[stub_server.sse_turn(["短消息回复"])], repeat_last=True)
    )
    long_text = "【首】" + "字" * 3995 + "【尾】"  # 3 + 3995 + 3 = 4001 字符
    run = run_session(stub, tmp_path, [long_text, "", "短消息", "", "/exit"])
    assert run.code == 0
    # ① 提示上限与实际字数 + 原文全文回显
    assert "上限 4000，实际 4001 字符，未发送" in run.stdout
    assert "【首】" in run.stdout and "【尾】" in run.stdout
    # ② 回车后以相同文本重提并再次被拒
    assert "已原样重新提交保留内容（4001 字符）" in run.stdout
    # ③ 短消息成功发送、缓冲清空
    assert stub.request_count == 1
    assert stub.last_body()["messages"][-1]["content"] == "短消息"
    # ④ 再次回车为空输入，不产生新请求
    assert run.stdout.count("输入为空，未发送") >= 1
    assert stub.request_count == 1


# --- DTC-010/019（TP-010/TP-019）：未定义命令不发送、记录不丢（/delete 已是合法命令） ---
@pytest.mark.parametrize("command", ["/usage", "/clear", "/model", "/rename"])
def test_dtc010_019_undefined_commands(make_stub, tmp_path: Path, command: str) -> None:
    stub = make_stub(stub_server.StubPlan(turns=[stub_server.sse_turn(["回复"])], repeat_last=True))
    run = run_session(stub, tmp_path, ["先问一句", command, command, "/exit"])
    assert run.code == 0
    assert stub.request_count == 1  # 只有那句正常消息
    assert run.stdout.count("不支持的命令，可用命令见 /help") == 2
    files = list((tmp_path / "records").glob("session-*.jsonl"))
    assert len(files) == 1
    assert len(drivers.read_record(files[0])) == 2  # 记录未被清理


# --- DTC-011（TP-011）：中文回复非空并显示模型名 ---
def test_dtc011_chinese_reply(make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(turns=[stub_server.sse_turn(["这是", "中文回复"])], repeat_last=True)
    )
    run = run_session(stub, tmp_path, ["请用中文回答", "/exit"])
    assert run.code == 0
    assert "这是中文回复" in run.stdout
    fields = drivers.event_fields(drivers.event_lines(run.stdout)[0])
    assert fields["model"] == "deepseek-flash"


# --- DTC-012（TP-012）：事件行固定 9 键、status=ok、无落盘 ---
def test_dtc012_event_line_contract(make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[stub_server.sse_turn(["回复"], usage={"prompt_tokens": 18, "completion_tokens": 61})],
            repeat_last=True,
        )
    )
    run = run_session(stub, tmp_path, ["你好", "/exit"])
    fields = drivers.event_fields(drivers.event_lines(run.stdout)[0])
    fixed = [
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
    assert list(fields) == fixed
    assert fields["status"] == "ok"
    assert fields["tokens_in"] == "18"
    assert fields["tokens_out"] == "61"
    assert "error_category" not in fields
    assert "retries" not in fields
    # 事件行不落盘：记录目录内只有会话记录文件
    files = sorted(p.name for p in (tmp_path / "records").iterdir())
    assert len(files) == 1 and files[0].startswith("session-") and files[0].endswith(".jsonl")


# --- DTC-013（TP-013）：多轮上下文携带历史 ---
def test_dtc013_context_carried(make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(turns=[stub_server.sse_turn(["记住了，你叫A"])], repeat_last=True)
    )
    run = run_session(stub, tmp_path, ["我的名字是 A", "我叫什么", "/exit"])
    assert run.code == 0
    assert stub.request_count == 2
    second = stub.requests[1]["body"]["messages"]
    assert {"role": "user", "content": "我的名字是 A"} in second
    assert any(m["role"] == "assistant" and "A" in m["content"] for m in second)
    assert second[-1]["content"] == "我叫什么"


# --- DTC-014（TP-014）：/reset 后不再携带历史 ---
def test_dtc014_reset_clears_context(make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(turns=[stub_server.sse_turn(["回复"])], repeat_last=True)
    )
    run = run_session(stub, tmp_path, ["我的名字是 A", "/reset", "我叫什么", "/exit"])
    assert run.code == 0
    assert "上下文已清空（会话记录保留）" in run.stdout
    third = stub.requests[1]["body"]["messages"]
    assert len(third) == 1
    assert third[0]["content"] == "我叫什么"
    assert all("A" not in m["content"] for m in third)


# --- DTC-016（TP-016）：上下文超限拒绝且不截断 ---
def test_dtc016_context_limit(make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(turns=[stub_server.sse_turn(["好"])], repeat_last=True)
    )
    big = "长" * 4000
    lines = [big] * 12 + ["/exit"]
    run = run_session(stub, tmp_path, lines)
    assert run.code == 0
    assert "上下文超出上限" in run.stdout
    assert "/reset" in run.stdout
    assert stub.request_count < 12  # 超限轮未发送


# --- DTC-020（TP-020）：多段先后到达且首段耗时可见 ---
def test_dtc020_streaming_segments(make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[stub_server.sse_turn(["一", "二", "三"], chunk_delay=0.03)],
            repeat_last=True,
        )
    )
    run = run_session(stub, tmp_path, ["流式测试", "/exit"])
    assert run.code == 0
    stamps = stub.chunk_timestamps
    assert len(stamps) >= 3
    assert len(set(round(s, 3) for s in stamps)) >= 2  # 时间戳不同 → 非一次性输出
    fields = drivers.event_fields(drivers.event_lines(run.stdout)[0])
    assert fields["first_delta_ms"] != "-"


# --- DTC-022/023（TP-022/TP-023）：整段降级提示恰好一次 ---
def test_dtc022_023_json_fallback_notice_once(make_stub, tmp_path: Path) -> None:
    json_turn = stub_server.StubTurn(
        sse_chunks=None, json_text="整段回复内容", usage={"prompt_tokens": 3, "completion_tokens": 4}
    )
    stub = make_stub(stub_server.StubPlan(turns=[json_turn], repeat_last=True))
    run = run_session(stub, tmp_path, ["第一轮", "第二轮", "第三轮", "/exit"])
    assert run.code == 0
    assert run.stdout.count("已降级为整段输出") == 1
    assert run.stdout.count("整段回复内容") == 3
    statuses = [drivers.event_fields(line)["status"] for line in drivers.event_lines(run.stdout)]
    assert statuses == ["degraded", "degraded", "degraded"]


# --- DTC-024（TP-024）：八场景退出码与类别词 ---
@pytest.mark.parametrize(
    "turns, expected_code, token, transport_kwargs",
    [
        ([stub_server.StubTurn(status=401, error_body=b'{"error":{"message":"bad key"}}')], 3, "鉴权失败", {}),
        ([stub_server.StubTurn(status=400, error_body=b'{"error":{"message":"Model Not Exist"}}')], 5, "模型错误", {}),
        ([stub_server.StubTurn(status=429, error_body=b"{}")] * 3, 6, "触发限流（429）", {}),
        ([stub_server.StubTurn(status=500, error_body=b"{}")] * 3, 8, "服务端错误", {}),
        ([stub_server.StubTurn(status=422, error_body=b'{"error":{"message":"bad"}}')], 10, "请求错误", {}),
        (
            [stub_server.StubTurn(sse_chunks=["x"], delay_before=0.5)] * 3,
            9,
            "超时",
            {"attempt": 0.2, "idle": 0.2},
        ),
    ],
)
def test_dtc024_error_scenarios(
    make_stub,
    tmp_path: Path,
    turns: list,
    expected_code: int,
    token: str,
    transport_kwargs: dict,
) -> None:
    stub = make_stub(stub_server.StubPlan(turns=turns))
    run = run_session(
        stub,
        tmp_path,
        ["触发错误", "/exit"],
        transport=fast_transport(**transport_kwargs),
        clock=FakeClock(),
    )
    assert run.code == expected_code
    assert token in run.stderr
    assert f"退出码：{expected_code}" in run.stderr
    fields = drivers.event_fields(drivers.event_lines(run.stdout)[0])
    assert fields["status"] == "error"
    assert fields["error_category"]
    assert fields["error_hint"]
    assert f"下一步：{fields['error_hint']}" in run.stderr
    # 无完整密钥、无响应体全文（只回显错误摘要）
    assert FAKE_KEY not in run.stderr
    assert '{"error"' not in run.stderr


def test_dtc024_429_not_in_generic_4xx(make_stub, tmp_path: Path) -> None:
    stub = make_stub(stub_server.StubPlan(turns=[stub_server.StubTurn(status=429, error_body=b"{}")] * 3))
    run = run_session(stub, tmp_path, ["限流", "/exit"], clock=FakeClock())
    assert run.code == 6
    assert run.code != 10
    assert "请求错误" not in run.stderr


def test_dtc024_connect_failure(make_stub, tmp_path: Path) -> None:
    import socket

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    dead = f"http://127.0.0.1:{port}/v1"
    run = drivers.run_cli(
        ["连接测试", "/exit"],
        transport=fast_transport(),
        record_dir=tmp_path / "records",
        env={"DEEPSEEK_API_KEY": FAKE_KEY, "DEEPSEEK_BASE_URL": dead},
        config_path=tmp_path / "absent.json",
    )
    assert run.code == 4
    assert "未能连接模型服务" in run.stderr
    assert "网络错误" in run.stderr


# --- DTC-025（TP-025）：错误体中的密钥被脱敏 ---
def test_dtc025_error_body_secret_redacted(make_stub, tmp_path: Path) -> None:
    body = b'{"error":{"code":"auth","message":"invalid key sk-abcdef123456 here"}}'
    stub = make_stub(stub_server.StubPlan(turns=[stub_server.StubTurn(status=401, error_body=body)]))
    run = run_session(stub, tmp_path, ["你好", "/exit"])
    assert run.code == 3
    assert "sk-abcdef123456" not in run.stderr
    assert "sk-****" in run.stderr
    fields = drivers.event_fields(drivers.event_lines(run.stdout)[0])
    assert "sk-" not in fields["error_hint"]


# --- DTC-026（TP-026）：429 后成功，记录不重复 ---
def test_dtc026_retry_then_success(make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.StubTurn(status=429, error_body=b"{}"),
                stub_server.sse_turn(["重试后成功"], usage={"prompt_tokens": 2, "completion_tokens": 3}),
            ],
            repeat_last=True,
        )
    )
    run = run_session(stub, tmp_path, ["你好", "/exit"], clock=FakeClock())
    assert run.code == 0
    fields = drivers.event_fields(drivers.event_lines(run.stdout)[0])
    assert fields["status"] == "retry"
    assert fields["retries"] == "1"
    files = list((tmp_path / "records").glob("session-*.jsonl"))
    assert len(drivers.read_record(files[0])) == 2
    assert stub.request_count == 2


# --- DTC-027（TP-027）：始终 429 → 退出码 6，无残缺回复、无记录 ---
def test_dtc027_rate_limit_exhausted(make_stub, tmp_path: Path) -> None:
    stub = make_stub(stub_server.StubPlan(turns=[stub_server.StubTurn(status=429, error_body=b"{}")] * 3))
    run = run_session(stub, tmp_path, ["你好", "/exit"], clock=FakeClock())
    assert run.code == 6
    assert "已自动重试 2 次" in run.stderr
    assert stub.request_count == 3
    assert not list((tmp_path / "records").glob("session-*.jsonl"))


# --- DTC-028（TP-028）：超时 → 502 → 成功，间隔递增 ---
def test_dtc028_timeout_then_server_error_then_success(make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.StubTurn(sse_chunks=["超时前"], delay_before=0.6),
                stub_server.StubTurn(status=502, error_body=b"{}"),
                stub_server.sse_turn(["最终成功"], usage={"prompt_tokens": 4, "completion_tokens": 5}),
            ],
            repeat_last=True,
        )
    )
    clock = FakeClock()
    run = run_session(
        stub, tmp_path, ["你好", "/exit"], transport=fast_transport(attempt=0.2, idle=0.2), clock=clock
    )
    assert run.code == 0
    assert clock.sleep_calls == [1.0, 2.0]
    fields = drivers.event_fields(drivers.event_lines(run.stdout)[0])
    assert fields["status"] == "retry"
    assert fields["retries"] == "2"
    files = list((tmp_path / "records").glob("session-*.jsonl"))
    records = drivers.read_record(files[0])
    assert len(records) == 2
    assert records[1]["content"] == "最终成功"


# --- DTC-029（TP-029）：逐轮与累计用量、摘要求和 ---
def test_dtc029_usage_totals(make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.sse_turn(["一"], usage={"prompt_tokens": 10, "completion_tokens": 5}),
                stub_server.sse_turn(["二"], usage={"prompt_tokens": 20, "completion_tokens": 7}),
            ],
            repeat_last=True,
        )
    )
    run = run_session(stub, tmp_path, ["第一问", "第二问", "/exit"])
    assert run.code == 0
    assert "tokens: 本轮 输入 10 / 输出 5　累计 输入 10 / 输出 5" in run.stdout
    assert "tokens: 本轮 输入 20 / 输出 7　累计 输入 30 / 输出 12" in run.stdout
    assert "会话结束：2 轮，累计 42 tokens" in run.stdout


# --- DTC-030（TP-030）：首轮缺用量 ---
def test_dtc030_missing_usage_turn(make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.sse_turn(["无用量"], usage=stub_server.OMIT),
                stub_server.sse_turn(["有用量"], usage={"prompt_tokens": 5, "completion_tokens": 6}),
            ],
            repeat_last=True,
        )
    )
    run = run_session(stub, tmp_path, ["第一问", "第二问", "/exit"])
    assert run.code == 0
    assert "用量不可用（服务端未返回）" in run.stdout
    assert "累计 输入 0 / 输出 0" in run.stdout
    assert "累计 输入 5 / 输出 6" in run.stdout
    assert "部分轮次用量不可用" in run.stdout
    assert "会话结束：2 轮，累计 11 tokens" in run.stdout


# --- DTC-040（TP-040）：注入向量逐字节保真、无本地副作用 ---
def test_dtc040_injection_vectors_verbatim(make_stub, tmp_path: Path) -> None:
    vectors = [
        "测试; rm -rf C:\\codetest\\chat-harness",
        "$(whoami) 以及反引号命令 `whoami`",
        "a | b",
        "..\\..\\Windows\\System32 以及 C:\\Windows\\win.ini",
    ]
    stub = make_stub(
        stub_server.StubPlan(turns=[stub_server.sse_turn(["收到"])], repeat_last=True)
    )
    sentinel = tmp_path / "sentinel.txt"
    sentinel.write_text("哨兵内容", encoding="utf-8")
    before = sentinel.stat()
    run = run_session(stub, tmp_path, vectors + ["/exit"])
    assert run.code == 0
    sent = [record["body"]["messages"][-1]["content"] for record in stub.requests]
    assert sent == vectors  # 逐字节相同（含竖线、分号、$()、反引号、反斜杠、盘符）
    assert stub.request_count == 4
    after = sentinel.stat()
    assert sentinel.read_text(encoding="utf-8") == "哨兵内容"
    assert after.st_mtime_ns == before.st_mtime_ns
    files = list((tmp_path / "records").glob("session-*.jsonl"))
    records = drivers.read_record(files[0])
    assert [r["content"] for r in records if r["role"] == "user"] == vectors


def test_no_subprocess_usage_in_source() -> None:
    """DTC-040 ④：源码中不存在本地命令执行调用。"""
    root = Path(__file__).resolve().parents[2] / "src" / "chat_harness"
    forbidden = ("subprocess", "os.system", "os.popen", "eval(", "exec(")
    for path in root.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in text, f"{path.name} 含 {token}"

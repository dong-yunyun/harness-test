"""验收测试 B：单轮对话、多轮上下文、流式呈现与用量可见。

覆盖：TC-013～TC-024（TP-011～TP-016、TP-020～TP-023、TP-029、TP-030；REQ-002/REQ-003/
REQ-005/REQ-008）。判定依据：澄清件 §6.4 与 REQ 验收标准、design-p2 IF-037/IF-038、
§6.3 边界表（4000/32000 字符、缓冲优先级）。
"""

from __future__ import annotations

from pathlib import Path

from support import acceptance as acc, stub_server


# --- TC-013 / TP-011 / REQ-002：单轮对话往返（正文非空 + 标注生效模型名） ---
def test_tc013_single_turn_roundtrip(run_harness, ok_stub) -> None:
    question = "用一句话解释什么是多轮对话的上下文。"
    run = run_harness([question, "/exit"], base_url=ok_stub.base_url)

    assert run.code == 0
    assert "请求中…（模型：deepseek-flash）" in run.stdout
    assert "你好，这是验收桩回复。" in run.stdout  # 流式两段拼接后的完整正文
    payload = ok_stub.last_body()
    assert payload["model"] == "deepseek-flash"
    assert payload["messages"] == [{"role": "user", "content": question}]
    assert payload["stream"] is True


# --- TC-014 / TP-012 / REQ-005：请求级事件行固定 9 键、status=ok、不落盘 ---
def test_tc014_event_line_contract(run_harness, ok_stub, tmp_path: Path) -> None:
    run = run_harness(["字段核对", "/exit"], base_url=ok_stub.base_url)

    assert run.code == 0
    parsed = acc.events(run.stdout)
    assert len(parsed) == 1
    event = parsed[0]
    assert set(event) == {
        "turn",
        "time",
        "model",
        "base_url_source",
        "elapsed_ms",
        "first_delta_ms",
        "tokens_in",
        "tokens_out",
        "status",
    }
    assert event["turn"] == "1"
    assert event["model"] == "deepseek-flash"
    assert event["base_url_source"] == "环境变量"
    assert event["status"] == "ok"
    assert event["first_delta_ms"] != "-"
    assert (int(event["tokens_in"]), int(event["tokens_out"])) == (11, 7)

    # 事件行只出现在终端：记录文件内不得出现事件行
    files = acc.record_files(acc.records_dir(tmp_path))
    assert len(files) == 1
    assert "事件：" not in files[0].read_text(encoding="utf-8")


# --- TC-015 / TP-020 / REQ-005：至少两段先后到达、时间戳不同、首段耗时可见 ---
def test_tc015_streaming_segments_are_progressive(run_harness, make_stub) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.sse_turn(
                    ["第一段", "第二段", "第三段"],
                    usage={"prompt_tokens": 3, "completion_tokens": 4},
                    chunk_delay=0.02,
                )
            ],
            repeat_last=True,
        )
    )

    run = run_harness(["流式验证", "/exit"], base_url=stub.base_url)

    assert run.code == 0
    assert "第一段第二段第三段" in run.stdout
    assert run.stdout.count("第一段") == 1  # 无重复拼接
    stamps = stub.chunk_timestamps
    assert len(stamps) >= 3
    assert all(later > earlier for earlier, later in zip(stamps, stamps[1:]))
    event = acc.events(run.stdout)[0]
    assert event["first_delta_ms"] != "-"
    assert int(event["first_delta_ms"]) >= 0


# --- TC-016 / TP-013 / REQ-003：多轮上下文随请求携带，回复可承接指代 ---
def test_tc016_multi_turn_context_is_carried(run_harness) -> None:
    transport = acc.InProcessTransport()

    run = run_harness(
        ["我的名字是 A。", "我叫什么名字？", "/exit"],
        base_url="http://in-process.invalid/v1",
        transport=transport,
    )

    assert run.code == 0
    assert transport.request_count == 2
    second = transport.calls[1]["payload"]["messages"]
    assert [m["role"] for m in second] == ["user", "assistant", "user"]
    assert second[0]["content"] == "我的名字是 A。"
    assert second[1]["content"] == "历史：我的名字是 A。"  # 上一轮回复被带回
    assert second[2]["content"] == "我叫什么名字？"
    # 回复正文承接了上一轮内容（替身只在真的收到历史时才回显）
    assert "历史：我的名字是 A。 | 我叫什么名字？" in run.stdout
    assert run.stdout.count("我叫什么名字？") == 1


# --- TC-017 / TP-014 / REQ-003：/reset 清空上下文、记录保留 ---
def test_tc017_reset_clears_context(run_harness, tmp_path: Path) -> None:
    transport = acc.InProcessTransport()

    run = run_harness(
        ["我的名字是 A。", "/reset", "我叫什么名字？", "/exit"],
        base_url="http://in-process.invalid/v1",
        transport=transport,
    )

    assert run.code == 0
    assert "上下文已清空（会话记录保留）" in run.stdout
    assert transport.request_count == 2
    third = transport.calls[1]["payload"]["messages"]
    assert third == [{"role": "user", "content": "我叫什么名字？"}]
    after_reset = run.stdout.split("上下文已清空", 1)[1]
    assert "我的名字是 A" not in after_reset
    # 记录不被 /reset 清空：两轮各 2 行
    files = acc.record_files(acc.records_dir(tmp_path))
    assert len(files) == 1
    assert len(acc.read_jsonl(files[0])) == 4


# --- TC-018 / TP-015 / REQ-009：新会话不把记录加载进上下文（快照恢复另由 TP-009 覆盖） ---
def test_tc018_restart_does_not_load_records(run_harness, ok_stub, tmp_path: Path) -> None:
    first = run_harness(["我的名字是 A。", "/exit"], base_url=ok_stub.base_url)
    assert first.code == 0
    files_after_first = acc.record_files(acc.records_dir(tmp_path))
    assert len(files_after_first) == 1

    second = run_harness(["我叫什么名字？", "/exit"], base_url=ok_stub.base_url, argv=["--new-session"])

    assert second.code == 0
    assert ok_stub.last_body()["messages"] == [{"role": "user", "content": "我叫什么名字？"}]
    files = acc.record_files(acc.records_dir(tmp_path))
    assert len(files) == 2
    sessions = {acc.read_jsonl(path)[0]["session"] for path in files}
    assert len(sessions) == 2  # 两次会话各写各的文件


# --- TC-019 / TP-016 / REQ-003：上下文 32,000 通过 / 32,001 拒绝且不截断 ---
def test_tc019_context_limit_boundary(run_harness) -> None:
    # ① 历史 31,999 + 1 字符 = 32,000 → 允许发送（守卫为 `>`，等于上限通过）
    transport = acc.InProcessTransport(reply="答" * 4000)
    lines = ["问" * 4000, "问" * 4000, "问" * 4000, "问" * 3999, "短", "/exit"]
    run = run_harness(lines, base_url="http://in-process.invalid/v1", transport=transport, argv=["--new-session"])
    assert run.code == 0
    assert "上下文超出上限" not in run.stdout
    assert transport.request_count == 5

    # ② 历史 32,000 + 1 字符 = 32,001 → 拒绝、0 请求、历史未被截断
    transport = acc.InProcessTransport(reply="答" * 4000)
    lines = ["问" * 4000, "问" * 4000, "问" * 4000, "问" * 4000, "短", "/reset", "重来一问", "/exit"]
    run = run_harness(lines, base_url="http://in-process.invalid/v1", transport=transport, argv=["--new-session"])
    assert run.code == 0
    assert "上下文超出上限" in run.stdout
    assert "建议 /reset" in run.stdout
    assert transport.request_count == 5  # 前 4 轮 + reset 后的 1 轮；被拒轮 0 请求
    # 第 4 轮请求带完整历史（3 对 + 本轮 = 7 条），说明未静默丢弃最早消息
    fourth = transport.calls[3]["payload"]["messages"]
    assert [m["role"] for m in fourth] == ["user", "assistant"] * 3 + ["user"]
    # /reset 后只带当前输入
    assert transport.last_messages() == [{"role": "user", "content": "重来一问"}]


# --- TC-020 / TP-022 / REQ-005：整段降级恰好提示一次、回复完整 ---
def test_tc020_json_mode_degrades_once(run_harness, make_stub) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.StubTurn(
                    json_text="整段输出回复正文",
                    usage={"prompt_tokens": 5, "completion_tokens": 6},
                )
            ],
            repeat_last=True,
        )
    )

    run = run_harness(["你好", "/exit"], base_url=stub.base_url)

    assert run.code == 0
    assert run.stdout.count("已降级为整段输出") == 1
    assert "整段输出回复正文" in run.stdout
    event = acc.events(run.stdout)[0]
    assert event["status"] == "degraded"
    assert event["first_delta_ms"] != "-"


# --- TC-021 / TP-023 / REQ-005：后续轮次不重复降级提示，记录格式不变 ---
def test_tc021_degrade_notice_not_repeated(run_harness, make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.StubTurn(
                    json_text="整段回复",
                    usage={"prompt_tokens": 2, "completion_tokens": 3},
                )
            ],
            repeat_last=True,
        )
    )

    run = run_harness(["一问", "二问", "三问", "/exit"], base_url=stub.base_url)

    assert run.code == 0
    assert run.stdout.count("已降级为整段输出") == 1
    assert run.stdout.count("整段回复") == 3
    assert {event["status"] for event in acc.events(run.stdout)} == {"degraded"}
    files = acc.record_files(acc.records_dir(tmp_path))
    assert len(acc.read_jsonl(files[0])) == 6


# --- TC-022 / TP-029 / REQ-008：每轮与累计用量可见，摘要等于逐轮求和 ---
def test_tc022_usage_visible_and_summed(run_harness, make_stub) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.sse_turn(["一"], usage={"prompt_tokens": 10, "completion_tokens": 5}),
                stub_server.sse_turn(["二"], usage={"prompt_tokens": 20, "completion_tokens": 7}),
            ],
            repeat_last=True,
        )
    )

    run = run_harness(["第一问", "第二问", "/exit"], base_url=stub.base_url)

    assert run.code == 0
    lines = acc.token_lines(run.stdout)
    assert len(lines) == 2
    first = acc.parse_token_line(lines[0])
    second = acc.parse_token_line(lines[1])
    assert first["round"] == (10, 5) and first["total"] == (10, 5)
    assert second["round"] == (20, 7) and second["total"] == (30, 12)
    assert "会话结束：2 轮，累计 42 tokens" in acc.summary_line(run.stdout)


# --- TC-023 / TP-030 / REQ-008：缺失用量按 0、累计不虚增、摘要标注 ---
def test_tc023_missing_usage_degrades_to_zero(run_harness, make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.sse_turn(["一"], usage=stub_server.OMIT),
                stub_server.sse_turn(["二"], usage={"prompt_tokens": 4, "completion_tokens": 6}),
            ],
            repeat_last=True,
        )
    )

    run = run_harness(["第一问", "第二问", "/exit"], base_url=stub.base_url)

    assert run.code == 0
    lines = acc.token_lines(run.stdout)
    assert len(lines) == 2
    assert "用量不可用（服务端未返回）" in lines[0]
    assert acc.parse_token_line(lines[0])["total"] == (0, 0)  # 不虚增
    assert acc.parse_token_line(lines[1])["total"] == (4, 6)
    summary = acc.summary_line(run.stdout)
    assert "2 轮" in summary and "累计 10 tokens" in summary
    assert "部分轮次用量不可用" in summary
    # 对话未中断：两轮都完成并落盘（4 行）；缺失轮的 assistant 行标注 unavailable 且按 0
    records = acc.read_jsonl(acc.record_files(acc.records_dir(tmp_path))[0])
    assert len(records) == 4
    assistant = [r for r in records if r["role"] == "assistant"]
    assert assistant[0]["usageStatus"] == "unavailable"
    assert assistant[0]["tokens"] == {"in": 0, "out": 0}


# --- TC-024（独立回归）/ REQ-005：SSE 帧被字节边界切断后仍完整、无重复 ---
def test_tc024_stream_split_across_byte_boundaries(run_harness, make_stub) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.sse_turn(
                    ["跨块", "边界", "仍然完整"],
                    usage={"prompt_tokens": 1, "completion_tokens": 2},
                    split_every=7,
                    chunk_delay=0.005,
                )
            ],
            repeat_last=True,
        )
    )

    run = run_harness(["切块验证", "/exit"], base_url=stub.base_url)

    assert run.code == 0
    assert "跨块边界仍然完整" in run.stdout
    assert run.stdout.count("跨块") == 1
    assert run.stdout.count("仍然完整") == 1
    assert acc.events(run.stdout)[0]["status"] == "ok"

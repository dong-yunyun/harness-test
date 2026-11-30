"""验收测试 D：错误分类、退出码与有限重试。

覆盖：TC-040～TC-055（TP-024～TP-028 + design-p2 §6.2 X21；REQ-006/REQ-007/REQ-008）。
判定依据：退出码契约 2/3/4/5/6/8/9/10（design-p2 §3.1）、判定优先级（§7.6，429 永不落入
10）、三段式文案 + 事件行 `error_category`/`error_hint` 同源同值（IF-037/IF-011）、
重试上限 2 次与 1s→2s 递增（§12.3）。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from support import acceptance as acc, drivers, stub_server


def _next_step_of(stderr: str) -> str:
    for line in stderr.splitlines():
        if line.startswith("下一步："):
            return line[len("下一步：") :]
    raise AssertionError(f"错误块缺少「下一步：」；stderr=\n{stderr}")


def _assert_error_contract(
    run,
    *,
    code: int,
    category: str,
    records_dir: Path,
    expect_event: bool = True,
    expect_retries: int | None = None,
) -> None:
    """统一判定：退出码 + 三段式 + 无密钥 + 无半条记录 + 事件行错误键同源。"""
    assert run.code == code, f"期望退出码 {code}，实际 {run.code}\nstderr=\n{run.stderr}"
    assert f"错误类别：{category}" in run.stderr
    assert "原因：" in run.stderr
    assert f"退出码：{code}" in run.stderr
    assert _next_step_of(run.stderr)
    acc.assert_no_complete_key(run.stdout, "stdout")
    acc.assert_no_complete_key(run.stderr, "stderr")
    assert acc.record_files(records_dir) == []  # 失败轮不写记录（无半条回复）
    assert "tokens:" not in run.stdout  # 失败轮不打印 token 行
    if not expect_event:
        assert "事件：" not in run.stdout
        return
    events = acc.events(run.stdout)
    assert events, f"错误轮缺少事件行；stdout=\n{run.stdout}"
    event = events[-1]
    assert event["status"] == "error"
    assert event.get("error_category"), event
    assert event.get("error_hint") == _next_step_of(run.stderr)  # 与错误块同源同值
    if expect_retries is not None:
        assert event.get("retries") == str(expect_retries)


# --- TC-040 / TP-024 / REQ-006：缺配置 → 2（配置阶段无事件行） ---
def test_tc040_missing_config(run_harness, tmp_path: Path) -> None:
    run = run_harness([], env={})
    _assert_error_contract(
        run, code=2, category="配置错误", records_dir=acc.records_dir(tmp_path), expect_event=False
    )
    assert "缺少 DEEPSEEK_API_KEY" in run.stderr


# --- TC-041 / TP-024 / REQ-006：401 → 3，不重试 ---
def test_tc041_auth_failure(run_harness, make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[stub_server.StubTurn(status=401, error_body=b'{"error":{"message":"invalid api key"}}')],
            repeat_last=True,
        )
    )
    run = run_harness(["你好", "/exit"], base_url=stub.base_url)
    _assert_error_contract(run, code=3, category="鉴权失败", records_dir=acc.records_dir(tmp_path))
    assert "密钥无效或已失效" in run.stderr
    assert "若已轮换请使用新值" in run.stderr
    assert stub.request_count == 1  # 401 不重试


# --- TC-042 / TP-024 / REQ-006：连接失败 → 4，不重试 ---
def test_tc042_connect_failure(run_harness, tmp_path: Path) -> None:
    transport = acc.CountingTransport(acc.offline_transport())
    run = run_harness(
        ["你好", "/exit"],
        env=acc.env_for(acc.refused_base_url()),
        transport=transport,
    )
    _assert_error_contract(run, code=4, category="网络错误", records_dir=acc.records_dir(tmp_path))
    assert "未能连接模型服务" in run.stderr
    assert transport.calls == 1  # 连接阶段失败不重试


# --- TC-043 / TP-024 / REQ-006：模型名不被接受 → 5 ---
def test_tc043_model_rejected(run_harness, make_stub, tmp_path: Path) -> None:
    body = json.dumps({"error": {"code": "model_not_found", "message": "Model Not Exist"}}).encode()
    stub = make_stub(
        stub_server.StubPlan(turns=[stub_server.StubTurn(status=400, error_body=body)], repeat_last=True)
    )
    run = run_harness(["你好", "/exit"], base_url=stub.base_url)
    _assert_error_contract(run, code=5, category="模型错误", records_dir=acc.records_dir(tmp_path))
    assert "服务端不接受当前模型名" in run.stderr
    assert "DEEPSEEK_MODEL" in run.stderr  # 下一步建议指回固定环境变量接口
    assert stub.request_count == 1


# --- TC-044 / TP-024 / REQ-006：429 连续 3 次 → 6（不落 10 兜底） ---
def test_tc044_rate_limit_exhausted(run_harness, make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.StubTurn(
                    status=429, error_body=b'{"error":{"message":"rate limited"}}'
                )
            ]
            * 3,
            repeat_last=True,
        )
    )
    clock = drivers.FakeClock()
    run = run_harness(["你好", "/exit"], base_url=stub.base_url, clock=clock)

    _assert_error_contract(
        run, code=6, category="触发限流", records_dir=acc.records_dir(tmp_path), expect_retries=2
    )
    assert "已自动重试 2 次" in run.stderr
    assert stub.request_count == 3
    assert clock.sleep_calls == [1.0, 2.0]  # 间隔递增
    assert "请求错误" not in run.stderr  # 429 不落入其它 4xx 兜底


# --- TC-045 / TP-024 / REQ-006：500 连续 3 次 → 8 ---
def test_tc045_server_error_exhausted(run_harness, make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.StubTurn(status=500, error_body=b'{"error":{"message":"internal error"}}')
            ]
            * 3,
            repeat_last=True,
        )
    )
    clock = drivers.FakeClock()
    run = run_harness(["你好", "/exit"], base_url=stub.base_url, clock=clock)

    _assert_error_contract(
        run, code=8, category="服务端错误（500）", records_dir=acc.records_dir(tmp_path), expect_retries=2
    )
    assert "模型服务内部错误" in run.stderr
    assert stub.request_count == 3
    assert clock.sleep_calls == [1.0, 2.0]


# --- TC-046 / TP-024 / REQ-006：请求已发出后超时连续 3 次 → 9 ---
def test_tc046_timeout_exhausted(run_harness, make_stub, tmp_path: Path) -> None:
    slow = stub_server.StubTurn(
        sse_chunks=["永不出现"],
        usage={"prompt_tokens": 1, "completion_tokens": 1},
        delay_before=0.6,
    )
    stub = make_stub(stub_server.StubPlan(turns=[slow] * 3, repeat_last=True))
    clock = drivers.FakeClock()
    transport = acc.offline_transport(connect=2.0, attempt=0.2, idle=0.2)

    run = run_harness(["你好", "/exit"], base_url=stub.base_url, clock=clock, transport=transport)

    _assert_error_contract(
        run, code=9, category="网络错误/超时", records_dir=acc.records_dir(tmp_path), expect_retries=2
    )
    assert "请求超时" in run.stderr
    assert stub.request_count == 3  # 两次重试
    assert clock.sleep_calls == [1.0, 2.0]
    assert "永不出现" not in run.stdout


# --- TC-047 / TP-024 / REQ-006：其它 4xx（422）→ 10 ---
def test_tc047_other_4xx(run_harness, make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.StubTurn(
                    status=422, error_body=b'{"error":{"message":"invalid request payload"}}'
                )
            ],
            repeat_last=True,
        )
    )
    run = run_harness(["你好", "/exit"], base_url=stub.base_url)
    _assert_error_contract(run, code=10, category="请求错误（422）", records_dir=acc.records_dir(tmp_path))
    assert "服务端拒绝了本次请求" in run.stderr
    assert stub.request_count == 1


# --- TC-048 / TP-024 / REQ-006：判定优先级互斥（403→3、5xx→8；429 与兜底不混淆） ---
def test_tc048_status_priority_is_exclusive(run_harness, make_stub, tmp_path: Path) -> None:
    # 403 属于鉴权类，不得落 10
    forbidden = make_stub(
        stub_server.StubPlan(
            turns=[stub_server.StubTurn(status=403, error_body=b'{"error":{"message":"forbidden"}}')],
            repeat_last=True,
        )
    )
    run_403 = run_harness(["你好", "/exit"], base_url=forbidden.base_url)
    assert run_403.code == 3
    assert "错误类别：鉴权失败（403）" in run_403.stderr

    # 5xx 与 4xx 文案不同、类目不同
    server = make_stub(
        stub_server.StubPlan(
            turns=[stub_server.StubTurn(status=503, error_body=b'{"error":{"message":"unavailable"}}')]
            * 3,
            repeat_last=True,
        )
    )
    run_503 = run_harness(["你好", "/exit"], base_url=server.base_url, clock=drivers.FakeClock())
    assert run_503.code == 8
    assert "错误类别：服务端错误（503）" in run_503.stderr
    assert "请求错误" not in run_503.stderr


# --- TC-049 / TP-025 / REQ-010：错误体注入完整密钥形态 → 输出脱敏为 sk-**** ---
def test_tc049_injected_secret_in_error_body_is_redacted(run_harness, make_stub, tmp_path: Path) -> None:
    secret = acc.fake_complete_key()
    body = json.dumps({"error": {"message": f"invalid key {secret} used"}}).encode()
    stub = make_stub(
        stub_server.StubPlan(turns=[stub_server.StubTurn(status=401, error_body=body)], repeat_last=True)
    )

    run = run_harness(["你好", "/exit"], base_url=stub.base_url)

    assert run.code == 3
    assert secret not in run.stdout
    assert secret not in run.stderr
    assert secret not in run.stdout + run.stderr
    assert "sk-****" in run.stderr  # 脱敏形态
    assert "错误类别：鉴权失败（401）" in run.stderr
    assert "下一步：" in run.stderr
    acc.assert_no_complete_key(run.stdout + run.stderr, "错误分支输出")
    event = acc.events(run.stdout)[-1]
    assert event["status"] == "error"
    assert secret not in event.get("error_hint", "")


# --- TC-050 / TP-026 / REQ-007：首次 429、第二次成功 → 不重复记录、标注重试 ---
def test_tc050_retry_then_success_single_record(run_harness, make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.StubTurn(status=429, error_body=b'{"error":{"message":"rate limited"}}'),
                stub_server.sse_turn(["重试后成功"], usage={"prompt_tokens": 11, "completion_tokens": 7}),
            ],
            repeat_last=True,
        )
    )
    clock = drivers.FakeClock()

    run = run_harness(["你好", "/exit"], base_url=stub.base_url, clock=clock)

    assert run.code == 0
    assert "重试后成功" in run.stdout
    assert "第 1 次重试，等待 1s" in run.stdout
    assert clock.sleep_calls == [1.0]
    event = acc.events(run.stdout)[0]
    assert event["status"] == "retry"
    assert event["retries"] == "1"
    files = acc.record_files(acc.records_dir(tmp_path))
    assert len(files) == 1
    records = acc.read_jsonl(files[0])
    assert [record["role"] for record in records] == ["user", "assistant"]  # 无重复
    assert stub.request_count == 2


# --- TC-051 / TP-027 / REQ-007：始终 429 → 重试上限耗尽、无残缺回复 ---
def test_tc051_rate_limit_exhaustion_has_no_partial_reply(run_harness, make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.StubTurn(status=429, error_body=b'{"error":{"message":"rate limited"}}')
            ]
            * 3,
            repeat_last=True,
        )
    )
    clock = drivers.FakeClock()

    run = run_harness(["你好", "/exit"], base_url=stub.base_url, clock=clock)

    assert run.code == 6
    assert "触发限流（429）" in run.stderr
    assert "已自动重试 2 次" in run.stderr
    assert clock.sleep_calls == [1.0, 2.0]
    assert stub.request_count == 3
    assert "退出码：6" in run.stderr
    assert acc.record_files(acc.records_dir(tmp_path)) == []


# --- TC-052 / TP-028 / REQ-007：超时→502→成功；等待递增 1s/2s；只写一组记录 ---
def test_tc052_retry_with_backoff_then_success(run_harness, make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.StubTurn(
                    sse_chunks=["延迟段"],
                    usage={"prompt_tokens": 1, "completion_tokens": 1},
                    delay_before=0.6,
                ),
                stub_server.StubTurn(status=502, error_body=b'{"error":{"message":"bad gateway"}}'),
                stub_server.sse_turn(["最终成功"], usage={"prompt_tokens": 9, "completion_tokens": 3}),
            ],
            repeat_last=False,
        )
    )
    clock = drivers.FakeClock()
    transport = acc.offline_transport(connect=2.0, attempt=0.2, idle=0.2)

    run = run_harness(["你好", "/exit"], base_url=stub.base_url, clock=clock, transport=transport)

    assert run.code == 0
    assert "最终成功" in run.stdout
    assert "延迟段" not in run.stdout  # 失败尝试的片段被丢弃
    assert clock.sleep_calls == [1.0, 2.0]
    event = acc.events(run.stdout)[0]
    assert event["status"] == "retry"
    assert event["retries"] == "2"
    assert stub.request_count == 3
    records = acc.read_jsonl(acc.record_files(acc.records_dir(tmp_path))[0])
    assert [record["role"] for record in records] == ["user", "assistant"]
    assert records[1]["content"] == "最终成功"


# --- TC-053 / TP-028 补充 / REQ-007：重试等待中 Ctrl+C → 取消本轮、会话仍可用 ---
def test_tc053_interrupt_during_retry_wait(run_harness, make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.StubTurn(status=429, error_body=b'{"error":{"message":"rate limited"}}'),
                stub_server.sse_turn(["第二次成功"], usage={"prompt_tokens": 2, "completion_tokens": 3}),
            ],
            repeat_last=True,
        )
    )
    clock = drivers.FakeClock()
    clock.interrupt_on_sleep = True

    run = run_harness(["第一问", "第二问", "/exit"], base_url=stub.base_url, clock=clock)

    assert run.code == 0  # 取消不改退出码
    assert "已取消本轮请求" in run.stdout
    assert clock.sleep_calls == [1.0]
    records = acc.read_jsonl(acc.record_files(acc.records_dir(tmp_path))[0])
    assert len(records) == 2  # 只有第 2 轮的 user+assistant
    assert records[0]["content"] == "第二问"
    assert "第二次成功" in run.stdout


# --- TC-054 / NFR6 补充 / REQ-006：错误体只取摘要，不回显全文 ---
def test_tc054_error_body_summary_only(run_harness, make_stub, tmp_path: Path) -> None:
    long_message = "Y" * 4000
    body = json.dumps({"error": {"message": long_message}}).encode()
    stub = make_stub(
        stub_server.StubPlan(turns=[stub_server.StubTurn(status=422, error_body=body)], repeat_last=True)
    )

    run = run_harness(["你好", "/exit"], base_url=stub.base_url)

    assert run.code == 10
    assert long_message not in run.stderr  # 不回显整段响应体
    reason_line = next(line for line in run.stderr.splitlines() if line.startswith("原因："))
    assert len(reason_line) <= 300, f"原因行过长（{len(reason_line)}）：{reason_line[:60]}…"
    assert "请求错误（422）" in run.stderr


# --- TC-055 / design-p2 §6.2 X21 / REQ-008：stream_options 被 4xx 拒绝 → 去参重发一次 ---
def test_tc055_stream_options_rejected_degrades_to_missing_usage(run_harness, make_stub, tmp_path: Path) -> None:
    rejection = json.dumps(
        {"error": {"code": "unknown_parameter", "message": "Unknown parameter: stream_options"}}
    ).encode()
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.StubTurn(status=400, error_body=rejection),
                stub_server.sse_turn(["兼容降级成功"], usage=stub_server.OMIT),
            ],
            repeat_last=True,
        )
    )

    run = run_harness(["你好", "/exit"], base_url=stub.base_url)

    assert run.code == 0  # 不终止会话
    assert "兼容降级成功" in run.stdout
    assert stub.request_count == 2  # 去参数重发一次
    assert "stream_options" in stub.requests[0]["body"]
    assert "stream_options" not in stub.requests[1]["body"]
    # 不占重试额度：无重试提示、事件行无 retries
    assert "次重试" not in run.stdout
    event = acc.events(run.stdout)[0]
    assert "retries" not in event
    assert event["status"] == "ok"
    # 该轮按"未返回用量"降级：显示不可用、累计按 0、摘要标注
    lines = acc.token_lines(run.stdout)
    assert len(lines) == 1
    assert "用量不可用（服务端未返回）" in lines[0]
    assert acc.parse_token_line(lines[0])["total"] == (0, 0)
    assert "部分轮次用量不可用" in acc.summary_line(run.stdout)
    records = acc.read_jsonl(acc.record_files(acc.records_dir(tmp_path))[0])
    assert len(records) == 2
    assert records[1]["usageStatus"] == "unavailable"

"""NFR 验证：首字延迟、单轮耗时、用量可见与费用口径（N1/N2/N8/N19，DTC-020/021/029/043）。

全部离线走本地桩，不产生任何真实调用费用；真实冒烟属人工验收（design-p2 §12.5），
不写入自动化测试。
"""

from __future__ import annotations

import math
import statistics
from pathlib import Path

import pytest

from chat_harness import transport as transport_module
from support import drivers, stub_server

FAKE_KEY = "sk-fake-key"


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


def _percentile(values: list[int], pct: float) -> float:
    ordered = sorted(values)
    index = max(0, math.ceil(pct / 100.0 * len(ordered)) - 1)
    return float(ordered[index])


# --- N1 / DTC-021：连续 10 轮的首段耗时可见并满足分位目标 ---
def test_n1_first_delta_latency(make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[stub_server.sse_turn(["第一段", "第二段"], chunk_delay=0.005)],
            repeat_last=True,
        )
    )
    lines = [f"第{i}问" for i in range(1, 11)] + ["/exit"]
    run = drivers.run_cli(
        lines,
        transport=fast_transport(),
        record_dir=tmp_path / "records",
        env=env_for(stub),
        config_path=tmp_path / "absent.json",
    )
    assert run.code == 0
    events = [drivers.event_fields(line) for line in drivers.event_lines(run.stdout)]
    assert len(events) == 10
    samples = []
    for fields in events:
        assert fields["first_delta_ms"] != "-"
        samples.append(int(fields["first_delta_ms"]))
    p50 = _percentile(samples, 50)
    p95 = _percentile(samples, 95)
    # 10 组首段耗时可见（作为测试记录表的取值来源）
    assert len(samples) == 10
    assert p50 <= 3000, f"P50={p50}ms"
    assert p95 <= 6000, f"P95={p95}ms"


# --- N1 / DTC-020：至少两段先后到达且时间戳不同 ---
def test_n1_streaming_segments_have_distinct_timestamps(make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[stub_server.sse_turn(["一", "二", "三"], chunk_delay=0.02)],
            repeat_last=True,
        )
    )
    run = drivers.run_cli(
        ["流式延迟", "/exit"],
        transport=fast_transport(),
        record_dir=tmp_path / "records",
        env=env_for(stub),
        config_path=tmp_path / "absent.json",
    )
    assert run.code == 0
    stamps = stub.chunk_timestamps
    assert len(stamps) >= 3
    deltas = [b - a for a, b in zip(stamps, stamps[1:])]
    assert all(delta > 0 for delta in deltas)  # 段间确有间隔 → 非一次性输出


# --- N2 / DTC-043：5 轮单轮耗时中位数 ≤ 20s ---
def test_n2_turn_latency_median(make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.sse_turn(
                    ["这是一段不超过三百字的回复内容。"], chunk_delay=0.01
                )
            ],
            repeat_last=True,
        )
    )
    lines = [f"计时第{i}轮" for i in range(1, 6)] + ["/exit"]
    run = drivers.run_cli(
        lines,
        transport=fast_transport(),
        record_dir=tmp_path / "records",
        env=env_for(stub),
        config_path=tmp_path / "absent.json",
    )
    assert run.code == 0
    events = [drivers.event_fields(line) for line in drivers.event_lines(run.stdout)]
    assert len(events) == 5
    elapsed = [int(fields["elapsed_ms"]) for fields in events]
    median = statistics.median(elapsed)
    assert median <= 20000, f"中位数={median}ms"


# --- N19 / N8：逐轮与累计用量可见、累计等于逐轮求和 ---
def test_n19_usage_visible_and_consistent(make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.sse_turn(["一"], usage={"prompt_tokens": 10, "completion_tokens": 5}),
                stub_server.sse_turn(["二"], usage={"prompt_tokens": 20, "completion_tokens": 7}),
                stub_server.sse_turn(["三"], usage={"prompt_tokens": 1, "completion_tokens": 2}),
            ],
            repeat_last=True,
        )
    )
    run = drivers.run_cli(
        ["一", "二", "三", "/exit"],
        transport=fast_transport(),
        record_dir=tmp_path / "records",
        env=env_for(stub),
        config_path=tmp_path / "absent.json",
    )
    assert run.code == 0
    events = [drivers.event_fields(line) for line in drivers.event_lines(run.stdout)]
    assert [int(e["tokens_in"]) for e in events] == [10, 20, 1]
    assert [int(e["tokens_out"]) for e in events] == [5, 7, 2]
    assert "会话结束：3 轮，累计 45 tokens" in run.stdout
    # 不开放生成参数（避免放大输出、控制费用）
    body = stub.last_body()
    assert "temperature" not in body
    assert "max_tokens" not in body
    assert body["stream"] is True


# --- N8：请求级事件字段齐备且不落盘 ---
def test_n8_event_fields_present(make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(turns=[stub_server.sse_turn(["回复"])], repeat_last=True)
    )
    run = drivers.run_cli(
        ["字段核对", "/exit"],
        transport=fast_transport(),
        record_dir=tmp_path / "records",
        env=env_for(stub),
        config_path=tmp_path / "absent.json",
    )
    fields = drivers.event_fields(drivers.event_lines(run.stdout)[0])
    for key in (
        "turn",
        "time",
        "model",
        "base_url_source",
        "elapsed_ms",
        "first_delta_ms",
        "tokens_in",
        "tokens_out",
        "status",
    ):
        assert fields[key] not in ("", None)
    # 事件行只出现在终端，不写入记录文件
    records_dir = tmp_path / "records"
    found = sorted(records_dir.glob("session-*.jsonl")) if records_dir.exists() else []
    assert found, f"未生成记录文件；stdout=\n{run.stdout}\nstderr=\n{run.stderr}"
    record_file = found[0]
    assert "事件：" not in record_file.read_text(encoding="utf-8")


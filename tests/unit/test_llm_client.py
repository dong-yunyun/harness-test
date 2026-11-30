"""MOD-007 单轮编排：重试、降级、用量与参数兼容降级（WB-023～WB-029、WB-054、WB-059）。"""

from __future__ import annotations

import pytest

from chat_harness import llm_client
from chat_harness.clock import FakeClock
from chat_harness.errors import (
    CATEGORY_INTERNAL,
    EXIT_INTERNAL,
    MAX_RETRIES,
    AppError,
    classify,
    Phase,
)
from chat_harness.llm_client import (
    StreamModeState,
    TurnCancelled,
    build_payload,
    complete_turn,
    completions_url,
    retry_plan,
)
from chat_harness.session import Message
from chat_harness.transport import TransportError
from support import drivers

MESSAGES = [Message("user", "你好")]


class TickingClock(FakeClock):
    """每次读 `monotonic` 都前进一点，用于验证"首段打点只记一次"。"""

    def __init__(self, step: float = 0.05) -> None:
        super().__init__()
        self.step = step

    def monotonic(self) -> float:
        self._monotonic += self.step
        return self._monotonic


def _cfg(**overrides: object):
    params = {"api_key": "sk-fake-key", "base_url": "http://stub/v1"}
    params.update(overrides)
    return drivers.make_config(**params)  # type: ignore[arg-type]


def _ok(chunks=None, **kwargs):
    if chunks is None:
        chunks = [drivers.sse_bytes("回复", usage={"prompt_tokens": 3, "completion_tokens": 4})]
    return drivers.FakeResponse(chunks=chunks, **kwargs)


def _status(status: int, body: bytes = b"") -> drivers.FakeResponse:
    return drivers.FakeResponse(status=status, body=body, chunks=[])


# --- WB-024：retry_plan 延迟与上限 ---
@pytest.mark.parametrize(
    "attempt, should_retry, delay",
    [(0, True, 1.0), (1, True, 2.0), (2, False, 0.0), (5, False, 0.0)],
)
def test_wb024_retry_plan(attempt: int, should_retry: bool, delay: float) -> None:
    error = classify(429, b"", Phase.READ)
    decision = retry_plan(error, attempt)
    assert decision.should_retry is should_retry
    assert decision.delay_s == delay


# --- WB-025：鉴权/其它 4xx/连接失败在任意 attempt 都不重试 ---
@pytest.mark.parametrize(
    "status, phase",
    [(401, Phase.READ), (403, Phase.READ), (422, Phase.READ)],
)
def test_wb025_non_retryable_status(status: int, phase: Phase) -> None:
    error = classify(status, b"", phase)
    for attempt in range(4):
        assert retry_plan(error, attempt).should_retry is False


def test_wb025_connect_failure_never_retried() -> None:
    error = classify(None, None, Phase.CONNECT)
    for attempt in range(4):
        assert retry_plan(error, attempt).should_retry is False


# --- 载荷与用量 ---
def test_build_payload_shape() -> None:
    payload = build_payload("deepseek-flash", MESSAGES)
    assert payload["model"] == "deepseek-flash"
    assert payload["stream"] is True
    assert payload["stream_options"] == {"include_usage": True}
    assert payload["messages"] == [{"role": "user", "content": "你好"}]
    assert "temperature" not in payload
    assert "max_tokens" not in payload


def test_build_payload_without_usage_option_keeps_content_verbatim() -> None:
    text = "a | b; rm -rf C:\\temp $(whoami) `whoami`"
    payload = build_payload("m", [Message("user", text)], with_usage_option=False)
    assert "stream_options" not in payload
    assert payload["messages"][0]["content"] == text


def test_build_payload_accepts_dicts() -> None:
    payload = build_payload("m", [{"role": "assistant", "content": "x"}])
    assert payload["messages"] == [{"role": "assistant", "content": "x"}]


def test_extract_usage_and_url() -> None:
    assert llm_client.extract_usage({"usage": {"prompt_tokens": 1, "completion_tokens": 2}})
    assert llm_client.extract_usage({}) is None
    assert completions_url("http://h/v1") == "http://h/v1/chat/completions"
    assert completions_url("http://h/v1/") == "http://h/v1/chat/completions"


def test_is_usage_param_rejected() -> None:
    assert llm_client.is_usage_param_rejected(
        400, b'{"error":{"message":"Unknown parameter: stream_options"}}'
    )
    assert llm_client.is_usage_param_rejected(400, b'{"error":{"message":"include_usage"}}')
    assert not llm_client.is_usage_param_rejected(400, b'{"error":{"message":"bad model"}}')
    assert not llm_client.is_usage_param_rejected(200, b"stream_options")


# --- 正常一轮 ---
def test_successful_stream_turn() -> None:
    transport = drivers.FakeTransport([_ok()])
    clock = FakeClock()
    deltas: list[str] = []
    result = complete_turn(
        MESSAGES, _cfg(), transport, clock, on_delta=deltas.append
    )
    assert result.text == "回复"
    assert result.usage is not None and result.usage.prompt == 3
    assert result.usage_unavailable is False
    assert result.retries == 0
    assert result.status == "ok"
    assert result.degraded is False
    assert deltas == ["回复"]
    assert list(transport.calls[0]) == ["model", "messages", "stream", "stream_options"]


def test_missing_usage_marks_unavailable() -> None:
    transport = drivers.FakeTransport([_ok(chunks=[drivers.sse_bytes("回复")])])
    result = complete_turn(MESSAGES, _cfg(), transport, FakeClock())
    assert result.usage is None
    assert result.usage_unavailable is True
    assert result.status == "ok"


# --- WB-023：usage 缺失不中断 ---
def test_wb023_usage_missing_does_not_break_turn() -> None:
    transport = drivers.FakeTransport(
        [_ok(chunks=[drivers.sse_bytes("内容", usage=None)])]
    )
    result = complete_turn(MESSAGES, _cfg(), transport, FakeClock())
    assert result.text == "内容"
    assert result.usage_unavailable is True


# --- WB-027：降级标记一次性 ---
def test_wb027_degraded_flag_is_one_shot() -> None:
    json_response = drivers.FakeResponse(
        content_type="application/json; charset=utf-8",
        chunks=[drivers.json_bytes("整段一", usage={"prompt_tokens": 1, "completion_tokens": 2})],
    )
    json_response2 = drivers.FakeResponse(
        content_type="application/json; charset=utf-8",
        chunks=[drivers.json_bytes("整段二")],
    )
    transport = drivers.FakeTransport([json_response, json_response2])
    state = StreamModeState()
    notices: list[str] = []
    first = complete_turn(
        MESSAGES,
        _cfg(),
        transport,
        FakeClock(),
        on_degraded=lambda: notices.append("degraded"),
        mode_state=state,
    )
    second = complete_turn(
        MESSAGES,
        _cfg(),
        transport,
        FakeClock(),
        on_degraded=lambda: notices.append("degraded"),
        mode_state=state,
    )
    assert first.text == "整段一"
    assert first.status == "degraded"
    assert first.degraded is True
    assert second.degraded is True
    assert second.status == "degraded"
    assert notices == ["degraded"]  # 只提示一次


# --- WB-028：首段计时只记一次、空 Delta 不触发 ---
def test_wb028_first_delta_from_first_non_empty_frame() -> None:
    frames = drivers.sse_bytes(
        "", "第一段", "第二段", usage={"prompt_tokens": 1, "completion_tokens": 2}
    )
    transport = drivers.FakeTransport([_ok(chunks=[frames])])
    clock = TickingClock()
    result = complete_turn(MESSAGES, _cfg(), transport, clock)
    assert result.text == "第一段第二段"
    assert result.first_delta_seconds is not None
    assert result.first_delta_seconds <= result.elapsed_seconds


# --- WB-026：重试前丢弃已收增量 ---
def test_wb026_retry_discards_partial_content() -> None:
    first_chunk = drivers.sse_bytes("部分内容", done=False)
    broken = drivers.FakeResponse(
        chunks=[first_chunk, TransportError(TransportError.READ_TIMEOUT)]
    )
    good = drivers.FakeResponse(chunks=[drivers.sse_bytes("完整内容", usage={"prompt_tokens": 2, "completion_tokens": 3})])
    transport = drivers.FakeTransport([broken, good])
    clock = FakeClock()
    seen: list[str] = []

    def on_delta(chunk: str) -> None:
        seen.append(chunk)

    def on_retry(attempt: int, delay: float) -> None:
        seen.clear()  # 消费方丢弃本尝试已收内容

    result = complete_turn(
        MESSAGES, _cfg(), transport, clock, on_delta=on_delta, on_retry=on_retry
    )
    assert result.text == "完整内容"
    assert seen == ["完整内容"]
    assert "部分内容" not in result.text
    assert result.retries == 1
    assert result.status == "retry"
    assert clock.sleep_calls == [1.0]


# --- WB-054：假时钟验证 1s→2s 递增且零真实等待 ---
def test_wb054_backoff_sequence_with_fake_clock() -> None:
    transport = drivers.FakeTransport(
        [
            _status(429, b'{"error":{"message":"rate limited"}}'),
            _status(429, b'{"error":{"message":"rate limited"}}'),
            _status(429, b'{"error":{"message":"rate limited"}}'),
        ]
    )
    clock = FakeClock()
    with pytest.raises(AppError) as exc_info:
        complete_turn(MESSAGES, _cfg(), transport, clock)
    error = exc_info.value
    assert error.exit_code == 6
    assert error.retries == MAX_RETRIES
    assert clock.sleep_calls == [1.0, 2.0]
    assert len(transport.calls) == 3  # 1 次首发 + 2 次重试


# --- WB-025（端到端）：401 不重试 ---
def test_auth_failure_not_retried() -> None:
    transport = drivers.FakeTransport([_status(401, b'{"error":{"message":"bad key"}}')])
    clock = FakeClock()
    with pytest.raises(AppError) as exc_info:
        complete_turn(MESSAGES, _cfg(), transport, clock)
    assert exc_info.value.exit_code == 3
    assert len(transport.calls) == 1
    assert clock.sleep_calls == []


def test_server_error_exhausts_to_8() -> None:
    transport = drivers.FakeTransport(
        [_status(500, b'{"error":{"message":"boom"}}') for _ in range(3)]
    )
    with pytest.raises(AppError) as exc_info:
        complete_turn(MESSAGES, _cfg(), transport, FakeClock())
    assert exc_info.value.exit_code == 8


def test_read_timeout_exhausts_to_9() -> None:
    broken = lambda: drivers.FakeResponse(  # noqa: E731
        chunks=[TransportError(TransportError.READ_TIMEOUT)]
    )
    transport = drivers.FakeTransport([broken() for _ in range(3)])
    with pytest.raises(AppError) as exc_info:
        complete_turn(MESSAGES, _cfg(), transport, FakeClock())
    assert exc_info.value.exit_code == 9


def test_connect_failure_is_4_without_retry() -> None:
    transport = drivers.FakeTransport([TransportError(TransportError.CONNECT)])
    clock = FakeClock()
    with pytest.raises(AppError) as exc_info:
        complete_turn(MESSAGES, _cfg(), transport, clock)
    assert exc_info.value.exit_code == 4
    assert len(transport.calls) == 1
    assert clock.sleep_calls == []


def test_model_error_is_5() -> None:
    transport = drivers.FakeTransport(
        [_status(400, b'{"error":{"message":"Model Not Exist"}}')]
    )
    with pytest.raises(AppError) as exc_info:
        complete_turn(MESSAGES, _cfg(), transport, FakeClock())
    assert exc_info.value.exit_code == 5


def test_other_4xx_is_10() -> None:
    transport = drivers.FakeTransport([_status(422, b'{"error":{"message":"bad"}}')])
    with pytest.raises(AppError) as exc_info:
        complete_turn(MESSAGES, _cfg(), transport, FakeClock())
    assert exc_info.value.exit_code == 10


# --- WB-022：200 但正文不可解析 → AppError(1) ---
def test_unparsable_body_is_internal_error() -> None:
    transport = drivers.FakeTransport(
        [
            drivers.FakeResponse(
                content_type="application/json",
                chunks=[b"<html>not json</html>"],
            )
        ]
    )
    with pytest.raises(AppError) as exc_info:
        complete_turn(MESSAGES, _cfg(), transport, FakeClock())
    assert exc_info.value.exit_code == EXIT_INTERNAL
    assert exc_info.value.category == CATEGORY_INTERNAL


# --- IF-014：SSE 保守判定后回落到整段 JSON ---
def test_sse_sniff_falls_back_to_whole_json() -> None:
    transport = drivers.FakeTransport(
        [
            drivers.FakeResponse(
                content_type="text/plain",
                chunks=[drivers.json_bytes("整段答复", usage={"prompt_tokens": 1, "completion_tokens": 2})],
            )
        ]
    )
    state = StreamModeState()
    notices: list[str] = []
    result = complete_turn(
        MESSAGES, _cfg(), transport, FakeClock(), on_degraded=lambda: notices.append("x"), mode_state=state
    )
    assert result.text == "整段答复"
    assert result.status == "degraded"
    assert notices == ["x"]


# --- WB-059：stream_options 被 4xx 拒绝 → 去参数重发一次（X21） ---
def test_wb059_usage_param_rejection_degrades_without_retry() -> None:
    rejected = _status(
        400,
        b'{"error":{"code":"unknown_parameter","message":"Unknown parameter: stream_options"}}',
    )
    ok = _ok(chunks=[drivers.sse_bytes("答复", usage=None)])
    transport = drivers.FakeTransport([rejected, ok])
    clock = FakeClock()
    result = complete_turn(MESSAGES, _cfg(), transport, clock)
    assert len(transport.calls) == 2
    assert "stream_options" in transport.calls[0]
    assert "stream_options" not in transport.calls[1]
    assert clock.sleep_calls == []  # 不占重试额度
    assert result.retries == 0
    assert result.usage_unavailable is True
    assert result.status == "ok"
    assert result.text == "答复"


def test_wb059_second_failure_returns_to_normal_classification() -> None:
    rejected = _status(
        400, b'{"error":{"message":"Unknown parameter: stream_options"}}'
    )
    still_bad = _status(422, b'{"error":{"message":"still bad"}}')
    transport = drivers.FakeTransport([rejected, still_bad])
    with pytest.raises(AppError) as exc_info:
        complete_turn(MESSAGES, _cfg(), transport, FakeClock())
    assert exc_info.value.exit_code == 10
    assert len(transport.calls) == 2


# --- WB-029：TurnCancelled ---
def test_wb029_interrupt_during_retry_wait() -> None:
    transport = drivers.FakeTransport(
        [
            _status(429, b'{"error":{"message":"rate limited"}}'),
            _ok(),
        ]
    )
    clock = FakeClock()
    clock.interrupt_on_sleep = True
    with pytest.raises(TurnCancelled):
        complete_turn(MESSAGES, _cfg(), transport, clock)
    assert len(transport.calls) == 1


def test_wb029_interrupt_during_request() -> None:
    transport = drivers.FakeTransport([KeyboardInterrupt()])
    with pytest.raises(TurnCancelled):
        complete_turn(MESSAGES, _cfg(), transport, FakeClock())


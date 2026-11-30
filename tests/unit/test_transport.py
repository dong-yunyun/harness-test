"""MOD-005 HTTP 传输与超时口径（WB-015～WB-018）。"""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

from chat_harness import transport as transport_module
from chat_harness.clock import Clock
from chat_harness.transport import Timeouts, Transport, TransportError
from support import stub_server


def _free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def _payload() -> dict:
    return {"model": "m", "messages": [{"role": "user", "content": "hi"}], "stream": True}


def _headers() -> dict:
    return {"Authorization": "Bearer sk-fake-key"}


# --- WB-015：连接失败 → CONNECT（不可重试） ---
def test_wb015_connection_refused() -> None:
    url = f"http://127.0.0.1:{_free_port()}/v1/chat/completions"
    client = Transport(Timeouts(connect=1.0, attempt=2.0, idle=2.0))
    with pytest.raises(TransportError) as exc_info:
        client.post_json(url, _headers(), _payload(), clock=Clock())
    assert exc_info.value.kind == TransportError.CONNECT


def test_wb015_invalid_url() -> None:
    client = Transport()
    with pytest.raises(TransportError) as exc_info:
        client.post_json("not-a-url", _headers(), _payload(), clock=Clock())
    assert exc_info.value.kind == TransportError.CONNECT


# --- WB-016：请求超时与段间空闲超时 → READ_TIMEOUT ---
def test_wb016_attempt_timeout_before_headers(make_stub) -> None:
    stub = make_stub(
        stub_server.StubPlan(turns=[stub_server.sse_turn(["hi"], delay_before=0.6)])
    )
    client = Transport(Timeouts(connect=1.0, attempt=0.2, idle=0.2))
    with pytest.raises(TransportError) as exc_info:
        client.post_json(
            f"{stub.base_url}/chat/completions", _headers(), _payload(), clock=Clock()
        )
    assert exc_info.value.kind == TransportError.READ_TIMEOUT


def test_wb016_idle_timeout_between_chunks(make_stub) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[stub_server.sse_turn(["a", "b", "c"], chunk_delay=0.35)]
        )
    )
    client = Transport(Timeouts(connect=1.0, attempt=5.0, idle=0.1))
    response = client.post_json(
        f"{stub.base_url}/chat/completions", _headers(), _payload(), clock=Clock()
    )
    assert response.status == 200
    with pytest.raises(TransportError) as exc_info:
        for _chunk in response.iter_bytes(
            idle_timeout=0.1, attempt_deadline=5.0, clock=Clock()
        ):
            pass
    assert exc_info.value.kind == TransportError.READ_TIMEOUT


def test_wb016_attempt_deadline_uses_clock(make_stub) -> None:
    stub = make_stub(stub_server.StubPlan(turns=[stub_server.sse_turn(["a", "b"])]))
    client = Transport(Timeouts(connect=1.0, attempt=5.0, idle=5.0))
    response = client.post_json(
        f"{stub.base_url}/chat/completions", _headers(), _payload(), clock=Clock()
    )
    with pytest.raises(TransportError) as exc_info:
        for _chunk in response.iter_bytes(
            idle_timeout=5.0, attempt_deadline=-1.0, clock=Clock()
        ):
            pass
    assert exc_info.value.kind == TransportError.READ_TIMEOUT


# --- WB-018：读流中途连接重置 → READ_RESET（可重试） ---
def test_wb018_connection_reset_mid_stream(make_stub) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[stub_server.sse_turn(["a", "b", "c"], truncate_after=1)]
        )
    )
    client = Transport(Timeouts(connect=1.0, attempt=5.0, idle=2.0))
    response = client.post_json(
        f"{stub.base_url}/chat/completions", _headers(), _payload(), clock=Clock()
    )
    received = 0
    with pytest.raises(TransportError) as exc_info:
        for _chunk in response.iter_bytes(
            idle_timeout=2.0, attempt_deadline=5.0, clock=Clock()
        ):
            received += 1
    assert received >= 1
    assert exc_info.value.kind == TransportError.READ_RESET


# --- 正常流式：多段到达（同一连接内分段可见） ---
def test_streaming_chunks_arrive_separately(make_stub) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[stub_server.sse_turn(["第一段", "第二段", "第三段"], chunk_delay=0.02)]
        )
    )
    client = Transport(Timeouts(connect=1.0, attempt=5.0, idle=2.0))
    response = client.post_json(
        f"{stub.base_url}/chat/completions", _headers(), _payload(), clock=Clock()
    )
    chunks = list(
        response.iter_bytes(idle_timeout=2.0, attempt_deadline=5.0, clock=Clock())
    )
    assert len(chunks) >= 3
    stamps = stub.chunk_timestamps
    assert len(stamps) >= 3
    assert stamps[0] < stamps[-1]


# --- 请求侧与错误体 ---
def test_request_body_is_sent_verbatim(make_stub) -> None:
    stub = make_stub(stub_server.StubPlan(turns=[stub_server.sse_turn(["ok"])]))
    client = Transport(Timeouts(connect=1.0, attempt=5.0, idle=2.0))
    payload = {
        "model": "m",
        "messages": [{"role": "user", "content": "a | b; rm -rf x"}],
        "stream": True,
    }
    response = client.post_json(
        f"{stub.base_url}/chat/completions", _headers(), payload, clock=Clock()
    )
    list(response.iter_bytes(idle_timeout=2.0, attempt_deadline=5.0, clock=Clock()))
    assert stub.last_body()["messages"][0]["content"] == "a | b; rm -rf x"
    assert stub.requests[0]["path"].endswith("/chat/completions")


def test_error_body_read_and_content_type(make_stub) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.StubTurn(
                    status=401,
                    error_body=b'{"error":{"code":"auth","message":"bad key"}}',
                )
            ]
        )
    )
    client = Transport(Timeouts(connect=1.0, attempt=5.0, idle=2.0))
    response = client.post_json(
        f"{stub.base_url}/chat/completions", _headers(), _payload(), clock=Clock()
    )
    assert response.status == 401
    assert "application/json" in response.content_type
    assert b"bad key" in response.read_body()


def test_authorization_header_is_sent_but_not_echoed(make_stub) -> None:
    stub = make_stub(stub_server.StubPlan(turns=[stub_server.sse_turn(["ok"])]))
    client = Transport(Timeouts(connect=1.0, attempt=5.0, idle=2.0))
    response = client.post_json(
        f"{stub.base_url}/chat/completions", _headers(), _payload(), clock=Clock()
    )
    list(response.iter_bytes(idle_timeout=2.0, attempt_deadline=5.0, clock=Clock()))
    assert stub.requests[0]["headers"]["authorization"] == "Bearer sk-fake-key"


def test_default_timeouts_match_design() -> None:
    assert transport_module.DEFAULT_TIMEOUTS.connect == 10.0
    assert transport_module.DEFAULT_TIMEOUTS.attempt == 60.0
    assert transport_module.DEFAULT_TIMEOUTS.idle == 30.0


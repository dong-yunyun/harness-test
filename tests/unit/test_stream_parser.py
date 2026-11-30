"""MOD-006 响应形态判定与解析（WB-017、WB-019～WB-023）。"""

from __future__ import annotations

import json

import pytest

from chat_harness.stream_parser import (
    Delta,
    Done,
    Finish,
    Mode,
    ParseError,
    Usage,
    detect_mode,
    extract_usage,
    parse_sse,
    parse_whole_json,
)


def _delta_frame(text: str) -> bytes:
    obj = {"choices": [{"index": 0, "delta": {"content": text}}]}
    return b"data: " + json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n\n"


def _usage_frame(prompt: int, completion: int) -> bytes:
    obj = {"choices": [], "usage": {"prompt_tokens": prompt, "completion_tokens": completion}}
    return b"data: " + json.dumps(obj).encode("utf-8") + b"\n\n"


DONE_FRAME = b"data: [DONE]\n\n"


# --- WB-017：模式判定 ---
def test_wb017_detect_by_content_type() -> None:
    assert detect_mode("text/event-stream; charset=utf-8", b"") is Mode.SSE
    assert detect_mode("application/json", b"") is Mode.JSON


def test_wb017_detect_without_content_type() -> None:
    assert detect_mode("", b'data: {"a":1}\n') is Mode.SSE
    assert detect_mode("", b'{"choices": []}') is Mode.JSON
    # 无法判定时保守按 SSE 尝试
    assert detect_mode("text/plain", b"???") is Mode.SSE


# --- WB-019：多事件、[DONE] 终止、usage 末帧 ---
def test_wb019_deltas_in_order_and_done() -> None:
    chunks = [_delta_frame("你"), _delta_frame("好"), DONE_FRAME]
    events = list(parse_sse(chunks))
    deltas = [event.text for event in events if isinstance(event, Delta)]
    assert deltas == ["你", "好"]
    assert isinstance(events[-1], Done)


def test_wb019_usage_frame_extracted() -> None:
    chunks = [_delta_frame("hi"), _usage_frame(3, 4), DONE_FRAME]
    events = list(parse_sse(chunks))
    usages = [event for event in events if isinstance(event, Usage)]
    assert usages == [Usage(3, 4)]


def test_wb019_finish_reason_event() -> None:
    frame = b'data: {"choices": [{"delta": {}, "finish_reason": "stop"}]}\n\n'
    events = list(parse_sse([frame, DONE_FRAME]))
    assert any(isinstance(event, Finish) and event.reason == "stop" for event in events)


def test_wb019_stops_after_done() -> None:
    events = list(parse_sse([_delta_frame("a"), DONE_FRAME, _delta_frame("b")]))
    assert [e.text for e in events if isinstance(e, Delta)] == ["a"]


# --- WB-020：JSON 被 chunk 边界切断 ---
def test_wb020_byte_by_byte_reassembly() -> None:
    stream = _delta_frame("跨块") + _usage_frame(1, 2) + DONE_FRAME
    chunks = [stream[i : i + 1] for i in range(len(stream))]
    events = list(parse_sse(chunks))
    assert [e.text for e in events if isinstance(e, Delta)] == ["跨块"]
    assert any(isinstance(e, Usage) for e in events)
    assert isinstance(events[-1], Done)


def test_wb020_no_duplicate_or_missing_deltas() -> None:
    stream = _delta_frame("A") + _delta_frame("B") + DONE_FRAME
    for size in (1, 2, 3, 7, 13):
        chunks = [stream[i : i + size] for i in range(0, len(stream), size)]
        deltas = [e.text for e in parse_sse(chunks) if isinstance(e, Delta)]
        assert deltas == ["A", "B"]


# --- WB-021：\r\n / \n、空行分隔、注释行 ---
def test_wb021_crlf_and_comments() -> None:
    stream = (
        b": keep-alive\r\n\r\n"
        b'data: {"choices":[{"delta":{"content":"x"}}]}\r\n\r\n'
        b"\r\n"
        b"data: [DONE]\r\n\r\n"
    )
    events = list(parse_sse([stream]))
    assert [e.text for e in events if isinstance(e, Delta)] == ["x"]
    assert isinstance(events[-1], Done)


def test_wb021_multiple_events_in_one_chunk() -> None:
    stream = _delta_frame("1") + _delta_frame("2") + DONE_FRAME
    events = list(parse_sse([stream]))
    assert [e.text for e in events if isinstance(e, Delta)] == ["1", "2"]


# --- WB-022：非 JSON 的 data 行跳过；整段正文非法 → ParseError ---
def test_wb022_garbage_frames_are_skipped() -> None:
    chunks = [b"data: not-json\n\n", _delta_frame("ok"), DONE_FRAME]
    events = list(parse_sse(chunks))
    assert [e.text for e in events if isinstance(e, Delta)] == ["ok"]


def test_wb022_non_data_lines_ignored() -> None:
    chunks = [b"event: ping\n\n", b"random line\n\n", DONE_FRAME]
    assert [e for e in parse_sse(chunks) if isinstance(e, Delta)] == []


def test_wb022_invalid_whole_json_raises() -> None:
    with pytest.raises(ParseError):
        parse_whole_json(b"<html>not json</html>")


def test_wb022_empty_body_raises() -> None:
    with pytest.raises(ParseError):
        parse_whole_json(b"")


# --- WB-023：usage 缺失 / 字段缺失 / 非数字 ---
def test_wb023_usage_variants() -> None:
    assert extract_usage({"usage": {"prompt_tokens": 1, "completion_tokens": 2}}) == Usage(1, 2)
    assert extract_usage({}) is None
    assert extract_usage({"usage": None}) is None
    assert extract_usage({"usage": {"prompt_tokens": 1}}) is None
    assert extract_usage({"usage": {"prompt_tokens": "1", "completion_tokens": 2}}) is None
    assert extract_usage({"usage": {"prompt_tokens": True, "completion_tokens": 2}}) is None
    assert extract_usage("not-a-dict") is None


# --- 整段 JSON ---
def test_whole_json_success() -> None:
    body = json.dumps(
        {
            "choices": [{"message": {"role": "assistant", "content": "整段回复"}}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 6},
        }
    ).encode("utf-8")
    block = parse_whole_json(body)
    assert block.text == "整段回复"
    assert block.usage == Usage(5, 6)


def test_whole_json_delta_form() -> None:
    body = b'{"choices": [{"delta": {"content": "d"}}]}'
    assert parse_whole_json(body).text == "d"


def test_whole_json_requires_content() -> None:
    with pytest.raises(ParseError):
        parse_whole_json(b'{"choices": []}')


def test_whole_json_non_object() -> None:
    with pytest.raises(ParseError):
        parse_whole_json(b"[1, 2, 3]")

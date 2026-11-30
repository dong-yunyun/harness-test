"""响应形态判定与解析（MOD-006）。

- `detect_mode`：按 Content-Type 判定 SSE / 整段 JSON；无法判定时保守按 SSE 尝试，
  首个非 `data:` 块再回落到整段 JSON（IF-014）。
- `parse_sse`：跨字节块重组（`\\r\\n` 与 `\\n`、空行分隔、`:` 注释行）、`[DONE]` 终止、
  usage 末帧、非 JSON 的 data 行跳过（WB-019～WB-022）。
- `parse_whole_json`：整段响应解析。

解析失败统一抛 `ParseError`，由 MOD-007 归为 `AppError(1)`（不新增类目）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Iterator


class Mode(str, Enum):
    SSE = "sse"
    JSON = "json"


class ParseError(Exception):
    """200 但响应内容不可解析。"""


@dataclass(frozen=True)
class Delta:
    text: str


@dataclass(frozen=True)
class Usage:
    prompt: int
    completion: int


@dataclass(frozen=True)
class Finish:
    reason: str | None = None


@dataclass(frozen=True)
class Done:
    """流结束标记（对应 `data: [DONE]`）。"""


StreamEvent = Delta | Usage | Finish | Done


@dataclass(frozen=True)
class WholeBlock:
    text: str
    usage: Usage | None


def detect_mode(content_type: str, first_chunk: bytes) -> Mode:
    content_type = (content_type or "").lower()
    if "text/event-stream" in content_type:
        return Mode.SSE
    if "application/json" in content_type:
        return Mode.JSON
    sniff = (first_chunk or b"").lstrip()
    if sniff.startswith(b"{") or sniff.startswith(b"["):
        return Mode.JSON
    # 无法判定时按 SSE 尝试；若一个 data 事件都取不到，上层会回落整段 JSON。
    return Mode.SSE


def _iter_lines(chunks: Iterable[bytes]) -> Iterator[bytes]:
    buffer = b""
    for chunk in chunks:
        if not chunk:
            continue
        buffer += chunk
        while True:
            index = buffer.find(b"\n")
            if index < 0:
                break
            line, buffer = buffer[:index], buffer[index + 1 :]
            yield line.rstrip(b"\r")
    if buffer.strip():
        yield buffer.rstrip(b"\r")


def _decode(payload: bytes) -> str:
    return payload.decode("utf-8", "replace")


def _events_from_data(payload: bytes) -> list[StreamEvent]:
    text = _decode(payload).strip()
    if not text:
        return []
    if text == "[DONE]":
        return [Done()]
    try:
        obj = json.loads(text)
    except ValueError:
        # 非 JSON 的 data 行跳过，不崩溃（WB-022）
        return []
    if not isinstance(obj, dict):
        return []
    events: list[StreamEvent] = []
    usage = extract_usage(obj)
    if usage is not None:
        events.append(usage)
    choices = obj.get("choices")
    if isinstance(choices, list):
        for choice in choices:
            if not isinstance(choice, dict):
                continue
            delta = choice.get("delta")
            if isinstance(delta, dict):
                content = delta.get("content")
                if isinstance(content, str) and content:
                    events.append(Delta(content))
            message = choice.get("message")
            if isinstance(message, dict):
                content = message.get("content")
                if isinstance(content, str) and content:
                    events.append(Delta(content))
            finish_reason = choice.get("finish_reason")
            if finish_reason:
                events.append(Finish(str(finish_reason)))
    return events


def extract_usage(obj: object) -> Usage | None:
    """从解析后对象提取用量；缺失/为空/非数字返回 None（WB-023）。"""
    if not isinstance(obj, dict):
        return None
    usage = obj.get("usage")
    if not isinstance(usage, dict):
        return None
    prompt = usage.get("prompt_tokens")
    completion = usage.get("completion_tokens")
    if not isinstance(prompt, int) or isinstance(prompt, bool):
        return None
    if not isinstance(completion, int) or isinstance(completion, bool):
        return None
    return Usage(prompt=prompt, completion=completion)


def parse_sse(chunks: Iterable[bytes]) -> Iterator[StreamEvent]:
    """逐事件产出；`[DONE]` 之后不再产出。"""
    done = False
    for line in _iter_lines(chunks):
        if done:
            return
        if not line:
            continue
        if line.startswith(b":"):
            continue
        if not line.startswith(b"data:"):
            continue
        payload = line[5:]
        if payload.startswith(b" "):
            payload = payload[1:]
        for event in _events_from_data(payload):
            yield event
            if isinstance(event, Done):
                done = True
                return


def parse_whole_json(body: bytes) -> WholeBlock:
    if not body or not body.strip():
        raise ParseError("响应体为空")
    try:
        obj = json.loads(_decode(body))
    except ValueError as exc:
        raise ParseError(f"响应体不是合法 JSON：{exc}") from exc
    if not isinstance(obj, dict):
        raise ParseError("响应体不是 JSON 对象")
    text = ""
    choices = obj.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            message = first.get("message")
            if isinstance(message, dict) and isinstance(message.get("content"), str):
                text = message["content"]
            else:
                delta = first.get("delta")
                if isinstance(delta, dict) and isinstance(delta.get("content"), str):
                    text = delta["content"]
    if not text:
        # 允许顶层 content 的极简形态
        if isinstance(obj.get("content"), str):
            text = obj["content"]
    if not text:
        raise ParseError("响应体缺少可显示的回复正文")
    return WholeBlock(text=text, usage=extract_usage(obj))

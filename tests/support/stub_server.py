"""本地桩服务（MOD-017 测试资产，非产品功能）。

离线驱动功能测试与 NFR 测试：可注入状态码、延迟、SSE 段数与段间延迟、usage 有无、
错误体、截断（模拟连接重置）；并记录收到的请求体与每段到达时间戳。
"""

from __future__ import annotations

import json
import socket
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

DEFAULT_USAGE: dict[str, int] = {"prompt_tokens": 11, "completion_tokens": 7}


class _Omit:
    """哨兵：显式表示"不带该字段"。"""

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return "OMIT"


OMIT = _Omit()


@dataclass
class StubTurn:
    """一次响应的剧本。"""

    status: int = 200
    #: SSE 增量文本列表；为 None 时走整段 JSON 形态
    sse_chunks: list[str] | None = None
    #: 整段 JSON 的回复正文（sse_chunks 为 None 时使用）
    json_text: str = "整段回复"
    #: usage 字典；OMIT 表示不带 usage 字段，None 表示 usage 为 null
    usage: Any = field(default_factory=lambda: dict(DEFAULT_USAGE))
    content_type: str | None = None
    error_body: bytes | None = None
    delay_before: float = 0.0
    chunk_delay: float = 0.0
    #: 发送 N 段后直接断开（不写 chunked 终止符）→ 客户端看到连接重置/提前中断
    truncate_after: int | None = None
    #: 每段再切成多少字节一次写出（制造跨块边界）
    split_every: int | None = None
    extra_headers: dict[str, str] = field(default_factory=dict)

    def content_type_for(self) -> str:
        if self.content_type is not None:
            return self.content_type
        if self.sse_chunks is None:
            return "application/json; charset=utf-8"
        return "text/event-stream; charset=utf-8"


@dataclass
class StubPlan:
    """剧本序列。

    `repeat_last` 决定剧本用尽后的行为，两个分支**语义不同**：
    - `True`：继续重复最后一项（用于"无限轮次"的常规会话）；
    - `False`：视为用例剧本不足，直接报错（避免用例静默依赖"重复最后一项"而掩盖剧本缺陷）。
    """

    turns: list[StubTurn] = field(default_factory=list)
    repeat_last: bool = False

    def turn_at(self, index: int) -> StubTurn:
        if not self.turns:
            return StubTurn()
        if 0 <= index < len(self.turns):
            return self.turns[index]
        if self.repeat_last:
            return self.turns[-1]
        raise RuntimeError(
            f"桩剧本已用尽：第 {index + 1} 次请求，但只提供了 {len(self.turns)} 个回合，"
            "且 repeat_last=False（请补足剧本或显式允许重复最后一项）"
        )


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    # --- 静音日志 ---
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def do_POST(self) -> None:  # noqa: N802 - http.server 约定
        server: "_StubServer" = self.server  # type: ignore[assignment]
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            body = {"__raw__": raw.decode("utf-8", "replace")}
        with server.lock:
            index = len(server.requests)
            server.requests.append(
                {
                    "path": self.path,
                    "body": body,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "timestamp": time.monotonic(),
                }
            )
            turn = server.plan.turn_at(index)
        try:
            self._respond(turn, server)
        except (BrokenPipeError, ConnectionResetError, socket.error):
            pass

    # --- 响应 ---
    def _respond(self, turn: StubTurn, server: "_StubServer") -> None:
        if turn.delay_before:
            time.sleep(turn.delay_before)
        if turn.sse_chunks is None:
            self._respond_json(turn)
        else:
            self._respond_sse(turn, server)

    def _respond_json(self, turn: StubTurn) -> None:
        if turn.error_body is not None:
            payload = turn.error_body
        else:
            obj: dict[str, Any] = {
                "id": "stub",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": turn.json_text},
                        "finish_reason": "stop",
                    }
                ],
            }
            if turn.usage is not OMIT:
                obj["usage"] = turn.usage
            payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(turn.status)
        self.send_header("Content-Type", turn.content_type_for())
        self.send_header("Content-Length", str(len(payload)))
        for name, value in turn.extra_headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(payload)
        self.wfile.flush()

    def _sse_frames(self, turn: StubTurn) -> list[bytes]:
        frames: list[bytes] = []
        for text in turn.sse_chunks or []:
            obj = {"choices": [{"index": 0, "delta": {"content": text}}]}
            frames.append(b"data: " + json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n\n")
        if turn.usage is not OMIT:
            usage_obj: dict[str, Any] = {"choices": [], "usage": turn.usage}
            frames.append(
                b"data: " + json.dumps(usage_obj, ensure_ascii=False).encode("utf-8") + b"\n\n"
            )
        frames.append(b"data: [DONE]\n\n")
        return frames

    def _respond_sse(self, turn: StubTurn, server: "_StubServer") -> None:
        self.send_response(turn.status)
        self.send_header("Content-Type", turn.content_type_for())
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Cache-Control", "no-cache")
        for name, value in turn.extra_headers.items():
            self.send_header(name, value)
        self.end_headers()

        frames = self._sse_frames(turn)
        sent = 0
        for frame in frames:
            pieces = [frame]
            if turn.split_every:
                size = max(1, int(turn.split_every))
                pieces = [frame[i : i + size] for i in range(0, len(frame), size)]
            for piece in pieces:
                self._write_chunk(piece)
                with server.lock:
                    server.chunk_timestamps.append(time.monotonic())
                sent += 1
                if turn.chunk_delay:
                    time.sleep(turn.chunk_delay)
                if turn.truncate_after is not None and sent >= turn.truncate_after:
                    # 不发终止符直接断开 → 客户端读到提前中断
                    self.close_connection = True
                    try:
                        self.connection.close()
                    except OSError:  # pragma: no cover
                        pass
                    return
        self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()

    def _write_chunk(self, data: bytes) -> None:
        header = f"{len(data):x}\r\n".encode("ascii")
        self.wfile.write(header + data + b"\r\n")
        self.wfile.flush()


class _StubServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], plan: StubPlan) -> None:
        super().__init__(address, _Handler)
        self.plan = plan
        self.lock = threading.Lock()
        self.requests: list[dict[str, Any]] = []
        self.chunk_timestamps: list[float] = []

    def handle_error(self, request: Any, client_address: Any) -> None:
        """客户端提前断开（超时/截断用例）属于预期行为，不打印堆栈。"""
        return


class StubHandle:
    """桩句柄：真实本地端口 + 请求/时间戳记录。"""

    def __init__(self, server: _StubServer, thread: threading.Thread) -> None:
        self._server = server
        self._thread = thread
        host, port = server.server_address[:2]
        self.base_url = f"http://{host}:{port}/v1"
        self.port = port

    @property
    def requests(self) -> list[dict[str, Any]]:
        return self._server.requests

    @property
    def chunk_timestamps(self) -> list[float]:
        return list(self._server.chunk_timestamps)

    @property
    def request_count(self) -> int:
        return len(self._server.requests)

    @property
    def plan(self) -> StubPlan:
        return self._server.plan

    def last_body(self) -> dict[str, Any]:
        return self.requests[-1]["body"]

    def close(self) -> None:
        try:
            self._server.shutdown()
        except Exception:  # noqa: BLE001 - 关闭失败不影响断言
            pass
        try:
            self._server.server_close()
        except Exception:  # noqa: BLE001
            pass
        self._thread.join(timeout=5)

    def __enter__(self) -> "StubHandle":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


def start(plan: StubPlan | None = None) -> StubHandle:
    server = _StubServer(("127.0.0.1", 0), plan or StubPlan())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return StubHandle(server, thread)


def sse_turn(
    chunks: list[str],
    *,
    usage: Any = None,
    **kwargs: Any,
) -> StubTurn:
    """便捷构造：SSE 成功回合（默认携带 usage）。"""
    if usage is None:
        usage = dict(DEFAULT_USAGE)
    return StubTurn(sse_chunks=list(chunks), usage=usage, **kwargs)

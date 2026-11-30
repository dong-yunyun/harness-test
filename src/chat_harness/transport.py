"""HTTP 传输（MOD-005）。

只做网络：连接超时 10s、单次尝试 60s、段间空闲 30s；把传输层失败归一为
`TransportError(kind = CONNECT | READ_TIMEOUT | READ_RESET)`，不做错误类目判定
（那是 MOD-004 的唯一职责）、不打印、不落盘。

超时口径（设计 §6.5）：连接 10s（失败不重试）；单次尝试 60s（按尝试计时，非累计）；
段间空闲 30s（超过视为该次尝试超时，可重试）。判定使用 `clock.monotonic()` 差值，
避免系统时钟回拨。
"""

from __future__ import annotations

import http.client
import json
import socket
from dataclasses import dataclass
from typing import Iterator, Mapping
from urllib.parse import urlsplit

from .clock import Clock

CHUNK_SIZE = 8192
#: 错误体最多读取多少字节（只取摘要，不回显全文）
MAX_ERROR_BODY = 64 * 1024


@dataclass(frozen=True)
class Timeouts:
    """三个超时值；测试可注入更小值（产品不提供运行期覆盖）。"""

    connect: float = 10.0
    attempt: float = 60.0
    idle: float = 30.0


DEFAULT_TIMEOUTS = Timeouts()


class TransportError(Exception):
    """传输层失败。`kind` ∈ {CONNECT, READ_TIMEOUT, READ_RESET}。"""

    CONNECT = "CONNECT"
    READ_TIMEOUT = "READ_TIMEOUT"
    READ_RESET = "READ_RESET"

    def __init__(self, kind: str, message: str = "") -> None:
        self.kind = kind
        self.message = message
        super().__init__(f"{kind}: {message}" if message else kind)


class HttpResponse:
    """一次响应：状态码、响应头、字节块迭代器。"""

    def __init__(
        self,
        conn: http.client.HTTPConnection,
        resp: http.client.HTTPResponse,
        timeouts: Timeouts,
    ) -> None:
        self._conn = conn
        self._resp = resp
        self._timeouts = timeouts
        self.status = int(resp.status)
        self.headers = {name.lower(): value for name, value in resp.getheaders()}
        self.content_type = self.headers.get("content-type", "")
        self._closed = False

    # --- 错误体（非 2xx 时使用；只取摘要） ---
    def read_body(self, limit: int = MAX_ERROR_BODY) -> bytes:
        try:
            data = self._resp.read(limit)
        except socket.timeout as exc:  # noqa: UP041 - 与 py3.10 兼容
            self.close()
            raise TransportError(TransportError.READ_TIMEOUT, "读取响应体超时") from exc
        except (OSError, http.client.HTTPException) as exc:
            self.close()
            raise TransportError(TransportError.READ_RESET, str(exc)) from exc
        self.close()
        return data if data is not None else b""

    # --- 字节块迭代 ---
    def iter_bytes(
        self,
        *,
        idle_timeout: float,
        attempt_deadline: float,
        clock: Clock,
    ) -> Iterator[bytes]:
        start = clock.monotonic()
        sock = getattr(self._conn, "sock", None)
        # `read1` 只做一次底层读、不在缓冲区里凑满 amt，才能观察到"分段到达"；
        # 极少数无 read1 的实现退回 read（仍可解析，只是粒度可能变粗）。
        reader = getattr(self._resp, "read1", None)
        read = reader if callable(reader) else self._resp.read
        try:
            while True:
                if clock.monotonic() - start > attempt_deadline:
                    raise TransportError(
                        TransportError.READ_TIMEOUT, "超过单次尝试截止时间"
                    )
                try:
                    if sock is not None:
                        sock.settimeout(idle_timeout)
                    chunk = read(CHUNK_SIZE)
                except socket.timeout as exc:  # noqa: UP041
                    raise TransportError(
                        TransportError.READ_TIMEOUT, "段间空闲超时"
                    ) from exc
                except http.client.IncompleteRead as exc:
                    raise TransportError(
                        TransportError.READ_RESET, "连接被提前中断"
                    ) from exc
                except (OSError, http.client.HTTPException) as exc:
                    raise TransportError(TransportError.READ_RESET, str(exc)) from exc
                if not chunk:
                    return
                yield chunk
        finally:
            self.close()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._resp.close()
        except Exception:  # pragma: no cover - 关闭失败不影响主流程
            pass
        try:
            self._conn.close()
        except Exception:  # pragma: no cover
            pass


class Transport:
    """`POST {url}` JSON 传输；Authorization 头只在内存，不打印不落盘。"""

    def __init__(self, timeouts: Timeouts | None = None) -> None:
        self.timeouts = timeouts or DEFAULT_TIMEOUTS

    def post_json(
        self,
        url: str,
        headers: Mapping[str, str],
        payload: dict,
        *,
        clock: Clock,
    ) -> HttpResponse:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise TransportError(TransportError.CONNECT, "服务地址不可用")
        path = parts.path or "/"
        if parts.query:
            path = f"{path}?{parts.query}"

        connection_class = (
            http.client.HTTPSConnection
            if parts.scheme == "https"
            else http.client.HTTPConnection
        )
        conn = connection_class(parts.hostname, parts.port, timeout=self.timeouts.connect)
        try:
            conn.connect()
        except socket.timeout as exc:  # noqa: UP041
            conn.close()
            raise TransportError(TransportError.CONNECT, "连接超时") from exc
        except OSError as exc:
            conn.close()
            raise TransportError(TransportError.CONNECT, str(exc)) from exc

        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request_headers = {
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "text/event-stream",
            "Content-Length": str(len(body)),
            "User-Agent": "chat-harness/0.1",
        }
        request_headers.update({key: value for key, value in headers.items()})

        try:
            sock = getattr(conn, "sock", None)
            if sock is not None:
                sock.settimeout(self.timeouts.attempt)
            clock.monotonic()  # 打点：便于上层对齐时间基准
            conn.request("POST", path, body=body, headers=request_headers)
            resp = conn.getresponse()
        except socket.timeout as exc:  # noqa: UP041
            conn.close()
            raise TransportError(TransportError.READ_TIMEOUT, "请求超时") from exc
        except (OSError, http.client.HTTPException) as exc:
            conn.close()
            raise TransportError(TransportError.READ_RESET, str(exc)) from exc

        return HttpResponse(conn, resp, self.timeouts)


#: 进程内默认实例（产品路径使用；测试可注入自建 Transport）
DEFAULT_TRANSPORT = Transport()

"""测试驱动辅助（MOD-017 测试资产，非产品功能）。

- `ScriptedInput`：可脚本化的标准输入（TTY 为真、按序返回行、可注入 EOF / Ctrl+C）。
- `make_config`：构造 `EffectiveConfig`。
- `run_cli` / `run_app`：以注入流与桩驱动端到端流程。
- `read_record`：逐行解析记录文件。
"""

from __future__ import annotations

import io
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Iterator

from chat_harness import app as app_module
from chat_harness import cli as cli_module
from chat_harness.clock import Clock, FakeClock
from chat_harness.config import (
    DEFAULT_RECORD_DIR,
    EffectiveConfig,
    Source,
)


class ScriptedInput:
    """脚本化 stdin：`lines` 中的元素是字符串（自动补换行）、`EOF` 或 `INTERRUPT`。"""

    EOF = object()
    INTERRUPT = object()

    def __init__(self, lines: Iterable[Any] = ()) -> None:
        self._items = list(lines)
        self.index = 0
        self.prompts: list[str] = []

    def isatty(self) -> bool:
        return True

    def readline(self) -> str:
        if self.index >= len(self._items):
            return ""  # EOF
        item = self._items[self.index]
        self.index += 1
        if item is self.EOF:
            return ""
        if item is self.INTERRUPT:
            raise KeyboardInterrupt
        text = str(item)
        return text if text.endswith("\n") else text + "\n"


class TTYStringIO(io.StringIO):
    """既是 StringIO 又声称自己是终端（用于绕过 TTY 守卫）。"""

    def isatty(self) -> bool:  # noqa: D401
        return True


def make_config(
    *,
    api_key: str = "sk-fake-key",
    model: str = "deepseek-flash",
    base_url: str = "http://127.0.0.1:1/v1",
    record_dir: Path | None = None,
    model_source: Source = Source.DEFAULT,
    base_url_source: Source = Source.DEFAULT,
    key_source: Source = Source.ENV,
    config_path: Path | None = None,
) -> EffectiveConfig:
    return EffectiveConfig(
        api_key=api_key,
        key_source=key_source,
        model=model,
        model_source=model_source,
        base_url=base_url,
        base_url_source=base_url_source,
        record_dir=Path(record_dir) if record_dir else DEFAULT_RECORD_DIR,
        config_path=config_path or (Path.home() / ".harness" / "config.json"),
    )


@dataclass
class CliRun:
    code: int
    stdout: str
    stderr: str

    @property
    def out(self) -> str:
        return self.stdout


def run_cli(
    lines: Iterable[Any],
    *,
    transport: object,
    record_dir: Path,
    env: dict[str, str] | None = None,
    clock: Clock | None = None,
    argv: Iterable[str] = (),
    config_path: Path | None = None,
    stdin: Any | None = None,
    replace_hook: Any = None,
    fault: Any = None,
    sessions_dir: Path | None = None,
) -> CliRun:
    """以脚本化输入 + 注入传输 + 临时记录目录跑 `cli.main`。

    `sessions_dir` 缺省由 `record_dir` 派生（`<records 同级>/sessions`），
    保证测试永不写入真实用户目录 `%USERPROFILE%\\.harness`。
    """
    scripted = stdin if stdin is not None else ScriptedInput(lines)
    out = TTYStringIO()
    err = io.StringIO()
    base_record_dir = Path(record_dir)
    dir_for_sessions = (
        Path(sessions_dir)
        if sessions_dir is not None
        else base_record_dir.parent / "sessions"
    )
    code = cli_module.main(
        list(argv),
        stdin=scripted,
        stdout=out,
        stderr=err,
        env=env if env is not None else {"DEEPSEEK_API_KEY": "sk-fake-key"},
        transport=transport,
        clock=clock if clock is not None else Clock(),
        record_dir=base_record_dir,
        config_path=config_path,
        sessions_dir=dir_for_sessions,
        replace_hook=replace_hook,
        fault=fault,
    )
    return CliRun(code=code, stdout=out.getvalue(), stderr=err.getvalue())


def run_app(
    lines: Iterable[Any],
    *,
    deps: app_module.Deps,
) -> CliRun:
    out = TTYStringIO()
    err = io.StringIO()
    io_bundle = app_module.AppIO(
        stdin=ScriptedInput(lines),
        stdout=out,
        stderr=err,
    )
    code = app_module.run(io_bundle, deps)
    return CliRun(code=code, stdout=out.getvalue(), stderr=err.getvalue())


def read_record(path: Path) -> list[dict[str, Any]]:
    """逐行解析记录文件（任意一行不可解析即抛 AssertionError）。"""
    text = Path(path).read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if line.strip()]
    records: list[dict[str, Any]] = []
    for line in lines:
        try:
            records.append(json.loads(line))
        except ValueError as exc:  # pragma: no cover - 失败即测试失败
            raise AssertionError(f"记录行不是合法 JSON：{line!r}（{exc}）") from exc
    return records


def iter_record_lines(path: Path) -> Iterator[str]:
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            yield line


def event_lines(stdout: str) -> list[str]:
    return [line for line in stdout.splitlines() if line.startswith("事件：")]


def event_fields(line: str) -> dict[str, str]:
    """把 `事件：k=v k=v` 解析为字典（值内无空格，值为 "-" 表示缺省）。"""
    payload = line.split("事件：", 1)[1]
    fields: dict[str, str] = {}
    for token in payload.split():
        if "=" in token:
            key, value = token.split("=", 1)
            fields[key] = value
    return fields


def fake_clock(**kwargs: Any) -> FakeClock:
    return FakeClock(**kwargs)


class FakeResponse:
    """假响应：供单测直接注入字节块与状态码（替代真实桩）。"""

    def __init__(
        self,
        *,
        status: int = 200,
        content_type: str = "text/event-stream; charset=utf-8",
        chunks: Iterable[bytes] = (),
        body: bytes = b"",
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status = status
        self.content_type = content_type
        self.chunks = list(chunks)
        self.body = body
        self.headers = headers or {}

    def read_body(self) -> bytes:
        return self.body

    def iter_bytes(self, *, idle_timeout: float, attempt_deadline: float, clock: object) -> Iterator[bytes]:
        for chunk in self.chunks:
            if isinstance(chunk, BaseException):
                raise chunk
            yield chunk


class FakeTransport:
    """假传输：按顺序返回预置响应或抛出预置异常。"""

    def __init__(self, responses: Iterable[Any]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []
        self.urls: list[str] = []

    def post_json(self, url: str, headers: dict, payload: dict, *, clock: object) -> Any:
        self.calls.append(payload)
        self.urls.append(url)
        if not self.responses:
            raise AssertionError("FakeTransport 响应已用尽")
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        if callable(item) and not isinstance(item, FakeResponse):
            return item()
        return item


def sse_bytes(*texts: str, usage: dict | None = None, done: bool = True) -> bytes:
    """构造 SSE 字节流（单块）。"""
    frames = []
    for text in texts:
        obj = {"choices": [{"index": 0, "delta": {"content": text}}]}
        frames.append("data: " + json.dumps(obj, ensure_ascii=False))
    if usage is not None:
        frames.append(
            "data: " + json.dumps({"choices": [], "usage": usage}, ensure_ascii=False)
        )
    if done:
        frames.append("data: [DONE]")
    return ("\n\n".join(frames) + "\n\n").encode("utf-8")


def json_bytes(text: str, usage: dict | None = None) -> bytes:
    obj: dict[str, Any] = {
        "choices": [{"index": 0, "message": {"role": "assistant", "content": text}}]
    }
    if usage is not None:
        obj["usage"] = usage
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")



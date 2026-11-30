"""进程入口与编排（MOD-001）。

`main` 按固定顺序执行：解析参数 → `--help` 直接退出（**不装载配置**）→ 装载并校验配置
→ TTY 守卫 → 记录目录探测与锁提示 → `app.run`。把退出码作为返回值；除
`BaseException` 外不向调用方抛异常。
"""

from __future__ import annotations

import secrets
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence, TextIO

from . import app as app_module
from . import commands, config, lockfile, record, redact, render
from . import transport as transport_module
from .clock import Clock
from .errors import AppError, ConfigError, NonInteractiveError
from .llm_client import StreamModeState
from .session import Session, UsageLedger

HELP_FLAGS = ("--help", "-h")


@dataclass(frozen=True)
class Options:
    help: bool = False
    model: str | None = None
    base_url: str | None = None


def parse_argv(argv: Sequence[str]) -> Options:
    """解析启动参数；未知参数或参数缺值 → `ConfigError`（退出码 2）。"""
    args = list(argv)
    help_flag = False
    model: str | None = None
    base_url: str | None = None
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in HELP_FLAGS:
            help_flag = True
            index += 1
            continue
        if arg == "--model":
            if index + 1 >= len(args):
                raise ConfigError(
                    "启动参数 --model 缺少取值",
                    "运行 harness --help 查看可用参数",
                )
            model = args[index + 1]
            index += 2
            continue
        if arg.startswith("--model="):
            model = arg.split("=", 1)[1]
            index += 1
            continue
        if arg == "--base-url":
            if index + 1 >= len(args):
                raise ConfigError(
                    "启动参数 --base-url 缺少取值",
                    "运行 harness --help 查看可用参数",
                )
            base_url = args[index + 1]
            index += 2
            continue
        if arg.startswith("--base-url="):
            base_url = arg.split("=", 1)[1]
            index += 1
            continue
        raise ConfigError(
            f"未知启动参数：{arg}",
            "运行 harness --help 查看可用参数",
        )
    return Options(help=help_flag, model=model, base_url=base_url)


def check_interactive(stdin: object) -> None:
    """TTY 守卫：非终端输入 → `NonInteractiveError`（退出码 7，不挂起）。"""
    isatty = getattr(stdin, "isatty", None)
    if not callable(isatty) or not bool(isatty()):
        raise NonInteractiveError()


def _configure_utf8(*streams: object) -> None:
    for stream in streams:
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8")
            except Exception:  # noqa: BLE001 - 重配失败不影响主流程
                pass


def _write(stream: TextIO, text: str) -> None:
    stream.write(text + "\n")
    flush = getattr(stream, "flush", None)
    if callable(flush):
        flush()


def _new_session_id(record_dir: Path, clock: Clock) -> str:
    """会话号：`<YYYYMMDD-HHMMSS>-<4位小写十六进制>`，同名已存在时重取。"""
    stamp = clock.now().strftime("%Y%m%d-%H%M%S")
    for _ in range(20):
        candidate = f"{stamp}-{secrets.token_hex(2)}"
        if not (Path(record_dir) / f"session-{candidate}.jsonl").exists():
            return candidate
    return f"{stamp}-{secrets.token_hex(4)}"


def main(
    argv: Sequence[str] | None = None,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    env: Mapping[str, str] | None = None,
    transport: object | None = None,
    clock: Clock | None = None,
    record_dir: Path | None = None,
    config_path: Path | None = None,
    replace_hook: object | None = None,
    fault: object | None = None,
) -> int:
    """进程入口：返回 0～10 的退出码。"""
    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout
    err_stream = stderr if stderr is not None else sys.stderr
    _configure_utf8(out_stream, err_stream)

    # 所有输出面统一经脱敏写入器（MOD-003 唯一出口）
    out = redact.RedactingWriter(out_stream)
    err = redact.RedactingWriter(err_stream)

    clock_obj = clock if clock is not None else Clock()
    env_map = env if env is not None else config.env_snapshot()
    transport_obj = transport if transport is not None else transport_module.DEFAULT_TRANSPORT

    try:
        options = parse_argv(list(sys.argv[1:] if argv is None else argv))
    except AppError as error:
        _write(err, render.error_block(error))
        return error.exit_code

    if options.help:
        _write(out, commands.help_text())
        return 0

    try:
        cfg = config.load_config(options, env_map, config_path)
        config.validate(cfg)
    except AppError as error:
        _write(err, render.error_block(error))
        return error.exit_code

    try:
        check_interactive(in_stream)
    except AppError as error:
        _write(err, render.error_block(error))
        return error.exit_code

    target_dir = Path(record_dir) if record_dir is not None else cfg.record_dir
    session_id = _new_session_id(target_dir, clock_obj)
    record_writer = record.RecordWriter.open(
        target_dir,
        session_id,
        clock_obj,
        replace_hook=replace_hook,  # type: ignore[arg-type]
        fault=fault,  # type: ignore[arg-type]
    )
    lock = lockfile.acquire(record_writer.record_dir, session_id)

    deps = app_module.Deps(
        config=cfg,
        session=Session(),
        ledger=UsageLedger(),
        record=record_writer,
        clock=clock_obj,
        transport=transport_obj,
        mode_state=StreamModeState(),
        lock=lock,
    )
    io = app_module.AppIO(stdin=in_stream, stdout=out, stderr=err)
    try:
        return app_module.run(io, deps)
    finally:
        for stream in (out, err):
            try:
                stream.flush()
            except Exception:  # pragma: no cover
                pass

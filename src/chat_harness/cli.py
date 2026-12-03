"""进程入口与编排（MOD-001）。

`main` 按固定顺序执行：解析参数 → `--help` 直接退出（**不装载配置**）→ 装载并校验配置
→ TTY 守卫 → 记录目录探测与锁提示 → `app.run`。把退出码作为返回值；除
`BaseException` 外不向调用方抛异常。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence, TextIO

from . import app as app_module
from . import commands, config, lockfile, record, redact, render
from . import session_store as store_module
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
    new_session: bool = False


def parse_argv(argv: Sequence[str]) -> Options:
    """解析启动参数；未知参数或参数缺值 → `ConfigError`（退出码 2）。"""
    args = list(argv)
    help_flag = False
    model: str | None = None
    base_url: str | None = None
    new_session = False
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in HELP_FLAGS:
            help_flag = True
            index += 1
            continue
        if arg == "--new-session":
            new_session = True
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
    return Options(
        help=help_flag,
        model=model,
        base_url=base_url,
        new_session=new_session,
    )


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


def _startup_session(
    store: store_module.SessionStore, *, new_session: bool
) -> tuple[store_module.SessionSnapshot, list[str]]:
    """启动恢复：`--new-session` 直接新建；否则读指针恢复，异常回退新建并提示。"""
    notices: list[str] = []
    if new_session:
        outcome = store.new()
        snapshot = outcome.snapshot
        if outcome.kind is store_module.OutcomeKind.WRITE_FAILED:
            notices.append(render.snapshot_degrade_notice())
        notices.append(render.session_line(snapshot, render.SESSION_KIND_SKIPPED))
        return snapshot, notices

    current = store.current()
    if current is not None:
        outcome = store.load(current)
        if outcome.ok and outcome.snapshot is not None:
            notices.append(render.session_line(outcome.snapshot, render.SESSION_KIND_RESTORED))
            return outcome.snapshot, notices
        if outcome.kind is store_module.OutcomeKind.CORRUPT:
            backup = store.quarantine(current)
            notices.append(render.snapshot_corrupt_notice(current, outcome.reason, backup))
        else:
            notices.append(render.stale_pointer_notice(current))

    outcome = store.new()
    snapshot = outcome.snapshot
    if outcome.kind is store_module.OutcomeKind.WRITE_FAILED:
        notices.append(render.snapshot_degrade_notice())
    notices.append(render.session_line(snapshot, render.SESSION_KIND_CREATED))
    return snapshot, notices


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
    sessions_dir: Path | None = None,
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
    sessions_root = (
        Path(sessions_dir)
        if sessions_dir is not None
        else target_dir.parent / config.SESSIONS_DIRNAME
    )
    store = store_module.SessionStore(sessions_root, target_dir, clock_obj)
    snapshot, startup_notices = _startup_session(store, new_session=options.new_session)

    record_writer = record.RecordWriter.open(
        target_dir,
        store_module.record_session_id(snapshot.session_id),
        clock_obj,
        replace_hook=replace_hook,  # type: ignore[arg-type]
        fault=fault,  # type: ignore[arg-type]
    )
    lock = lockfile.acquire(record_writer.record_dir, snapshot.session_id)

    session = Session()
    ledger = UsageLedger()
    store_module.apply(snapshot, session, ledger)

    deps = app_module.Deps(
        config=cfg,
        session=session,
        ledger=ledger,
        record=record_writer,
        clock=clock_obj,
        transport=transport_obj,
        mode_state=StreamModeState(),
        lock=lock,
        store=store,
        snapshot=snapshot,
        startup_notices=tuple(startup_notices),
        # 启动期已提示过降级：运行期不再重复提示（设计 §5.2「提示一次」）
        snapshot_notice_shown=store.degraded,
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

"""交互循环与会话状态机编排（MOD-013）。

状态机（设计 §7.1）：自检 → 就绪 → 请求中（流式输出中 / 重试等待中）→ 就绪；
终态：已退出、自检失败、致命错误退出。

副作用顺序固定：**结算用量 → 追加上下文 → 落盘记录 → 落盘快照 → 打印事件行 → 打印 token 行**。
失败/取消的轮次不追加上下文、不写记录、不产生半条回复。

会话命令（REQ-20261202-001）：`/new`、`/list`、`/switch`、`/delete` 为薄分发；
`_select_session()` 由 `/switch` 与 `/delete` 无参路径共用；命令失败只打印单行提示并继续，
不改变退出码、不产生请求。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TextIO

from . import commands, input_guard, llm_client, render, session_store as store_module
from .clock import Clock
from .config import EffectiveConfig
from .errors import CATEGORY_INTERNAL, EXIT_INTERNAL, AppError
from .input_guard import InputBuffer, Limits, VerdictKind
from .llm_client import ChatResult, StreamModeState, TurnCancelled
from .lockfile import LockHandle
from .record import AssistantMessage, RecordState, RecordWriter
from .session import Message, Session, UsageLedger
from .session_store import OutcomeKind, SessionSnapshot

PROMPT = "> "


@dataclass
class AppIO:
    stdin: TextIO
    stdout: TextIO
    stderr: TextIO


@dataclass
class Deps:
    """注入点集合：配置、会话、记录、时钟、传输、流式状态、输入缓冲、锁、会话存储。"""

    config: EffectiveConfig
    session: Session
    ledger: UsageLedger
    record: RecordWriter
    clock: Clock
    transport: object
    mode_state: StreamModeState = field(default_factory=StreamModeState)
    buffer: InputBuffer = field(default_factory=InputBuffer)
    limits: Limits = input_guard.DEFAULT_LIMITS
    lock: LockHandle | None = None
    store: store_module.SessionStore | None = None
    snapshot: SessionSnapshot | None = None
    startup_notices: tuple[str, ...] = ()
    snapshot_notice_shown: bool = False


@dataclass
class TurnResult:
    status: str
    text: str = ""
    result: ChatResult | None = None


# --- 小工具 ---
def _write(io: AppIO, text: str) -> None:
    io.stdout.write(text)
    io.stdout.flush()


def _writeln(io: AppIO, text: str) -> None:
    _write(io, text + "\n")


def _write_err(io: AppIO, text: str) -> None:
    io.stderr.write(text + "\n")
    io.stderr.flush()


# --- 启动 ---
def _print_startup(io: AppIO, deps: Deps) -> None:
    _writeln(io, render.startup_block(deps.config))
    if deps.record.state is RecordState.DEGRADED_STARTUP:
        _writeln(io, render.degrade_notice(render.DegradeKind.RECORD_STARTUP))
    if deps.lock is not None and deps.lock.hint:
        _writeln(io, deps.lock.hint)
    for notice in deps.startup_notices:
        if notice:
            _writeln(io, notice)
    # 恢复的历史超长：建议 /reset（不静默截断，设计 §4.4）
    restored_chars = deps.session.estimate_chars("")
    if restored_chars > deps.limits.context_chars:
        _writeln(io, render.restored_context_notice(restored_chars, deps.limits.context_chars))


# --- 会话快照（落盘/安装/提示） ---
def _degrade_notice_once(io: AppIO, deps: Deps) -> None:
    if deps.snapshot_notice_shown:
        return
    deps.snapshot_notice_shown = True
    _writeln(io, render.snapshot_degrade_notice())


def _persist(io: AppIO, deps: Deps) -> bool:
    """把当前内存会话落盘；失败一次性提示并返回 False（不中断会话）。"""
    if deps.store is None or deps.snapshot is None:
        return True
    snapshot = store_module.snapshot_of(
        deps.session, deps.ledger, base=deps.snapshot, now=deps.clock.now()
    )
    outcome = deps.store.save(snapshot)
    if outcome.ok:
        deps.snapshot = snapshot
        return True
    _degrade_notice_once(io, deps)
    return False


def _install_snapshot(deps: Deps, snapshot: SessionSnapshot) -> None:
    """把快照装回内存：消息/轮次/台账；并清空输入缓冲与流式降级标记。"""
    store_module.apply(snapshot, deps.session, deps.ledger)
    deps.snapshot = snapshot
    deps.buffer.clear()
    deps.mode_state.degraded = False
    _rebind_record(deps, snapshot)


def _rebind_record(deps: Deps, snapshot: SessionSnapshot) -> None:
    """切换后把 records 写入目标会话对应的 `<id>.jsonl`（记录只写不读，故重建写器）。

    `record.py` 的字段/命名/只写不读契约不变；已降级（本次运行不再记录）时保持降级态。
    """
    writer = deps.record
    if writer is None:  # pragma: no cover - 产品路径必然注入
        return
    record_id = store_module.record_session_id(snapshot.session_id)
    if writer.session_id == record_id:
        return
    degraded = writer.state is not RecordState.WRITABLE
    fresh = RecordWriter.open(writer.record_dir, record_id, deps.clock)
    if degraded:
        fresh.state = RecordState.DEGRADED_STARTUP
    deps.record = fresh


def _set_pointer(io: AppIO, deps: Deps, session_id: str) -> None:
    if deps.store is None:
        return
    outcome = deps.store.set_current(session_id)
    if not outcome.ok:
        _writeln(io, render.pointer_failure_notice())


def _rewrite_lock(deps: Deps, session_id: str) -> None:
    if deps.lock is not None:
        deps.lock.rewrite(session_id)


def _report_resolution_failure(io: AppIO, outcome: store_module.StoreOutcome) -> None:
    """把解析失败的 `StoreOutcome` 渲染成单行提示（命令级失败，不退出）。"""
    key = outcome.next_step or outcome.reason or ""
    if outcome.kind is OutcomeKind.INVALID_ORDINAL:
        try:
            total = int(outcome.next_step or 0)
        except ValueError:
            total = 0
        _writeln(io, render.invalid_ordinal_notice(outcome.reason or key, total))
    elif outcome.kind is OutcomeKind.CORRUPT:
        _writeln(io, render.switch_corrupt_notice(key, outcome.reason))
    elif outcome.kind is OutcomeKind.INVALID_ALIAS:
        _writeln(io, render.invalid_alias_notice(key, outcome.reason))
    else:
        _writeln(io, render.session_not_found_notice(key))


# --- 会话命令 ---
def _handle_new(arg: str, io: AppIO, deps: Deps) -> None:
    if deps.store is None:
        _writeln(io, render.SESSION_STORAGE_UNAVAILABLE_NOTICE)
        return
    # 先校验别名再落盘：非法别名不写盘、不刷新当前会话时间戳、不改变最近使用排序
    if arg:
        ok, reason = store_module.validate_alias(arg)
        if not ok:
            _writeln(io, render.invalid_alias_notice(arg, reason))
            return
    if not _persist(io, deps):
        _writeln(io, render.NEW_BLOCKED_NOTICE)
        return
    outcome = deps.store.new(arg or None)
    if outcome.kind is OutcomeKind.INVALID_ALIAS:  # pragma: no cover - 前置校验已拦截
        _writeln(io, render.invalid_alias_notice(arg, outcome.reason))
        return
    snapshot = outcome.snapshot
    if snapshot is None:  # pragma: no cover - new() 必然返回快照
        return
    if outcome.kind is OutcomeKind.WRITE_FAILED:
        _degrade_notice_once(io, deps)
    _install_snapshot(deps, snapshot)
    _set_pointer(io, deps, snapshot.session_id)
    _rewrite_lock(deps, snapshot.session_id)
    _writeln(io, render.session_line(snapshot, render.SESSION_KIND_CREATED))


def _handle_list(io: AppIO, deps: Deps) -> None:
    if deps.store is None:
        _writeln(io, render.SESSION_STORAGE_UNAVAILABLE_NOTICE)
        return
    snapshots = deps.store.list_sessions()
    current = deps.snapshot.session_id if deps.snapshot is not None else None
    _writeln(io, render.sessions_table(snapshots, current))
    if len(snapshots) > store_module.RECOMMENDED_MAX_SESSIONS:
        _writeln(
            io,
            render.sessions_limit_notice(len(snapshots), store_module.RECOMMENDED_MAX_SESSIONS),
        )


def _switch_to(io: AppIO, deps: Deps, outcome: store_module.StoreOutcome) -> bool:
    """切换固定顺序：①先落盘当前 ②再装回目标 ③更新指针/锁 ④打印切换提示。"""
    if deps.store is None:
        _writeln(io, render.SESSION_STORAGE_UNAVAILABLE_NOTICE)
        return False
    if outcome.kind is not OutcomeKind.OK or outcome.snapshot is None:
        _report_resolution_failure(io, outcome)
        return False
    target = outcome.snapshot
    if not _persist(io, deps):
        _writeln(io, render.SWITCH_BLOCKED_NOTICE)
        return False
    _install_snapshot(deps, target)
    _set_pointer(io, deps, target.session_id)
    _rewrite_lock(deps, target.session_id)
    _writeln(io, render.switch_notice(target))
    return True


def _handle_switch(arg: str, io: AppIO, deps: Deps) -> None:
    if arg:
        if deps.store is None:
            _writeln(io, render.SESSION_STORAGE_UNAVAILABLE_NOTICE)
            return
        _switch_to(io, deps, deps.store.resolve(arg))
        return
    outcome = _select_session(io, deps, purpose="switch")
    if outcome is not None:
        _switch_to(io, deps, outcome)


def _select_session(
    io: AppIO, deps: Deps, *, purpose: str
) -> store_module.StoreOutcome | None:
    """打印编号列表 → 读一行序号或 ID → 返回目标；取消/非法输入返回 None（已提示）。"""
    if deps.store is None:
        _writeln(io, render.SESSION_STORAGE_UNAVAILABLE_NOTICE)
        return None
    current = deps.snapshot.session_id if deps.snapshot is not None else None
    _writeln(io, render.sessions_table(deps.store.list_sessions(), current))
    _writeln(io, render.select_prompt(purpose))
    line = io.stdin.readline()
    key = line.rstrip("\r\n").strip() if line != "" else ""
    if not key:
        _writeln(io, render.select_cancelled(purpose))
        return None
    outcome = deps.store.resolve(key)
    if outcome.kind is not OutcomeKind.OK:
        _report_resolution_failure(io, outcome)
        return None
    return outcome


def _recover_after_delete(io: AppIO, deps: Deps, deleted_id: str) -> None:
    """删掉当前会话后：切到最近使用的其他会话；没有则新建空白会话。"""
    if deps.store is None:  # pragma: no cover - 由调用方保证
        return
    for candidate in deps.store.list_sessions():
        if candidate.session_id == deleted_id:
            continue
        outcome = deps.store.load(candidate.session_id)
        if not outcome.ok or outcome.snapshot is None:
            continue
        _install_snapshot(deps, outcome.snapshot)
        _set_pointer(io, deps, outcome.snapshot.session_id)
        _rewrite_lock(deps, outcome.snapshot.session_id)
        _writeln(io, render.switch_notice(outcome.snapshot))
        return
    created = deps.store.new()
    snapshot = created.snapshot
    if snapshot is None:  # pragma: no cover - new() 必然返回快照
        return
    if created.kind is OutcomeKind.WRITE_FAILED:
        _degrade_notice_once(io, deps)
    _install_snapshot(deps, snapshot)
    _set_pointer(io, deps, snapshot.session_id)
    _rewrite_lock(deps, snapshot.session_id)
    _writeln(io, render.session_line(snapshot, render.SESSION_KIND_CREATED))


def _handle_delete(arg: str, io: AppIO, deps: Deps) -> None:
    if deps.store is None:
        _writeln(io, render.SESSION_STORAGE_UNAVAILABLE_NOTICE)
        return
    if arg:
        outcome = deps.store.resolve(arg)
        if outcome.kind is not OutcomeKind.OK or outcome.snapshot is None:
            _report_resolution_failure(io, outcome)
            return
        selected: store_module.StoreOutcome | None = outcome
    else:
        selected = _select_session(io, deps, purpose="delete")
    if selected is None or selected.snapshot is None:
        return
    target = selected.snapshot
    _writeln(io, render.delete_confirm_prompt(target))
    line = io.stdin.readline()
    if line == "" or line.rstrip("\r\n") != "y":
        _writeln(io, render.delete_cancelled_notice(target))
        return
    # 确认前可能已被其它实例删除：先复核快照仍在，并刷新列表
    if not deps.store.load(target.session_id).ok:
        _writeln(io, render.session_vanished_notice(target))
        _handle_list(io, deps)
        return
    outcome = deps.store.delete(target.session_id)
    if outcome.kind is OutcomeKind.NOT_FOUND:
        _writeln(io, render.session_vanished_notice(target))
        _handle_list(io, deps)
        return
    if outcome.kind is OutcomeKind.WRITE_FAILED:
        _writeln(io, render.delete_failed_notice(target, outcome.reason))
        return
    if outcome.kind is OutcomeKind.PARTIAL_DELETE:
        _writeln(io, render.delete_result(target))
        _writeln(io, render.delete_partial_notice(outcome.reason or ""))
    else:
        _writeln(io, render.delete_result(target))
    current = deps.snapshot.session_id if deps.snapshot is not None else None
    if target.session_id == current:
        _recover_after_delete(io, deps, target.session_id)


# --- 事件行 ---
def _emit_event(
    io: AppIO,
    deps: Deps,
    *,
    status: render.EventStatus,
    elapsed_ms: float,
    result: ChatResult | None = None,
    error: AppError | None = None,
    tokens_in: int = 0,
    tokens_out: int = 0,
) -> None:
    first_delta_ms: int | None = None
    if result is not None and result.first_delta_seconds is not None:
        first_delta_ms = int(round(result.first_delta_seconds * 1000))
    retries = 0
    if error is not None:
        retries = error.retries
    elif result is not None:
        retries = result.retries
    event = render.TurnEvent(
        turn=deps.session.turn_no,
        time=deps.clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
        model=deps.config.model,
        base_url_source=deps.config.base_url_source.value,
        elapsed_ms=int(round(elapsed_ms)),
        first_delta_ms=first_delta_ms,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        status=status,
        error_category=error.error_category if error is not None else None,
        error_hint=error.error_hint if error is not None else None,
        retries=retries,
    )
    _writeln(io, render.event_line(event))


# --- 单轮 ---
def handle_turn(text: str, *, io: AppIO, deps: Deps) -> TurnResult:
    """执行一轮请求；失败时先打印错误轮事件行，再把 `AppError` 上抛给 `run()`。"""
    pending: list[str] = []
    started = deps.clock.monotonic()

    def on_delta(chunk: str) -> None:
        pending.append(chunk)
        _write(io, chunk)

    def on_retry(attempt: int, delay_seconds: float) -> None:
        # 丢弃已收部分内容：显示缓冲与待落盘正文都只在成功尝试内累积
        pending.clear()
        _writeln(io, "")
        _writeln(io, render.retry_notice(attempt, delay_seconds))

    def on_degraded() -> None:
        _writeln(io, render.degrade_notice(render.DegradeKind.STREAM))

    try:
        result = llm_client.complete_turn(
            deps.session.build_messages(text),
            deps.config,
            deps.transport,
            deps.clock,
            on_delta=on_delta,
            on_retry=on_retry,
            on_degraded=on_degraded,
            mode_state=deps.mode_state,
        )
    except TurnCancelled:
        _write(io, "\n")
        _writeln(io, render.cancelled_notice())
        return TurnResult(status="cancelled")
    except AppError as error:
        _write(io, "\n")
        elapsed = deps.clock.monotonic() - started
        _emit_event(
            io,
            deps,
            status=render.EventStatus.ERROR,
            elapsed_ms=elapsed * 1000.0,
            error=error,
        )
        raise
    except Exception as exc:  # noqa: BLE001 - 兜底：退出码 1，已写记录保留
        error = AppError(
            EXIT_INTERNAL,
            CATEGORY_INTERNAL,
            f"未捕获的内部异常（{type(exc).__name__}）",
            "重试一次；若持续发生请反馈问题",
        )
        _write(io, "\n")
        elapsed = deps.clock.monotonic() - started
        _emit_event(
            io,
            deps,
            status=render.EventStatus.ERROR,
            elapsed_ms=elapsed * 1000.0,
            error=error,
        )
        raise error

    _write(io, "\n")
    elapsed = deps.clock.monotonic() - started

    # 1) 结算用量（缺失按 0 且标记不可用）
    prompt_tokens = result.usage.prompt if result.usage is not None else None
    completion_tokens = result.usage.completion if result.usage is not None else None
    delta = deps.ledger.add(prompt_tokens, completion_tokens)

    # 2) 追加上下文（仅整轮成功后）
    deps.session.append_turn(text, result.text, deps.config.model)

    # 3) 落盘记录（仅整轮成功后；失败转降级态，不中断会话）
    outcome = deps.record.record_turn(
        Message("user", text),
        AssistantMessage(
            content=result.text,
            model=deps.config.model,
            tokens_in=delta.prompt,
            tokens_out=delta.completion,
            usage_unavailable=result.usage_unavailable,
        ),
    )
    if outcome.notice:
        _writeln(io, outcome.notice)

    # 4) 落盘会话快照（失败一次性提示、降级不中断）
    _persist(io, deps)

    # 5) 事件行 + 6) token 行
    _emit_event(
        io,
        deps,
        status=render.EventStatus(result.status),
        elapsed_ms=result.elapsed_seconds * 1000.0,
        result=result,
        tokens_in=delta.prompt,
        tokens_out=delta.completion,
    )
    _writeln(
        io,
        render.token_line(delta, deps.ledger.totals(), result.usage_unavailable),
    )
    return TurnResult(status=result.status, text=result.text, result=result)


# --- 会话收尾 ---
def _finish(io: AppIO, deps: Deps) -> int:
    persisted = _persist(io, deps)
    try:
        record_summary = deps.record.finalize()
    except Exception:  # noqa: BLE001 - 收尾失败不得改变退出码
        record_summary = None
    _writeln(
        io,
        render.summary(
            deps.session.completed_turns,
            deps.ledger.totals(),
            deps.ledger.has_unavailable,
            record_summary,
            snapshot=deps.snapshot,
            persisted=persisted,
        ),
    )
    return 0


# --- 主循环 ---
def _dispatch_message(text: str, io: AppIO, deps: Deps) -> None:
    if deps.session.estimate_chars(text) > deps.limits.context_chars:
        _writeln(
            io,
            input_guard.context_notice(
                deps.session.estimate_chars(text), deps.limits.context_chars
            ),
        )
        return
    deps.buffer.clear()
    deps.session.begin_turn()
    _writeln(io, render.turn_banner(deps.config.model))
    handle_turn(text, io=io, deps=deps)


def _dispatch_command(command: commands.Command, io: AppIO, deps: Deps) -> int | None:
    """分发一个控制命令；返回退出码表示终止会话，返回 None 表示继续。"""
    spec = commands.spec_for(command.name)
    if spec is not None and command.arg and not spec.accepts_arg:
        _writeln(io, render.command_arg_notice(spec.name, spec.usage or spec.name))
        return None
    if command.name == "/exit":
        return _finish(io, deps)
    if command.name == "/help":
        _writeln(io, commands.help_text())
        return None
    if command.name == "/reset":
        deps.session.reset()
        _persist(io, deps)
        _writeln(io, render.reset_notice())
        return None
    if command.name == "/new":
        _handle_new(command.arg, io, deps)
        return None
    if command.name == "/list":
        _handle_list(io, deps)
        return None
    if command.name == "/switch":
        _handle_switch(command.arg, io, deps)
        return None
    if command.name == "/delete":
        _handle_delete(command.arg, io, deps)
        return None
    return None


def run(io: AppIO, deps: Deps) -> int:
    """交互主循环；返回进程退出码（不向调用方抛异常，`BaseException` 除外）。"""
    try:
        try:
            _print_startup(io, deps)
        except Exception:  # noqa: BLE001 - 启动打印失败不阻断会话
            pass

        while True:
            _write(io, PROMPT)
            try:
                line = io.stdin.readline()
            except KeyboardInterrupt:
                return _finish(io, deps)
            if line == "":  # EOF（Ctrl+Z / 输入流结束）
                return _finish(io, deps)

            text = line.rstrip("\r\n")
            verdict = input_guard.evaluate(text, deps.buffer, deps.limits)

            if verdict.kind is VerdictKind.COMMAND and verdict.command is not None:
                code = _dispatch_command(verdict.command, io, deps)
                if code is not None:
                    return code
                continue

            if verdict.kind is VerdictKind.MESSAGE:
                _dispatch_message(verdict.text, io, deps)
                continue

            if verdict.kind is VerdictKind.RESUBMIT_BUFFER:
                _writeln(io, verdict.notice or "")
                if len(verdict.text) > deps.limits.input_chars:
                    continue  # 仍超限：再次拒绝、缓冲保持
                _dispatch_message(verdict.text, io, deps)
                continue

            # EMPTY / TOO_LONG / UNDEFINED_COMMAND
            if verdict.notice:
                _writeln(io, verdict.notice)
            continue
    except KeyboardInterrupt:
        return _finish(io, deps)
    except AppError as error:
        _write_err(io, render.error_block(error))
        return error.exit_code
    except Exception as exc:  # noqa: BLE001 - 兜底：退出码 1，已写记录保留
        error = AppError(
            EXIT_INTERNAL,
            CATEGORY_INTERNAL,
            f"未捕获的内部异常（{type(exc).__name__}）",
            "重试一次；若持续发生请反馈问题",
        )
        _write_err(io, render.error_block(error))
        return EXIT_INTERNAL
    finally:
        if deps.lock is not None:
            deps.lock.release()

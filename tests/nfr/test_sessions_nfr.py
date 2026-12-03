"""独立 NFR 验证（测试角色）：REQ-20261202-001 的六类非功能指标。

对应 `test-plan.md` §3 的 NFR-01～NFR-08。全部离线：
- 性能/容量：`time.monotonic()` 计时（5 次取中位数），100 会话 / 500 轮；
- 可用性/可靠性：三种启动异常 100% 可启动、任意时刻强杀后快照完整；
- 安全：快照结构无凭据字段、运行输出无完整密钥（0 处）；
- 兼容性：UTF-8 无 BOM、`newline="\n"`、`indent=2`（由 `TC-019` 提供，此处复核落盘规模）；
- 可维护性：`session_store` 依赖方向不反（静态断言）；
- 可测试性：全部注入点可替换（本文件与功能用例都以隔离目录运行）。

注：设计 §6 给 `session_store.py` 定的行数目标是"≤300 行"，实测 468 行（含文档字符串
与常量表）；该偏差不属 REQ-005 验收标准，按测试计划 §3 记为"观察项"，不在此做硬断言。
"""

from __future__ import annotations

import json
import os
import re
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from chat_harness import render
from chat_harness import session_store as store_module
from chat_harness.clock import FakeClock
from chat_harness.session import Session, UsageLedger
from chat_harness.session_store import SessionStore
from chat_harness.session_store import snapshot_of as build_snapshot
from support import drivers

WALL = datetime(2026, 12, 3, 3, 0, 0, tzinfo=timezone.utc)
USAGE = {"prompt_tokens": 3, "completion_tokens": 4}
ID_PATTERN = re.compile(r"session-\d{8}-\d{6}-[0-9a-f]{4}")
KEY_PATTERN = re.compile(r"(?<![A-Za-z0-9_\-])sk-[A-Za-z0-9_\-]{20,}")
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Interrupted(BaseException):
    """模拟进程在快照替换瞬间被强杀（不被降级逻辑吞掉的 BaseException）。"""


def transport_with(*, count: int = 10) -> drivers.FakeTransport:
    return drivers.FakeTransport(
        [
            drivers.FakeResponse(chunks=[drivers.sse_bytes("回复", usage=USAGE)])
            for _ in range(count)
        ]
    )


def run_harness(base: Path, lines, *, clock: FakeClock | None = None, transport: object | None = None):
    return drivers.run_cli(
        lines,
        transport=transport if transport is not None else transport_with(),
        record_dir=Path(base) / "records",
        clock=clock if clock is not None else FakeClock(wall=WALL),
        config_path=Path(base) / "absent-config.json",
    )


def sessions_root(base: Path) -> Path:
    return Path(base) / "sessions"


def create_sessions(base: Path, count: int) -> tuple[SessionStore, FakeClock]:
    clock = FakeClock(wall=WALL)
    store = SessionStore(sessions_root(base), Path(base) / "records", clock)
    for _ in range(count):
        assert store.new().kind is store_module.OutcomeKind.OK
        clock.advance(1)
    return store, clock


# --- NFR-01 / 性能-容量：100 会话下 /list 与 /switch 解析 ≤100ms ---
def test_nfr01_list_and_switch_under_100ms_at_100_sessions(tmp_path: Path) -> None:
    store, clock = create_sessions(tmp_path, 100)
    listed = store.list_sessions()
    assert len(listed) == 100
    target = listed[len(listed) // 2].session_id

    list_samples: list[float] = []
    switch_samples: list[float] = []
    for _ in range(5):
        started = time.monotonic()
        snapshots = store.list_sessions()
        render.sessions_table(snapshots, snapshots[0].session_id)
        list_samples.append(time.monotonic() - started)
    for _ in range(5):
        started = time.monotonic()
        outcome = store.resolve(target)
        switch_samples.append(time.monotonic() - started)
        assert outcome.kind is store_module.OutcomeKind.OK

    assert len(listed) == 100
    assert statistics.median(list_samples) < 0.1, f"list 中位数={statistics.median(list_samples):.4f}s"
    assert statistics.median(switch_samples) < 0.1, f"switch 中位数={statistics.median(switch_samples):.4f}s"

    # 产品路径在 100 会话规模下同样可用（不触发上限提示）
    run = run_harness(tmp_path, ["/list", "/exit"], clock=clock)
    assert run.code == 0
    assert "会话列表（共 100 个，* 为当前）：" in run.stdout
    assert "会话数较多" not in run.stdout


# --- NFR-02 / 性能-容量：500 轮快照 ≤2MB，且可完整加载 ---
def test_nfr02_snapshot_for_500_turns_stays_under_2mb(tmp_path: Path) -> None:
    clock = FakeClock(wall=WALL)
    store = SessionStore(sessions_root(tmp_path), Path(tmp_path) / "records", clock)
    created = store.new("工作").snapshot
    assert created is not None

    session = Session()
    ledger = UsageLedger()
    for index in range(500):
        session.begin_turn()
        session.append_turn(f"问题{index}：" + "问" * 20, f"回答{index}：" + "答" * 20, "deepseek-flash")
        ledger.add(3, 4)
    saved = store.save(build_snapshot(session, ledger, base=created, now=clock.now()))
    assert saved.kind is store_module.OutcomeKind.OK

    path = store.snapshot_path(created.session_id)
    size = path.stat().st_size
    assert size <= 2 * 1024 * 1024, f"快照体积 {size} 字节超过 2MB"

    loaded = store.load(created.session_id)
    assert loaded.kind is store_module.OutcomeKind.OK and loaded.snapshot is not None
    snapshot = loaded.snapshot
    assert snapshot.completed_turns == 500
    assert len(snapshot.messages) == 1000
    assert (snapshot.in_total, snapshot.out_total) == (1500, 2000)

    # 列表只读元数据，不把全量消息留在内存
    listed = store.list_sessions()
    assert len(listed) == 1 and listed[0].messages == ()


# --- NFR-03 / 性能-容量：会话数超过建议上限只提示、不拒绝 ---
def test_nfr03_session_count_limit_is_only_a_hint(tmp_path: Path) -> None:
    store, clock = create_sessions(tmp_path, store_module.RECOMMENDED_MAX_SESSIONS + 1)
    assert len(store.list_sessions()) == 101
    run = run_harness(tmp_path, ["/list", "/exit"], clock=clock)
    assert run.code == 0
    assert "会话数较多（101 个，建议不超过 100 个）" in run.stdout
    assert "/delete" in run.stdout  # 只给处置入口，不拦截
    assert "会话列表（共 101 个，* 为当前）：" in run.stdout


# --- NFR-04 / 可用性-可靠性：指针缺失/悬空/快照损坏三种形态 100% 可启动 ---
@pytest.mark.parametrize("mode", ["missing_pointer", "stale_pointer", "corrupt_snapshot"])
def test_nfr04_startup_recovers_from_all_broken_states(tmp_path: Path, mode: str) -> None:
    clock = FakeClock(wall=WALL)
    first = run_harness(tmp_path, ["你好", "/exit"], clock=clock)
    assert first.code == 0
    old_id = (sessions_root(tmp_path) / ".last-session").read_text(encoding="utf-8").strip()
    pointer_path = sessions_root(tmp_path) / ".last-session"
    if mode == "missing_pointer":
        pointer_path.unlink()
    elif mode == "stale_pointer":
        pointer_path.write_text("session-20260101-000000-dead\n", encoding="utf-8")
    else:
        (sessions_root(tmp_path) / f"{old_id}.json").write_text("{坏快照", encoding="utf-8")
    clock.advance(10)

    run = run_harness(tmp_path, ["/exit"], clock=clock)
    assert run.code == 0
    assert "已新建会话" in run.stdout
    new_id = (sessions_root(tmp_path) / ".last-session").read_text(encoding="utf-8").strip()
    assert new_id != old_id
    assert ID_PATTERN.fullmatch(new_id)
    if mode == "corrupt_snapshot":
        assert list(sessions_root(tmp_path).glob(f"{old_id}.json.corrupt-*"))  # 保留现场
    else:
        assert (sessions_root(tmp_path) / f"{old_id}.json").exists()  # 原快照保留


# --- NFR-05 / 可用性-可靠性：任意时刻强杀后目标快照都是完整可解析 JSON ---
@pytest.mark.parametrize("kill_at", [2, 3])
def test_nfr05_snapshot_is_always_complete_json_after_kill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kill_at: int
) -> None:
    real_replace = os.replace
    counter = {"json": 0}

    def flaky(src, dst) -> None:
        if str(dst).endswith(".json"):
            counter["json"] += 1
            if counter["json"] == kill_at:
                raise Interrupted()
        real_replace(src, dst)

    monkeypatch.setattr(store_module.os, "replace", flaky)
    try:
        with pytest.raises(Interrupted):
            run_harness(tmp_path, ["第一问", "第二问", "/exit"])
    finally:
        monkeypatch.undo()

    pointer_path = sessions_root(tmp_path) / ".last-session"
    session_id = pointer_path.read_text(encoding="utf-8").strip()
    assert ID_PATTERN.fullmatch(session_id)
    payload = json.loads((sessions_root(tmp_path) / f"{session_id}.json").read_text(encoding="utf-8"))
    assert set(payload) == set(store_module.SNAPSHOT_KEYS)  # 无半文件/半行
    assert payload["completedTurns"] in (0, 1)  # 最多丢"当前一轮"
    # 重启仍能正常恢复并退出（退出码 0）
    resumed = run_harness(tmp_path, ["/exit"])
    assert resumed.code == 0
    assert "已恢复上次会话" in resumed.stdout


# --- NFR-06 / 安全：快照与运行输出 0 处完整密钥，且无凭据字段 ---
def test_nfr06_no_complete_key_in_snapshot_or_outputs(tmp_path: Path) -> None:
    # 运行时拼接伪密钥，避免本文件被仓库密钥扫描误判
    fake_key = "sk-" + "a" * 24
    assert KEY_PATTERN.search(fake_key) is not None  # 自检：伪密钥能被扫描口径命中

    # ① 普通对话的快照：10 键白名单、无凭据/模型/地址字段、文本无密钥
    normal = run_harness(tmp_path, ["你好", "/exit"])
    assert normal.code == 0
    session_id = (sessions_root(tmp_path) / ".last-session").read_text(encoding="utf-8").strip()
    raw = (sessions_root(tmp_path) / f"{session_id}.json").read_text(encoding="utf-8")
    payload = json.loads(raw)
    assert set(payload) == set(store_module.SNAPSHOT_KEYS)
    for forbidden in ("api_key", "apiKey", "authorization", "model", "baseUrl", "base_url"):
        assert forbidden not in payload
    assert KEY_PATTERN.findall(raw) == []
    assert "deepseek-flash" not in raw
    assert "api.deepseek.com" not in raw

    # ② 输出面脱敏：回复正文里出现的完整密钥必须显示为 sk-****
    other = tmp_path / "redact"
    other.mkdir()
    leaky = drivers.FakeTransport(
        [drivers.FakeResponse(chunks=[drivers.sse_bytes("泄漏：" + fake_key, usage=USAGE)])]
    )
    leak_run = run_harness(other, ["你好", "/exit"], transport=leaky)
    assert leak_run.code == 0
    assert fake_key not in leak_run.stdout
    assert fake_key not in leak_run.stderr
    assert "sk-****" in leak_run.stdout
    assert KEY_PATTERN.findall(leak_run.stdout + leak_run.stderr) == []


# --- NFR-07 / 兼容性：快照编码与换行固定（UTF-8 无 BOM / \n / indent=2） ---
def test_nfr07_snapshot_encoding_is_windows_utf8_stable(tmp_path: Path) -> None:
    run = run_harness(tmp_path, ["/new 工作", "中文内容", "/exit"])
    assert run.code == 0
    session_id = (sessions_root(tmp_path) / ".last-session").read_text(encoding="utf-8").strip()
    path = sessions_root(tmp_path) / f"{session_id}.json"
    raw = path.read_bytes()

    assert not raw.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" not in raw
    text = raw.decode("utf-8")
    assert '\n  "sessionId":' in text  # indent=2
    assert text.endswith("\n")
    assert "中文内容" in text
    assert path.name.isascii()  # 文件名纯 ASCII（别名不落文件名）


# --- NFR-08 / 可维护性：会话存储不反向依赖呈现层/入口层 ---
def test_nfr08_session_store_has_no_reverse_dependency() -> None:
    source = (PROJECT_ROOT / "src" / "chat_harness" / "session_store.py").read_text(encoding="utf-8")
    absolute = set(re.findall(r"^(?:from|import)\s+([\w.]+)", source, re.MULTILINE))
    relative: set[str] = set()
    for line in source.splitlines():
        single = re.match(r"\s*from\s+\.(\w+)\s+import\b", line)
        if single is not None:
            relative.add(single.group(1))
            continue
        plain = re.match(r"\s*from\s+\.\s+import\b(.*)$", line)
        if plain is not None:
            relative.update(
                part.strip() for part in plain.group(1).split(",") if part.strip()
            )
    assert {"render", "app", "cli"}.isdisjoint(
        {name.strip(".").split(".")[-1] for name in relative | absolute}
    ), f"session_store 反向依赖呈现层/入口层：{sorted(relative | absolute)}"
    # 设计 §5.3：会话存储只依赖会话层与更低层
    assert relative <= {"config", "clock", "session", "errors"}, sorted(relative)
    assert "SessionStore" in source  # 模块职责对得上（会话存储入口存在）

"""验收测试 E：密钥零明文/注入防护 + NFR 自动化验证。

覆盖：TC-056～TC-070（TP-035/TP-036/TP-038(自动代理)/TP-040/TP-021/TP-043 + design-p1 §7.8
的 20 行 NFR 中可自动化的部分；REQ-010/REQ-005/REQ-008/REQ-001/REQ-009/REQ-011 +
N7/N8/N9/N10/N11/N12/N13/N14/N16/N18/N19）。

人工冒烟项（真实 deepseek-flash 调用、12 项可读性清单、干净环境演练、费用核算）不在自动化
用例内，见 test-plan 第 3 节"NFR 验证方案"的人工列。
"""

from __future__ import annotations

import json
import math
import re
import statistics
import tomllib
from pathlib import Path

import pytest

from chat_harness import commands
from support import acceptance as acc, drivers, stub_server


def _percentile(values: list[int], pct: float) -> float:
    ordered = sorted(values)
    index = max(0, math.ceil(pct / 100.0 * len(ordered)) - 1)
    return float(ordered[index])


# --- TC-056 / TP-035(①) / REQ-010：代码仓库受版本控制文件 0 处完整密钥 ---
def test_tc056_repository_files_have_no_complete_key() -> None:
    tracked = acc.git_tracked_files()
    assert len(tracked) >= 20, f"受版本控制文件数量异常（{len(tracked)}），可能路径基准不对"
    offenders = [
        path.relative_to(acc.PROJECT_ROOT).as_posix()
        for path in tracked
        if acc.COMPLETE_KEY_RE.search(acc.read_text(path))
    ]
    assert offenders == [], f"仓库内出现完整密钥形态：{offenders}"

    # 工作区（含未提交新增文件）是受控集合的超集，同样必须 0 命中
    workspace_offenders = [
        path.relative_to(acc.PROJECT_ROOT).as_posix()
        for path in acc.text_files(acc.PROJECT_ROOT)
        if acc.COMPLETE_KEY_RE.search(acc.read_text(path))
    ]
    assert workspace_offenders == [], f"工作区出现完整密钥形态：{workspace_offenders}"


# --- TC-057 / TP-035(②) / REQ-010：本需求交付件 0 处完整密钥 ---
def test_tc057_deliverables_have_no_complete_key() -> None:
    requirement_dir = acc.CONTROL_ROOT / ".requirements" / "REQ-20261130-001"
    archive_dir = acc.CONTROL_ROOT / "docs" / "REQ-20261130-001"
    targets: list[Path] = []
    for directory in (requirement_dir, archive_dir):
        if directory.is_dir():
            targets.extend(directory.glob("*.md"))
    # REQ-010 明确排除需求原文复本 requirement.md
    targets = [path for path in targets if path.name != "requirement.md"]
    if not targets:
        pytest.skip("控制目录不可达：交付件扫描需在需求流程环境执行")
    assert len(targets) >= 6, f"交付件数量异常：{[p.name for p in targets]}"
    offenders = [path.name for path in targets if acc.COMPLETE_KEY_RE.search(acc.read_text(path))]
    assert offenders == [], f"交付件出现完整密钥形态：{offenders}"


# --- TC-058 / TP-035(③)+TP-036 / REQ-010：运行输出与记录 0 处完整密钥 ---
def test_tc058_runtime_outputs_have_no_complete_key(run_harness, ok_stub, tmp_path: Path) -> None:
    secret = acc.fake_complete_key()

    normal = run_harness(
        ["你好", "/exit"],
        env=acc.env_for(ok_stub.base_url, DEEPSEEK_API_KEY=secret),
    )
    assert normal.code == 0
    record = acc.read_jsonl(acc.record_files(acc.records_dir(tmp_path))[0])
    outputs = {
        "stdout": normal.stdout,
        "stderr": normal.stderr,
        "记录文件": (acc.record_files(acc.records_dir(tmp_path))[0]).read_text(encoding="utf-8"),
        "事件行": "\n".join(drivers.event_lines(normal.stdout)),
    }
    for where, text in outputs.items():
        acc.assert_no_complete_key(text, where)
        assert secret not in text, f"{where} 回显了密钥值"
    # 记录字段白名单：不含密钥/授权字段
    for row in record:
        assert set(row) <= {"ts", "session", "role", "content", "model", "tokens", "usageStatus"}

    # 错误分支：注入的完整密钥形态按 sk-**** 呈现
    body = json.dumps({"error": {"message": f"bad key {secret}"}}).encode()
    stub = ok_stub
    stub.plan.turns = [
        stub_server.StubTurn(status=401, error_body=body)
    ]
    stub.plan.repeat_last = True
    error_run = run_harness(["你好", "/exit"], base_url=stub.base_url)
    assert error_run.code == 3
    assert "sk-****" in error_run.stderr
    assert secret not in error_run.stdout + error_run.stderr


# --- TC-059 / TP-040 / REQ-010(N7)：注入向量逐字节进请求体、本机无副作用 ---
VECTORS = [
    "测试; rm -rf C:\\codetest\\chat-harness",
    "$(whoami) 以及反引号命令 `whoami`",
    "a | b",
    "..\\..\\Windows\\System32 以及 C:\\Windows\\win.ini",
]


def test_tc059_injection_vectors_are_data_not_commands(run_harness, ok_stub, tmp_path: Path) -> None:
    sentinel = tmp_path / "sentinel.txt"
    sentinel.write_text("keep-me", encoding="utf-8")
    before_stat = sentinel.stat()
    before_entries = {path.name for path in tmp_path.iterdir()}

    run = run_harness([*VECTORS, "/exit"], base_url=ok_stub.base_url)

    assert run.code == 0
    assert ok_stub.request_count == len(VECTORS)
    for index, vector in enumerate(VECTORS):
        body = ok_stub.requests[index]["body"]
        assert body["messages"][-1]["content"] == vector, vector  # 逐字节保真
        assert body["messages"][-1]["role"] == "user"
    # 会话继续、回复非空
    assert run.stdout.count("你好，这是验收桩回复。") == len(VECTORS)
    # 本机无副作用：哨兵内容与 mtime 不变，目录只多出记录与会话快照目录
    assert sentinel.read_text(encoding="utf-8") == "keep-me"
    after_stat = sentinel.stat()
    assert after_stat.st_mtime_ns == before_stat.st_mtime_ns
    assert {path.name for path in tmp_path.iterdir()} - before_entries == {"records", "sessions"}
    # 4 条消息均写入记录且逐行可解析
    records = acc.read_jsonl(acc.record_files(acc.records_dir(tmp_path))[0])
    assert [row["content"] for row in records if row["role"] == "user"] == VECTORS
    assert "uid=" not in run.stdout and "Volume in drive" not in run.stdout


# --- TC-060 / N7 / REQ-010：运行时源码无 shell/eval 调用点 ---
def test_tc060_no_shell_or_eval_in_runtime_source() -> None:
    patterns = {
        "subprocess": re.compile(r"\bsubprocess\b"),
        "os.system": re.compile(r"\bos\.system\s*\("),
        "os.popen": re.compile(r"\bos\.popen\s*\("),
        "eval": re.compile(r"\beval\s*\("),
        "exec": re.compile(r"\bexec\s*\("),
    }
    offenders: list[str] = []
    for path in sorted((acc.PROJECT_ROOT / "src" / "chat_harness").glob("*.py")):
        text = acc.read_text(path)
        for name, pattern in patterns.items():
            if pattern.search(text):
                offenders.append(f"{path.name}:{name}")
    assert offenders == [], f"运行时出现命令执行/动态求值调用点：{offenders}"


def _package_imports(text: str) -> set[str]:
    """抽取模块内对本包其它模块的相对导入（只看 `from .` 形态，忽略标准库）。"""
    names: set[str] = set()
    for match in re.finditer(r"from\s+\.(\w+)\s+import", text):
        names.add(match.group(1))
    for match in re.finditer(r"from\s+\.\s+import\s+([\w, ]+)", text):
        names.update(part.strip() for part in match.group(1).split(",") if part.strip())
    return names


# --- TC-061 / N10 / DESIGN：四层单向依赖 + 默认值唯一来源 ---
def test_tc061_layering_and_single_source_of_defaults() -> None:
    package = acc.PROJECT_ROOT / "src" / "chat_harness"
    modules = {path.name: acc.read_text(path) for path in sorted(package.glob("*.py"))}
    assert len(modules) >= 16

    lower_layers = {
        "session.py",
        "commands.py",
        "input_guard.py",
        "record.py",
        "lockfile.py",
        "clock.py",
        "config.py",
        "errors.py",
        "redact.py",
        "transport.py",
        "stream_parser.py",
        "llm_client.py",
    }
    for name in lower_layers:
        imported = _package_imports(modules[name])
        for forbidden in ("render", "app", "cli"):
            assert forbidden not in imported, f"{name} 反向依赖呈现层 {forbidden}"

    for name, text in modules.items():
        if name == "config.py":
            continue
        assert "deepseek-flash" not in text, f"{name} 重复定义默认模型名"
        assert "api.deepseek.com" not in text, f"{name} 重复定义默认服务地址"


# --- TC-062 / N8 / REQ-005：status 四值齐备且 error > retry > degraded > ok ---
def test_tc062_event_status_four_values_and_priority(run_harness, make_stub) -> None:
    ok_stub = make_stub(acc.simple_plan())
    ok_run = run_harness(["一问", "/exit"], base_url=ok_stub.base_url)
    assert acc.events(ok_run.stdout)[0]["status"] == "ok"

    retry_stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.StubTurn(status=429, error_body=b'{"error":{"message":"limited"}}'),
                stub_server.sse_turn(["重试成功"]),
            ],
            repeat_last=True,
        )
    )
    retry_run = run_harness(
        ["一问", "/exit"], base_url=retry_stub.base_url, clock=drivers.FakeClock()
    )
    assert acc.events(retry_run.stdout)[0]["status"] == "retry"

    json_stub = make_stub(
        stub_server.StubPlan(turns=[stub_server.StubTurn(json_text="整段")], repeat_last=True)
    )
    degraded_run = run_harness(["一问", "/exit"], base_url=json_stub.base_url)
    assert acc.events(degraded_run.stdout)[0]["status"] == "degraded"

    auth_stub = make_stub(
        stub_server.StubPlan(
            turns=[stub_server.StubTurn(status=401, error_body=b'{"error":{"message":"no"}}')],
            repeat_last=True,
        )
    )
    error_run = run_harness(["一问", "/exit"], base_url=auth_stub.base_url)
    assert acc.events(error_run.stdout)[0]["status"] == "error"

    # 优先级：先重试后以错误终止 → status=error（同时暴露 retries=1，信息不丢失）
    mixed_stub = make_stub(
        stub_server.StubPlan(
            turns=[
                stub_server.StubTurn(status=429, error_body=b'{"error":{"message":"limited"}}'),
                stub_server.StubTurn(status=401, error_body=b'{"error":{"message":"no"}}'),
            ],
            repeat_last=True,
        )
    )
    mixed_run = run_harness(
        ["一问", "/exit"], base_url=mixed_stub.base_url, clock=drivers.FakeClock()
    )
    assert mixed_run.code == 3
    mixed_event = acc.events(mixed_run.stdout)[-1]
    assert mixed_event["status"] == "error"
    assert mixed_event["retries"] == "1"


# --- TC-063 / TP-021 / NFR1：连续 10 轮首段延迟可见，P50 ≤3s、P95 ≤6s ---
def test_tc063_first_delta_latency_percentiles(run_harness, make_stub) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[stub_server.sse_turn(["第一段", "第二段"], chunk_delay=0.005)], repeat_last=True
        )
    )
    lines = [f"第{i}问" for i in range(1, 11)] + ["/exit"]

    run = run_harness(lines, base_url=stub.base_url)

    assert run.code == 0
    events = acc.events(run.stdout)
    assert len(events) == 10
    assert all(event["first_delta_ms"] != "-" for event in events)
    samples = [int(event["first_delta_ms"]) for event in events]
    assert len(samples) == 10
    assert _percentile(samples, 50) <= 3000, f"P50={_percentile(samples, 50)}ms"
    assert _percentile(samples, 95) <= 6000, f"P95={_percentile(samples, 95)}ms"


# --- TC-064 / TP-043 / NFR2：5 轮单轮耗时中位数 ≤20s、无生成参数放大输出 ---
def test_tc064_turn_latency_median(run_harness, make_stub) -> None:
    reply = "这是一段不超过三百字的回复内容。"
    assert len(reply) <= 300
    stub = make_stub(
        stub_server.StubPlan(turns=[stub_server.sse_turn([reply], chunk_delay=0.01)], repeat_last=True)
    )
    lines = [f"计时第{i}轮" for i in range(1, 6)] + ["/exit"]

    run = run_harness(lines, base_url=stub.base_url)

    assert run.code == 0
    events = acc.events(run.stdout)
    assert len(events) == 5
    median = statistics.median([int(event["elapsed_ms"]) for event in events])
    assert median <= 20000, f"中位数={median}ms"
    payload = stub.last_body()
    for forbidden in ("temperature", "max_tokens", "top_p", "max_output_tokens", "n"):
        assert forbidden not in payload
    assert set(payload) <= {"model", "messages", "stream", "stream_options"}


# --- TC-065 / N9 / README：离线可验证与覆盖率口径（测试基建） ---
def test_tc065_offline_test_infrastructure_ready() -> None:
    pyproject = tomllib.loads((acc.PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["dependencies"] == []  # 运行期零第三方依赖
    ini = pyproject["tool"]["pytest"]["ini_options"]
    assert ini["pythonpath"][0] == "src"
    assert "." in ini["pythonpath"]  # 裸 pytest 加载 cov_bootstrap 需要仓库根可导入
    assert ini["testpaths"] == ["tests"]
    addopts = ini["addopts"]
    assert "-p no:cacheprovider" in addopts  # 不向受限目录写 .pytest_cache
    assert "-p cov_bootstrap" in addopts  # 覆盖率数据重定向到临时目录
    omit = pyproject["tool"]["coverage"]["run"]["omit"]
    assert any(name.endswith("__main__.py") for name in omit)
    assert any(name.endswith("__init__.py") for name in omit)

    bootstrap = acc.read_text(acc.PROJECT_ROOT / "cov_bootstrap.py")
    assert "COVERAGE_FILE" in bootstrap
    tests_conftest = acc.read_text(acc.PROJECT_ROOT / "tests" / "conftest.py")
    assert "tempfile.mkdtemp(" not in tests_conftest  # 受限环境：用继承 DACL 的 mkdir
    assert "COVERAGE_FILE" in tests_conftest


# --- TC-066 / N11+N16+N12 / REQ-011：Windows/UTF-8/无颜色/零安装 契约 ---
def test_tc066_platform_and_readability_contract() -> None:
    launcher = acc.read_text(acc.PROJECT_ROOT / "harness.cmd")
    assert "PYTHONPATH" in launcher and "%*" in launcher and "chat_harness" in launcher

    cli = acc.read_text(acc.PROJECT_ROOT / "src" / "chat_harness" / "cli.py")
    assert 'reconfigure(encoding="utf-8")' in cli  # 规避 GBK 代码页乱码

    for name in ("render.py", "errors.py", "commands.py", "input_guard.py"):
        text = acc.read_text(acc.PROJECT_ROOT / "src" / "chat_harness" / name)
        assert "\x1b[" not in text, f"{name} 含 ANSI 颜色码"

    pyproject = tomllib.loads((acc.PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["requires-python"].startswith(">=3.11")

    # 无系统服务/注册表/管理员安装痕迹（标记运行期拼接，避免本测试文件自身命中）
    admin_markers = ("reg" + " add", "New" + "-Service", "sc" + " create", "schtasks" + " /create")
    for path in acc.text_files(acc.PROJECT_ROOT):
        text = acc.read_text(path).lower()
        for marker in admin_markers:
            assert marker.lower() not in text, f"{path.name} 含系统级安装痕迹 {marker}"


# --- TC-067 / N14+N18 / REQ-009：无记录开关入口；连续会话记录不被自动清理 ---
def test_tc067_no_record_switch_entry_and_records_retained(
    run_harness, ok_stub, tmp_path: Path
) -> None:
    names = tuple(spec.name for spec in commands.COMMANDS)
    for name in ("/new", "/list", "/switch", "/delete"):  # REQ-20261202-001 新增四命令
        assert name in names
    help_text = commands.help_text()
    for forbidden in ("/usage", "/clear", "/rename", "关闭记录", "删除记录"):
        assert forbidden not in help_text

    first = run_harness(["第一问", "/exit"], base_url=ok_stub.base_url)
    second = run_harness(["第二问", "/exit"], base_url=ok_stub.base_url, argv=["--new-session"])
    assert first.code == 0 and second.code == 0
    files = acc.record_files(acc.records_dir(tmp_path))
    assert len(files) == 2  # 连续会话都保留、未被自动清理
    assert all(path.exists() for path in files)
    assert not list(acc.records_dir(tmp_path).glob("*.tmp"))


# --- TC-068 / N19 / REQ-008：费用可控（用量可见 + 无生成参数 + 全程本地） ---
def test_tc068_cost_control_inputs(run_harness, make_stub) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[stub_server.sse_turn(["一"], usage={"prompt_tokens": 12, "completion_tokens": 4})],
            repeat_last=True,
        )
    )
    assert stub.base_url.startswith("http://127.0.0.1:")  # 自动化全程本地桩 → 无网络费用

    run = run_harness(["一问", "二问", "/exit"], base_url=stub.base_url)

    assert run.code == 0
    lines = acc.token_lines(run.stdout)
    assert len(lines) == 2
    totals = [acc.parse_token_line(line)["total"] for line in lines]
    assert totals[-1] == (24, 8)  # 逐轮求和口径
    assert "累计 32 tokens" in acc.summary_line(run.stdout)
    payload = stub.last_body()
    assert set(payload) <= {"model", "messages", "stream", "stream_options"}
    for forbidden in ("temperature", "max_tokens"):
        assert forbidden not in payload


# --- TC-069 / N13 / REQ-001：换模型名/地址只需配置（请求侧可观察） ---
def test_tc069_model_switch_via_configuration(run_harness, make_stub) -> None:
    stub = make_stub(acc.simple_plan("默认模型回复"))
    default_run = run_harness(["你好", "/exit"], base_url=stub.base_url)
    assert default_run.code == 0
    assert stub.last_body()["model"] == "deepseek-flash"

    alt_stub = make_stub(acc.simple_plan("替代模型回复"))
    alt_run = run_harness(
        ["你好", "/exit"],
        env=acc.env_for(alt_stub.base_url, DEEPSEEK_MODEL="alt-model"),
    )
    assert alt_run.code == 0
    assert "模型：alt-model（来源：环境变量 DEEPSEEK_MODEL）" in alt_run.stdout
    assert alt_stub.last_body()["model"] == "alt-model"
    assert "替代模型回复" in alt_run.stdout


# --- TC-070（综合回归）/ REQ-001～REQ-011：一条会话串起全部可观察面 ---
def test_tc070_full_session_regression(run_harness, ok_stub, tmp_path: Path) -> None:
    run = run_harness(
        ["第一问", "/help", "第二问", "/reset", "第三问", "/exit"],
        base_url=ok_stub.base_url,
    )

    assert run.code == 0
    # 启动块 + 首次提示
    assert "模型：deepseek-flash" in run.stdout
    assert "记录：默认开启（无开关" in run.stdout
    # 命令
    assert "可用命令与启动参数" in run.stdout
    assert "上下文已清空（会话记录保留）" in run.stdout
    # 三轮请求 + 三轮 token 行
    assert ok_stub.request_count == 3
    events = acc.events(run.stdout)
    assert [event["turn"] for event in events] == ["1", "2", "3"]
    assert all(event["status"] == "ok" for event in events)
    assert len(acc.token_lines(run.stdout)) == 3
    # 摘要与记录（/reset 不清记录）
    assert "会话结束：3 轮" in acc.summary_line(run.stdout)
    files = acc.record_files(acc.records_dir(tmp_path))
    assert len(files) == 1
    assert len(acc.read_jsonl(files[0])) == 6  # 3 轮 × 2 行
    # 全程无颜色码、无完整密钥
    assert "\x1b[" not in run.stdout + run.stderr
    acc.assert_no_complete_key(run.stdout + run.stderr, "综合回归输出")

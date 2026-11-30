"""NFR 安全验证：三类对象全文密钥扫描（N6，DTC-035/036）。

扫描口径（澄清件 REQ-010）：
1. 代码仓库受版本控制文件（本测试用工作区文本文件替代 `git ls-files`，排除 `.git/`）；
2. 本需求项目文档（README/AGENTS.md 等）；
3. 运行输出（标准输出/标准错误/会话记录/事件行）。

允许出现脱敏形态 `sk-****`；`requirement.md`/`state.json` 中的需求原文复本按
REQ-010 与澄清件 §11 不计入本需求验收范围，故不参与扫描。

"完整密钥" 判定用真实密钥形态（`sk-` 后接 20 位以上连续标识符字符，DeepSeek 实际为
32 位十六进制）。测试资产中的短伪值（如 `sk-fake-key`）不构成可用密钥，也不匹配该形态。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from chat_harness import transport as transport_module
from support import drivers, stub_server

FAKE_KEY = "sk-fake-key"
#: 真实密钥形态：sk- + 20 位以上连续标识符字符（不匹配短伪值与 `sk-****`）
KEY_PATTERN = re.compile(r"(?<![A-Za-z0-9_\-])sk-[A-Za-z0-9_\-]{20,}")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".venv"}


def _iter_text_files(root: Path):
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() in {".pyc", ".png", ".jpg", ".zip", ".exe"}:
            continue
        try:
            yield path, path.read_text(encoding="utf-8", errors="replace")
        except OSError:  # pragma: no cover - 读取失败跳过
            continue


def _scan(text: str) -> list[str]:
    return KEY_PATTERN.findall(text)


# --- 扫描 ①：仓库文件 ---
def test_scan_repository_files_have_no_complete_key() -> None:
    offenders: list[str] = []
    scanned = 0
    for path, text in _iter_text_files(PROJECT_ROOT):
        scanned += 1
        if _scan(text):
            offenders.append(str(path.relative_to(PROJECT_ROOT)))
    assert scanned >= 20, "扫描文件数量异常，可能路径基准不对"
    assert offenders == [], f"仓库内出现完整密钥形态：{offenders}"


# --- 扫描 ②：项目文档（README/AGENTS） ---
def test_scan_project_documents() -> None:
    for name in ("README.md", "AGENTS.md"):
        path = PROJECT_ROOT / name
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        assert _scan(text) == [], f"{name} 含完整密钥形态"


# --- 扫描 ③：运行输出（stdout/stderr/记录/事件行） ---
def test_scan_runtime_outputs(make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(
            turns=[stub_server.sse_turn(["正常回复"], usage={"prompt_tokens": 2, "completion_tokens": 3})],
            repeat_last=True,
        )
    )
    transport = transport_module.Transport(
        transport_module.Timeouts(connect=2.0, attempt=5.0, idle=2.0)
    )
    run = drivers.run_cli(
        ["你好", "/help", "/exit"],
        transport=transport,
        record_dir=tmp_path / "records",
        env={
            "DEEPSEEK_API_KEY": FAKE_KEY,
            "DEEPSEEK_MODEL": "deepseek-flash",
            "DEEPSEEK_BASE_URL": stub.base_url,
        },
        config_path=tmp_path / "absent.json",
    )
    assert run.code == 0
    records_dir = tmp_path / "records"
    found = sorted(records_dir.glob("session-*.jsonl")) if records_dir.exists() else []
    assert found, f"未生成记录文件；stdout=\n{run.stdout}\nstderr=\n{run.stderr}"
    record_file = found[0]
    outputs = {
        "stdout": run.stdout,
        "stderr": run.stderr,
        "record": record_file.read_text(encoding="utf-8"),
        "events": "\n".join(drivers.event_lines(run.stdout)),
    }
    for name, text in outputs.items():
        assert _scan(text) == [], f"{name} 含完整密钥形态"
        assert FAKE_KEY not in text or name == "stdout"  # 密钥值绝不回显


# --- DTC-036：错误分支也不回显密钥 ---
def test_scan_error_branch_outputs(make_stub, tmp_path: Path) -> None:
    injected = b'{"error":{"message":"invalid key sk-abcdef123456 used"}}'
    stub = make_stub(
        stub_server.StubPlan(turns=[stub_server.StubTurn(status=401, error_body=injected)])
    )
    transport = transport_module.Transport(
        transport_module.Timeouts(connect=2.0, attempt=5.0, idle=2.0)
    )
    run = drivers.run_cli(
        ["你好", "/exit"],
        transport=transport,
        record_dir=tmp_path / "records",
        env={
            "DEEPSEEK_API_KEY": FAKE_KEY,
            "DEEPSEEK_BASE_URL": stub.base_url,
        },
        config_path=tmp_path / "absent.json",
    )
    assert run.code == 3
    assert "sk-abcdef123456" not in run.stderr
    assert "sk-****" in run.stderr  # 注入片段按脱敏形态呈现
    assert _scan(run.stdout) == []
    assert _scan(run.stderr) == []
    assert not list((tmp_path / "records").glob("session-*.jsonl"))  # 失败轮不写记录


# --- 记录文件字段白名单（不含密钥字段） ---
def test_record_has_no_secret_fields(make_stub, tmp_path: Path) -> None:
    stub = make_stub(
        stub_server.StubPlan(turns=[stub_server.sse_turn(["回复"])], repeat_last=True)
    )
    transport = transport_module.Transport(
        transport_module.Timeouts(connect=2.0, attempt=5.0, idle=2.0)
    )
    run = drivers.run_cli(
        ["你好", "/exit"],
        transport=transport,
        record_dir=tmp_path / "records",
        env={
            "DEEPSEEK_API_KEY": FAKE_KEY,
            "DEEPSEEK_BASE_URL": stub.base_url,
        },
        config_path=tmp_path / "absent.json",
    )
    assert run.code == 0
    records_dir = tmp_path / "records"
    found = sorted(records_dir.glob("session-*.jsonl")) if records_dir.exists() else []
    assert found, f"未生成记录文件；stdout=\n{run.stdout}\nstderr=\n{run.stderr}"
    record_file = found[0]
    import json

    for line in record_file.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        assert "api_key" not in record
        assert "authorization" not in record
        assert set(record) <= {
            "ts",
            "session",
            "role",
            "content",
            "model",
            "tokens",
            "usageStatus",
        }


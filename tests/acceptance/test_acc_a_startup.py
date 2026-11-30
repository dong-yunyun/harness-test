"""验收测试 A：入口、配置来源与中文帮助。

覆盖：TC-001～TC-012（TP-001～TP-006、TP-009、TP-037、TP-039；REQ-001/REQ-006/REQ-011）。
判定依据来自澄清件 REQ-001/REQ-011 验收标准、design-p1 §8 的 TP、design-p2 §7.5 来源表。
全部离线：启动/退出路径不访问网络，桩只用于校验"请求确实发往该地址"。
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from chat_harness import cli
from support import acceptance as acc, drivers, stub_server

FAKE_KEY = acc.FAKE_KEY


# --- TC-001 / TP-001 / REQ-001：环境变量来源标注 + 请求确实发往该地址 ---
def test_tc001_env_sources_and_request_reaches_stub(run_harness, ok_stub, tmp_path: Path) -> None:
    run = run_harness(["请用一句话解释什么是多轮对话的上下文。", "/exit"], base_url=ok_stub.base_url)

    assert run.code == 0
    assert "模型：deepseek-flash（来源：环境变量 DEEPSEEK_MODEL）" in run.stdout
    assert f"服务地址：{ok_stub.base_url}（来源：环境变量 DEEPSEEK_BASE_URL）" in run.stdout
    # 请求确实到达桩，路径由 base_url 拼接
    assert ok_stub.request_count == 1
    assert ok_stub.requests[0]["path"] == "/v1/chat/completions"
    # 输出与记录均不含完整密钥
    acc.assert_no_complete_key(run.stdout, "stdout")
    acc.assert_no_complete_key(run.stderr, "stderr")
    files = acc.record_files(acc.records_dir(tmp_path))
    assert len(files) == 1
    acc.assert_no_complete_key(files[0].read_text(encoding="utf-8"), "记录文件")
    assert FAKE_KEY not in run.stdout and FAKE_KEY not in run.stderr


# --- TC-002 / TP-002 / REQ-001：启动参数覆盖环境变量 ---
def test_tc002_cli_arguments_override_env(run_harness, make_stub) -> None:
    env_stub = make_stub(acc.simple_plan("环境变量地址的回复"))
    cli_stub = make_stub(acc.simple_plan("启动参数地址的回复"))

    run = run_harness(
        ["你好", "/exit"],
        base_url=env_stub.base_url,
        argv=["--model", "cli-model", "--base-url", cli_stub.base_url],
    )

    assert run.code == 0
    assert "模型：cli-model（来源：启动参数 --model）" in run.stdout
    assert f"服务地址：{cli_stub.base_url}（来源：启动参数 --base-url）" in run.stdout
    assert cli_stub.request_count == 1
    assert env_stub.request_count == 0
    assert cli_stub.last_body()["model"] == "cli-model"
    assert "启动参数地址的回复" in run.stdout


# --- TC-003 / TP-003 / REQ-001：本地未入库配置提供密钥（只标来源、不打印值） ---
def test_tc003_local_config_provides_key(run_harness, ok_stub, tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps({"api_key": FAKE_KEY, "model": "file-model"}, ensure_ascii=False),
        encoding="utf-8",
    )

    run = run_harness(
        ["/exit"],
        env={"DEEPSEEK_BASE_URL": ok_stub.base_url},
        config_path=config_path,
    )

    assert run.code == 0
    assert "密钥来源：本地配置" in run.stdout
    assert "模型：file-model（来源：本地配置）" in run.stdout
    assert FAKE_KEY not in run.stdout and FAKE_KEY not in run.stderr


# --- TC-004 / TP-004 / REQ-001：缺密钥 → 配置错误、退出码 2、不进入循环 ---
def test_tc004_missing_key_fails_fast(run_harness, ok_stub, tmp_path: Path) -> None:
    run = run_harness([], env={})

    assert run.code == 2
    assert "错误类别：配置错误" in run.stderr
    assert "缺少 DEEPSEEK_API_KEY" in run.stderr
    assert "下一步：设置该环境变量后重试" in run.stderr
    assert "退出码：2" in run.stderr
    assert "> " not in run.stdout  # 未出现输入提示符 → 未进入交互循环
    assert ok_stub.request_count == 0
    assert not acc.records_dir(tmp_path).exists()  # 不创建记录目录


# --- TC-005 / TP-005 / REQ-001 / REQ-009：就绪输出四要素 + 无记录开关项 ---
def test_tc005_startup_block_contract(run_harness, ok_stub) -> None:
    run = run_harness(["/exit"], base_url=ok_stub.base_url)

    assert run.code == 0
    for token in (
        "模型：deepseek-flash",
        "服务地址：",
        "（来源：",
        "记录：默认开启（无开关",
        "/help",
    ):
        assert token in run.stdout, f"启动块缺少 {token!r}"
    assert "记录开关" not in run.stdout
    assert "--record" not in run.stdout
    acc.assert_no_complete_key(run.stdout, "启动块")
    assert ok_stub.request_count == 0


# --- TC-006 / TP-006 / REQ-004 / REQ-001：非法参数/地址 → 配置错误 + --help 指引 ---
@pytest.mark.parametrize(
    "argv",
    [
        ["--record", "off"],
        ["--model"],
        ["--base-url", "ftp://bad-host/v1"],
    ],
    ids=["no-record-switch", "missing-value", "bad-scheme"],
)
def test_tc006_invalid_arguments_rejected(run_harness, ok_stub, tmp_path: Path, argv: list[str]) -> None:
    run = run_harness([], base_url=ok_stub.base_url, argv=argv)

    assert run.code == 2
    assert "配置错误" in run.stderr
    assert "--help" in run.stderr
    assert ok_stub.request_count == 0
    assert not acc.records_dir(tmp_path).exists()


# --- TC-007（独立边界）/ REQ-001：四类来源优先级矩阵与内置默认值 ---
def test_tc007_source_priority_and_defaults(run_harness, ok_stub, tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({"model": "file-model"}), encoding="utf-8")

    # ① CLI > env > file
    run = run_harness(
        ["/exit"],
        env={"DEEPSEEK_API_KEY": FAKE_KEY, "DEEPSEEK_MODEL": "env-model",
             "DEEPSEEK_BASE_URL": ok_stub.base_url},
        argv=["--model", "cli-model"],
        config_path=config_path,
    )
    assert "模型：cli-model（来源：启动参数 --model）" in run.stdout

    # ② env > file
    run = run_harness(
        ["/exit"],
        env={"DEEPSEEK_API_KEY": FAKE_KEY, "DEEPSEEK_MODEL": "env-model",
             "DEEPSEEK_BASE_URL": ok_stub.base_url},
        config_path=config_path,
    )
    assert "模型：env-model（来源：环境变量 DEEPSEEK_MODEL）" in run.stdout

    # ③ file > 默认
    run = run_harness(
        ["/exit"],
        env={"DEEPSEEK_API_KEY": FAKE_KEY, "DEEPSEEK_BASE_URL": ok_stub.base_url},
        config_path=config_path,
    )
    assert "模型：file-model（来源：本地配置）" in run.stdout

    # ④ 均未配置 → 内置默认（deepseek-flash / 服务方默认地址），只标来源不联网
    run = run_harness(["/exit"], env={"DEEPSEEK_API_KEY": FAKE_KEY})
    assert "模型：deepseek-flash（来源：默认配置）" in run.stdout
    assert "服务地址：https://api.deepseek.com/v1（来源：默认配置）" in run.stdout
    assert run.code == 0


# --- TC-008 / TP-009 / REQ-006：非交互输入 → 退出码 7，不挂起 ---
def test_tc008_non_interactive_stdin(tmp_path: Path) -> None:
    out = drivers.TTYStringIO()
    err = drivers.TTYStringIO()

    code = cli.main(
        [],
        stdin=io.StringIO("hi\n"),
        stdout=out,
        stderr=err,
        env=acc.env_for("http://127.0.0.1:1/v1"),
        config_path=tmp_path / "absent-config.json",
        record_dir=tmp_path / "records",
    )

    assert code == 7
    assert "仅支持交互模式" in err.getvalue()
    assert not (tmp_path / "records").exists()


# --- TC-009 / TP-037 / REQ-011：--help 中文、覆盖三参数 + 三命令、无颜色依赖 ---
def test_tc009_help_is_chinese_and_complete(tmp_path: Path) -> None:
    out = drivers.TTYStringIO()
    err = drivers.TTYStringIO()

    code = cli.main(["--help"], stdin=drivers.ScriptedInput([]), stdout=out, stderr=err, env={})

    assert code == 0
    assert err.getvalue() == ""
    text = out.getvalue()
    assert "可用命令与启动参数" in text
    for token in (
        "/help",
        "/reset",
        "/exit",
        "--model",
        "--base-url",
        "--help",
        "DEEPSEEK_API_KEY",
        "DEEPSEEK_MODEL",
        "DEEPSEEK_BASE_URL",
    ):
        assert token in text, f"--help 缺少 {token!r}"
    assert "\x1b[" not in text  # 关键信息不依赖 ANSI 颜色


# --- TC-010 / TP-039 / REQ-011：README 与启动器契约（中文文档、七类错误、零依赖） ---
def test_tc010_readme_and_launcher_contract() -> None:
    readme = (acc.PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    assert "首次使用" in readme
    for token in ("DEEPSEEK_API_KEY", "DEEPSEEK_MODEL", "DEEPSEEK_BASE_URL", "/help", "/reset", "/exit"):
        assert token in readme

    # 解析 README「七类错误与退出码」表：按列结构判定，而不是匹配某种排版字符串
    section = readme.split("## 七类错误与退出码", 1)
    assert len(section) == 2, "README 缺少「七类错误与退出码」章节"
    table = section[1].split("\n## ", 1)[0]
    rows = []
    for line in table.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) != 3 or not cells[2].isdigit():
            continue  # 跳过表头与分隔行
        rows.append(cells)
    assert len(rows) == 8, f"错误表应为 8 行（七类、网络类拆 4/9），实际 {len(rows)} 行"
    assert {row[2] for row in rows} == {"2", "3", "4", "5", "6", "8", "9", "10"}
    assert all(row[0] and row[1] for row in rows), "错误表每行都必须有场景与提示要点"

    # 补充退出码（0/1/7）在同章节显式声明
    for token in ("0 正常退出", "1 内部错误", "7 非交互输入"):
        assert token in table, f"README 缺少补充退出码 {token!r}"
    acc.assert_no_complete_key(readme, "README")

    # 启动器：逐行判定设置 PYTHONPATH、模块入口与退出码透传（不靠弱化子串匹配）
    launcher_lines = [
        line.strip().lower()
        for line in (acc.PROJECT_ROOT / "harness.cmd").read_text(encoding="utf-8", errors="replace").splitlines()
        if line.strip()
    ]
    assert "@echo off" in launcher_lines
    assert 'set "pythonpath=%~dp0src"' in launcher_lines
    assert "python -m chat_harness %*" in launcher_lines
    assert "exit /b %errorlevel%" in launcher_lines


# --- TC-011（独立异常）/ REQ-006：本地配置损坏 → 退出码 2，且不修改该文件 ---
def test_tc011_corrupt_local_config(run_harness, ok_stub, tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text("{这不是合法 JSON", encoding="utf-8")
    before = config_path.read_bytes()

    run = run_harness([], env={}, config_path=config_path)

    assert run.code == 2
    assert "配置错误" in run.stderr
    assert "本地配置不是合法 JSON" in run.stderr
    assert config_path.read_bytes() == before  # 不修改、不覆盖用户文件
    assert ok_stub.request_count == 0


# --- TC-012（独立异常）/ REQ-001：记录目录/锁不在配置失败时创建 ---
def test_tc012_no_side_effects_on_config_error(run_harness, ok_stub, tmp_path: Path) -> None:
    run = run_harness([], env={"DEEPSEEK_API_KEY": "", "DEEPSEEK_BASE_URL": ok_stub.base_url})

    assert run.code == 2
    assert not acc.records_dir(tmp_path).exists()
    assert not (acc.records_dir(tmp_path) / acc.LOCK_NAME).exists()
    assert ok_stub.request_count == 0

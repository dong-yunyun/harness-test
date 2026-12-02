"""功能测试：启动自检、配置来源、帮助与守卫（DTC-001～DTC-006、DTC-009、DTC-017、DTC-037）。"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from chat_harness import transport as transport_module
from support import drivers, stub_server

FAKE_KEY = "sk-fake-key"


def fast_transport() -> transport_module.Transport:
    """真实 HTTP 传输，但把超时压到很小，保证离线测试快且稳定。"""
    return transport_module.Transport(
        transport_module.Timeouts(connect=2.0, attempt=5.0, idle=2.0)
    )


def env_for(stub: stub_server.StubHandle, **overrides: str) -> dict[str, str]:
    env = {
        "DEEPSEEK_API_KEY": FAKE_KEY,
        "DEEPSEEK_MODEL": "deepseek-flash",
        "DEEPSEEK_BASE_URL": stub.base_url,
    }
    env.update(overrides)
    return env


@pytest.fixture()
def stub(make_stub) -> stub_server.StubHandle:
    return make_stub(
        stub_server.StubPlan(
            turns=[stub_server.sse_turn(["你好，", "这是回复。"])], repeat_last=True
        )
    )


# --- DTC-001（TP-001）：环境变量来源 + 请求确实发往桩地址 ---
def test_dtc001_env_sources_and_request_reaches_stub(stub, tmp_path: Path) -> None:
    run = drivers.run_cli(
        ["你好", "/exit"],
        transport=fast_transport(),
        record_dir=tmp_path / "records",
        env=env_for(stub),
        config_path=tmp_path / "absent.json",
    )
    assert run.code == 0
    assert "模型：deepseek-flash（来源：环境变量 DEEPSEEK_MODEL）" in run.stdout
    assert f"服务地址：{stub.base_url}（来源：环境变量 DEEPSEEK_BASE_URL）" in run.stdout
    assert stub.request_count == 1
    assert stub.requests[0]["path"].endswith("/chat/completions")
    assert FAKE_KEY not in run.stdout
    assert FAKE_KEY not in run.stderr
    record_files = list((tmp_path / "records").glob("session-*.jsonl"))
    assert len(record_files) == 1
    assert FAKE_KEY not in record_files[0].read_text(encoding="utf-8")


# --- DTC-002（TP-002）：启动参数覆盖环境变量 ---
def test_dtc002_cli_overrides_env(stub, tmp_path: Path) -> None:
    other = stub_server.start(
        stub_server.StubPlan(turns=[stub_server.sse_turn(["参数地址回复"])], repeat_last=True)
    )
    try:
        run = drivers.run_cli(
            ["你好", "/exit"],
            transport=fast_transport(),
            record_dir=tmp_path / "records",
            env=env_for(stub),
            argv=["--model", "cli-model", "--base-url", other.base_url],
            config_path=tmp_path / "absent.json",
        )
        assert run.code == 0
        assert "模型：cli-model（来源：启动参数 --model）" in run.stdout
        assert f"服务地址：{other.base_url}（来源：启动参数 --base-url）" in run.stdout
        assert other.request_count == 1
        assert stub.request_count == 0
        assert other.last_body()["model"] == "cli-model"
    finally:
        other.close()


# --- DTC-003（TP-003）：本地未入库配置提供密钥 ---
def test_dtc003_key_from_local_config(stub, tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps({"api_key": FAKE_KEY, "model": "file-model"}, ensure_ascii=False),
        encoding="utf-8",
    )
    run = drivers.run_cli(
        ["你好", "/exit"],
        transport=fast_transport(),
        record_dir=tmp_path / "records",
        env={"DEEPSEEK_BASE_URL": stub.base_url},
        config_path=config_path,
    )
    assert run.code == 0
    assert "密钥来源：本地配置" in run.stdout
    assert "模型：file-model（来源：本地配置）" in run.stdout
    assert FAKE_KEY not in run.stdout


# --- DTC-004（TP-004）：缺密钥 → 配置错误 + 退出码 2 + 不进入循环 ---
def test_dtc004_missing_key(tmp_path: Path) -> None:
    run = drivers.run_cli(
        [],
        transport=fast_transport(),
        record_dir=tmp_path / "records",
        env={},
        config_path=tmp_path / "absent.json",
    )
    assert run.code == 2
    assert "配置错误" in run.stderr
    assert "缺少 DEEPSEEK_API_KEY" in run.stderr
    assert "下一步：设置该环境变量后重试" in run.stderr
    assert "退出码：2" in run.stderr
    assert "> " not in run.stdout  # 未出现输入提示符
    assert not (tmp_path / "records").exists()


# --- DTC-005（TP-005）：就绪输出四要素 + 无记录开关项 ---
def test_dtc005_startup_block(stub, tmp_path: Path) -> None:
    run = drivers.run_cli(
        ["/exit"],
        transport=fast_transport(),
        record_dir=tmp_path / "records",
        env=env_for(stub),
        config_path=tmp_path / "absent.json",
    )
    assert run.code == 0
    assert "模型：deepseek-flash" in run.stdout
    assert "服务地址：" in run.stdout
    assert "记录：默认开启（无开关" in run.stdout
    assert "/help" in run.stdout
    assert FAKE_KEY not in run.stdout
    assert "--record" not in run.stdout


# --- DTC-006（TP-006）：非法参数（无记录开关）→ 配置错误 + 退出码 2 ---
@pytest.mark.parametrize(
    "argv",
    [["--record", "off"], ["--base-url", "ftp://bad"]],
)
def test_dtc006_invalid_arguments(stub, tmp_path: Path, argv: list[str]) -> None:
    run = drivers.run_cli(
        [],
        transport=fast_transport(),
        record_dir=tmp_path / "records",
        env=env_for(stub),
        argv=argv,
        config_path=tmp_path / "absent.json",
    )
    assert run.code == 2
    assert "配置错误" in run.stderr
    assert "--help" in run.stderr
    assert stub.request_count == 0
    assert not (tmp_path / "records").exists()


# --- DTC-009（TP-009）：非交互管道输入 → 退出码 7，不挂起 ---
def test_dtc009_non_interactive_stdin(tmp_path: Path) -> None:
    out = drivers.TTYStringIO()
    err = drivers.TTYStringIO()
    from chat_harness import cli

    code = cli.main(
        [],
        stdin=io.StringIO("hi\n"),
        stdout=out,
        stderr=err,
        env={"DEEPSEEK_API_KEY": FAKE_KEY},
        config_path=tmp_path / "absent.json",
        record_dir=tmp_path / "records",
    )
    assert code == 7
    assert "仅支持交互模式" in err.getvalue()
    assert not (tmp_path / "records").exists()


# --- DTC-017（TP-017）：/help 内容与"无记录开关"（REQ-20261202-001 后含四会话命令） ---
def test_dtc017_help_command(stub, tmp_path: Path) -> None:
    run = drivers.run_cli(
        ["/help", "/exit"],
        transport=fast_transport(),
        record_dir=tmp_path / "records",
        env=env_for(stub),
        config_path=tmp_path / "absent.json",
    )
    assert run.code == 0
    for token in ("/help", "/reset", "/exit", "--model", "--base-url", "--help", "--new-session"):
        assert token in run.stdout
    for token in ("/new", "/list", "/switch", "/delete"):
        assert token in run.stdout
    assert "/usage" not in run.stdout
    assert "/clear" not in run.stdout
    assert "记录开关" not in run.stdout
    assert stub.request_count == 0


# --- DTC-037（TP-037）：--help 中文、覆盖三参数与三命令、关键信息不依赖颜色 ---
def test_dtc037_help_text_is_chinese_and_complete(tmp_path: Path) -> None:
    from chat_harness import cli

    out = drivers.TTYStringIO()
    err = drivers.TTYStringIO()
    code = cli.main(["--help"], stdin=drivers.ScriptedInput([]), stdout=out, stderr=err, env={})
    text = out.getvalue()
    assert code == 0
    assert "可用命令与启动参数" in text
    for token in ("/help", "/reset", "/exit", "--model", "--base-url", "--help"):
        assert token in text
    assert "\x1b[" not in text  # 无 ANSI 颜色码

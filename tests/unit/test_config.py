"""MOD-002 配置装载与来源判定（WB-001～WB-005）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from chat_harness import cli, config
from chat_harness.config import Source
from chat_harness.errors import ConfigError


def _options(model: str | None = None, base_url: str | None = None) -> cli.Options:
    return cli.Options(help=False, model=model, base_url=base_url)


def _write_config(tmp_path: Path, payload: object) -> Path:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(payload, ensure_ascii=False) if not isinstance(payload, str) else payload,
        encoding="utf-8",
    )
    return path


def _load(tmp_path: Path, *, options: cli.Options | None = None, env: dict | None = None):
    return config.load_config(
        options or _options(), env or {}, tmp_path / "absent.json"
    )


# --- WB-001：四类来源优先级矩阵（model 与 base_url 各验） ---
@pytest.mark.parametrize(
    "cli_value, env_value, file_value, expected_value, expected_source",
    [
        ("m-cli", "m-env", "m-file", "m-cli", Source.CLI),
        (None, "m-env", "m-file", "m-env", Source.ENV),
        (None, None, "m-file", "m-file", Source.FILE),
        (None, None, None, config.DEFAULT_MODEL, Source.DEFAULT),
    ],
)
def test_wb001_model_source_priority(
    tmp_path: Path,
    cli_value: str | None,
    env_value: str | None,
    file_value: str | None,
    expected_value: str,
    expected_source: Source,
) -> None:
    path = _write_config(
        tmp_path,
        {
            "api_key": "sk-file",
            **({"model": file_value} if file_value else {}),
        },
    )
    env = {"DEEPSEEK_API_KEY": "sk-env"}
    if env_value:
        env["DEEPSEEK_MODEL"] = env_value
    cfg = config.load_config(_options(model=cli_value), env, path)
    assert cfg.model == expected_value
    assert cfg.model_source is expected_source


@pytest.mark.parametrize(
    "cli_value, env_value, file_value, expected_value, expected_source",
    [
        ("http://cli/v1", "http://env/v1", "http://file/v1", "http://cli/v1", Source.CLI),
        (None, "http://env/v1", "http://file/v1", "http://env/v1", Source.ENV),
        (None, None, "http://file/v1", "http://file/v1", Source.FILE),
        (None, None, None, config.DEFAULT_BASE_URL, Source.DEFAULT),
    ],
)
def test_wb001_base_url_source_priority(
    tmp_path: Path,
    cli_value: str | None,
    env_value: str | None,
    file_value: str | None,
    expected_value: str,
    expected_source: Source,
) -> None:
    path = _write_config(
        tmp_path,
        {
            "api_key": "sk-file",
            **({"base_url": file_value} if file_value else {}),
        },
    )
    env = {"DEEPSEEK_API_KEY": "sk-env"}
    if env_value:
        env["DEEPSEEK_BASE_URL"] = env_value
    cfg = config.load_config(_options(base_url=cli_value), env, path)
    assert cfg.base_url == expected_value
    assert cfg.base_url_source is expected_source


# --- WB-002：密钥优先级 env > file；皆无则 ConfigError ---
def test_wb002_key_from_env(tmp_path: Path) -> None:
    path = _write_config(tmp_path, {"api_key": "sk-file"})
    cfg = config.load_config(_options(), {"DEEPSEEK_API_KEY": "sk-env"}, path)
    assert cfg.api_key == "sk-env"
    assert cfg.key_source is Source.ENV


def test_wb002_key_from_file(tmp_path: Path) -> None:
    path = _write_config(tmp_path, {"api_key": "sk-file"})
    cfg = config.load_config(_options(), {}, path)
    assert cfg.api_key == "sk-file"
    assert cfg.key_source is Source.FILE


def test_wb002_key_missing(tmp_path: Path) -> None:
    cfg = _load(tmp_path, env={})
    with pytest.raises(ConfigError) as exc_info:
        config.validate(cfg)
    assert exc_info.value.exit_code == 2
    assert "DEEPSEEK_API_KEY" in exc_info.value.render()


# --- WB-003：模型名/地址非法 ---
@pytest.mark.parametrize(
    "model, base_url",
    [
        ("", "https://api.deepseek.com/v1"),
        ("   ", "https://api.deepseek.com/v1"),
        ("deepseek-flash", "api.deepseek.com/v1"),
        ("deepseek-flash", "not a url"),
    ],
)
def test_wb003_invalid_values_raise_config_error(model: str, base_url: str) -> None:
    from support import drivers

    cfg = drivers.make_config(api_key="sk-x", model=model, base_url=base_url)
    with pytest.raises(ConfigError) as exc_info:
        config.validate(cfg)
    assert exc_info.value.exit_code == 2
    text = exc_info.value.render()
    assert "错误类别：配置错误" in text
    assert "下一步：" in text


# --- WB-004：本地配置损坏 / 非对象 / 不可读 ---
def test_wb004_broken_json(tmp_path: Path) -> None:
    path = _write_config(tmp_path, "{not json")
    with pytest.raises(ConfigError):
        config.read_file_config(path)
    assert path.read_text(encoding="utf-8") == "{not json"  # 未被修改


def test_wb004_non_object(tmp_path: Path) -> None:
    path = _write_config(tmp_path, ["a", "b"])
    with pytest.raises(ConfigError):
        config.read_file_config(path)


def test_wb004_unreadable_path(tmp_path: Path) -> None:
    directory = tmp_path / "config-as-dir"
    directory.mkdir()
    with pytest.raises(ConfigError):
        config.read_file_config(directory)


# --- WB-005：未知键忽略、字段缺失走下一来源 ---
def test_wb005_unknown_keys_and_missing_fields(tmp_path: Path) -> None:
    path = _write_config(
        tmp_path,
        {"api_key": "sk-file", "unknown": "ignored", "temperature": 0.3},
    )
    cfg = config.load_config(_options(), {}, path)
    assert cfg.api_key == "sk-file"
    assert cfg.model == config.DEFAULT_MODEL
    assert cfg.model_source is Source.DEFAULT
    assert cfg.base_url == config.DEFAULT_BASE_URL


def test_resolve_is_pure_and_prefers_first_non_empty() -> None:
    assert config.resolve("cli", "ENV", {"ENV": "env"}, "file", "def") == (
        "cli",
        Source.CLI,
    )
    assert config.resolve("   ", "ENV", {"ENV": "env"}, "file", "def") == (
        "env",
        Source.ENV,
    )
    assert config.resolve(None, "ENV", {"ENV": "  "}, "file", "def") == (
        "file",
        Source.FILE,
    )
    assert config.resolve(None, "ENV", {}, None, "def") == ("def", Source.DEFAULT)


def test_source_text_labels(tmp_path: Path) -> None:
    cfg = config.load_config(
        _options(model="m"),
        {"DEEPSEEK_API_KEY": "sk-x", "DEEPSEEK_BASE_URL": "http://h/v1"},
        tmp_path / "absent.json",
    )
    assert cfg.model_source_text == "启动参数 --model"
    assert cfg.base_url_source_text == "环境变量 DEEPSEEK_BASE_URL"
    assert cfg.key_source_text == "环境变量 DEEPSEEK_API_KEY"
    assert cfg.record_dir == config.DEFAULT_RECORD_DIR

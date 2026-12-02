"""配置装载与来源判定（MOD-002）。

来源优先级（设计 §12.3）：命令行 > 环境变量 > 本地配置 > 内置默认。
本文件是**默认值与来源判定的唯一来源**：改模型名/地址只需改 1 处。
密钥只进内存（`EffectiveConfig.api_key`），绝不出现在打印、记录或事件行中。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Mapping
from urllib.parse import urlsplit

from .errors import ConfigError

# --- 固定接口（需求侧冻结，名称不可改） ---
ENV_API_KEY = "DEEPSEEK_API_KEY"
ENV_MODEL = "DEEPSEEK_MODEL"
ENV_BASE_URL = "DEEPSEEK_BASE_URL"

# --- 内置默认值（唯一一处定义） ---
DEFAULT_MODEL = "deepseek-flash"
DEFAULT_BASE_URL = "https://api.deepseek.com/v1"

#: 本地未入库配置：`%USERPROFILE%\.harness\config.json`
DEFAULT_CONFIG_PATH = Path.home() / ".harness" / "config.json"
#: 记录目录（固定，无参数、无开关）
DEFAULT_RECORD_DIR = Path.home() / ".harness" / "records"
#: 会话快照目录名（与 records 同级，`%USERPROFILE%\.harness\sessions\`）
SESSIONS_DIRNAME = "sessions"
#: "上次会话"指针文件名（位于会话快照目录内，单行会话 ID）
LAST_SESSION_FILENAME = ".last-session"

_FILE_KEYS = ("api_key", "model", "base_url")


class Source(str, Enum):
    """配置来源（可在启动块区分并打印）。"""

    DEFAULT = "默认配置"
    CLI = "启动参数"
    ENV = "环境变量"
    FILE = "本地配置"


@dataclass(frozen=True)
class EffectiveConfig:
    """进程内只读的生效配置；`api_key` 仅驻内存。"""

    api_key: str
    key_source: Source
    model: str
    model_source: Source
    base_url: str
    base_url_source: Source
    record_dir: Path
    config_path: Path

    # --- 呈现用（启动块打印"来源：…"） ---
    @property
    def model_source_text(self) -> str:
        return source_text(self.model_source, ENV_MODEL, "--model")

    @property
    def base_url_source_text(self) -> str:
        return source_text(self.base_url_source, ENV_BASE_URL, "--base-url")

    @property
    def key_source_text(self) -> str:
        return source_text(self.key_source, ENV_API_KEY, None)


def source_text(source: Source, env_name: str | None, cli_flag: str | None) -> str:
    if source is Source.ENV and env_name:
        return f"环境变量 {env_name}"
    if source is Source.CLI and cli_flag:
        return f"启动参数 {cli_flag}"
    return source.value


def resolve(
    cli_value: str | None,
    env_name: str,
    env: Mapping[str, str],
    file_value: str | None,
    default: str | None,
    label: str = "",
) -> tuple[str | None, Source]:
    """四类来源判定（纯函数）：CLI > env > file > default。"""
    if cli_value is not None and str(cli_value).strip() != "":
        return str(cli_value), Source.CLI
    env_value = (env or {}).get(env_name)
    if env_value is not None and str(env_value).strip() != "":
        return str(env_value), Source.ENV
    if file_value is not None and str(file_value).strip() != "":
        return str(file_value), Source.FILE
    return default, Source.DEFAULT


def read_file_config(path: Path) -> dict[str, str]:
    """读取本地配置（可选文件）。损坏 / 非对象 / 无读权限 → `ConfigError`（退出码 2）。

    只读，绝不修改或覆盖该文件。
    """
    path = Path(path)
    if not path.exists():
        return {}
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(
            f"本地配置无法读取：{path}",
            "修正该文件的读取权限，或删除后改用环境变量",
        ) from exc
    try:
        obj = json.loads(raw)
    except ValueError as exc:
        raise ConfigError(
            f"本地配置不是合法 JSON：{path}",
            "修正该文件内容，或删除后改用环境变量",
        ) from exc
    if not isinstance(obj, dict):
        raise ConfigError(
            f"本地配置必须是 JSON 对象：{path}",
            "把该文件改为 {\"api_key\":\"…\",\"model\":\"…\",\"base_url\":\"…\"} 形态",
        )
    result: dict[str, str] = {}
    for key in _FILE_KEYS:
        value = obj.get(key)
        if isinstance(value, str) and value.strip() != "":
            result[key] = value
    return result


def load_config(
    options: object,
    env: Mapping[str, str],
    config_path: Path | None = None,
) -> EffectiveConfig:
    """按四类来源计算生效配置；不校验（校验由 `validate` 负责）。"""
    path = Path(config_path) if config_path is not None else DEFAULT_CONFIG_PATH
    file_cfg = read_file_config(path)

    model, model_source = resolve(
        getattr(options, "model", None), ENV_MODEL, env, file_cfg.get("model"),
        DEFAULT_MODEL, "model",
    )
    base_url, base_url_source = resolve(
        getattr(options, "base_url", None), ENV_BASE_URL, env,
        file_cfg.get("base_url"), DEFAULT_BASE_URL, "base_url",
    )
    api_key, key_source = resolve(
        None, ENV_API_KEY, env, file_cfg.get("api_key"), None, "api_key",
    )
    return EffectiveConfig(
        api_key=api_key or "",
        key_source=key_source,
        model=model or "",
        model_source=model_source,
        base_url=base_url or "",
        base_url_source=base_url_source,
        record_dir=DEFAULT_RECORD_DIR,
        config_path=path,
    )


def validate(cfg: EffectiveConfig) -> None:
    """生效配置校验；任何一项不合法 → `ConfigError`（退出码 2）。"""
    if not cfg.api_key or cfg.api_key.strip() == "":
        raise ConfigError("缺少 DEEPSEEK_API_KEY", "设置该环境变量后重试")
    if not cfg.model or cfg.model.strip() == "":
        raise ConfigError(
            "模型名不能为空",
            "用启动参数或环境变量DEEPSEEK_MODEL指定非空模型名（详见 harness --help）",
        )
    if not cfg.base_url or cfg.base_url.strip() == "":
        raise ConfigError(
            "服务地址不能为空",
            "用启动参数或环境变量DEEPSEEK_BASE_URL指定含协议的地址（详见 harness --help）",
        )
    parts = urlsplit(cfg.base_url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ConfigError(
            f"服务地址不可解析或缺协议：{cfg.base_url}",
            "用启动参数或环境变量DEEPSEEK_BASE_URL指定形如 http(s)://host/path 的地址"
            "（详见 harness --help）",
        )


def env_snapshot() -> Mapping[str, str]:
    """产品路径读取真实环境变量（测试可注入自建映射）。"""
    return dict(os.environ)

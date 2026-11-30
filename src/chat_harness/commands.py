"""命令表与帮助文本（MOD-009）。

`COMMANDS` 是三个控制命令的**单一来源**：`parse`（精确匹配）与 `help_text`
共用同一张表，避免帮助与实际行为漂移。

固定口径（澄清件 REQ-004 / REQ-009）：只有 `/help`、`/reset`、`/exit` 三个命令；
**不存在记录开关或删除/清理类命令**。命令区分大小写、不接受参数。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CommandSpec:
    name: str
    summary: str
    detail: str


@dataclass(frozen=True)
class Command:
    name: str


#: 三命令唯一来源（help_text 由本表生成）
COMMANDS: tuple[CommandSpec, ...] = (
    CommandSpec(
        name="/help",
        summary="列出全部命令与启动参数",
        detail="显示本帮助文本",
    ),
    CommandSpec(
        name="/reset",
        summary="清空上下文并给出确认",
        detail="上下文清空；会话记录保留；轮次统计不清零",
    ),
    CommandSpec(
        name="/exit",
        summary="正常退出并打印会话摘要",
        detail="打印轮数、累计 token 与记录文件路径，退出码 0",
    ),
)

#: 启动参数说明（与 `--help` 输出同源；参数名由一阶段设计固定）
STARTUP_ARGS: tuple[tuple[str, str], ...] = (
    ("--model NAME", "指定模型名（覆盖 DEEPSEEK_MODEL 与本地配置）"),
    ("--base-url URL", "指定模型服务地址（覆盖 DEEPSEEK_BASE_URL 与本地配置）"),
    ("--help", "显示本帮助并退出（不装载配置）"),
)

#: 固定环境变量接口（需求侧冻结名称）
ENV_VARS: tuple[tuple[str, str], ...] = (
    ("DEEPSEEK_API_KEY", "密钥（必需，只从环境变量或本地未入库配置读取）"),
    ("DEEPSEEK_MODEL", "模型名（可选）"),
    ("DEEPSEEK_BASE_URL", "模型服务地址（可选）"),
)

HELP_TITLE = "可用命令与启动参数"


def parse(line: str) -> Command | None:
    """精确匹配三命令（区分大小写、前后不接受空格或参数）。"""
    if not line:
        return None
    for spec in COMMANDS:
        if line == spec.name:
            return Command(spec.name)
    return None


def help_text() -> str:
    """中文帮助：三命令 + 三参数 + 固定环境变量，全部由上面的表生成。"""
    lines = [f"{HELP_TITLE}：", "命令："]
    for spec in COMMANDS:
        lines.append(f"  {spec.name}  {spec.summary}（{spec.detail}）")
    lines.append("启动参数：")
    for flag, description in STARTUP_ARGS:
        lines.append(f"  {flag}  {description}")
    lines.append("环境变量：")
    for name, description in ENV_VARS:
        lines.append(f"  {name}  {description}")
    lines.append("记录：默认开启（无开关）；会话结束时打印记录文件路径。")
    return "\n".join(lines)

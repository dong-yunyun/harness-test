"""命令表与帮助文本（MOD-009）。

`COMMANDS` 是全部控制命令的**单一来源**：`parse`（命令 + 参数）与 `help_text`
共用同一张表，避免帮助与实际行为漂移。

固定口径（REQ-20261202-001 变更后）：`/help`、`/reset`、`/exit`、`/new`、`/list`、
`/switch`、`/delete` 七个命令；命令区分大小写，参数由首个空白（含全角空格）切分。
不存在记录开关类命令；`/delete` 是唯一的删除入口（需二次确认）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class CommandSpec:
    name: str
    summary: str
    detail: str
    accepts_arg: bool = False
    usage: str = ""


@dataclass(frozen=True)
class Command:
    name: str
    arg: str = ""


#: 命令唯一来源（help_text 由本表生成）
COMMANDS: tuple[CommandSpec, ...] = (
    CommandSpec(
        name="/help",
        summary="列出全部命令与启动参数",
        detail="显示本帮助文本；不接受参数",
        usage="/help",
    ),
    CommandSpec(
        name="/reset",
        summary="清空上下文并立即落盘",
        detail="上下文清空并立即写入会话快照；会话记录保留；轮次统计不清零",
        usage="/reset",
    ),
    CommandSpec(
        name="/exit",
        summary="正常退出并打印会话摘要",
        detail="先落盘会话，再打印轮数、累计 token、会话与记录文件路径，退出码 0",
        usage="/exit",
    ),
    CommandSpec(
        name="/new",
        summary="新建会话并切换过去",
        detail="可带别名（无参时自动命名为 会话N）；新会话 0 轮",
        accepts_arg=True,
        usage="/new [别名]",
    ),
    CommandSpec(
        name="/list",
        summary="列出全部会话",
        detail="显示序号、当前标记、别名、会话 ID、轮次与最近使用时间",
        usage="/list",
    ),
    CommandSpec(
        name="/switch",
        summary="切换到指定会话",
        detail="参数可为序号、会话 ID 或别名；无参时打印编号列表再输入序号",
        accepts_arg=True,
        usage="/switch [序号|ID|别名]",
    ),
    CommandSpec(
        name="/delete",
        summary="删除指定会话及其记录文件",
        detail="参数可为序号、会话 ID 或别名；删除前需输入小写 y 二次确认，不可恢复",
        accepts_arg=True,
        usage="/delete [序号|ID|别名]",
    ),
)

#: 启动参数说明（与 `--help` 输出同源；参数名由设计固定）
STARTUP_ARGS: tuple[tuple[str, str], ...] = (
    ("--model NAME", "指定模型名（覆盖 DEEPSEEK_MODEL 与本地配置）"),
    ("--base-url URL", "指定模型服务地址（覆盖 DEEPSEEK_BASE_URL 与本地配置）"),
    ("--new-session", "跳过上次会话恢复，直接新建会话"),
    ("--help", "显示本帮助并退出（不装载配置）"),
)

#: 固定环境变量接口（需求侧冻结名称）
ENV_VARS: tuple[tuple[str, str], ...] = (
    ("DEEPSEEK_API_KEY", "密钥（必需，只从环境变量或本地未入库配置读取）"),
    ("DEEPSEEK_MODEL", "模型名（可选）"),
    ("DEEPSEEK_BASE_URL", "模型服务地址（可选）"),
)

HELP_TITLE = "可用命令与启动参数"

_ARG_SPLIT_RE = re.compile(r"[ \t\u3000]+")


def spec_for(name: str) -> CommandSpec | None:
    """按命令名取规格（供呈现层拼"不接受参数"提示与用法）。"""
    for spec in COMMANDS:
        if spec.name == name:
            return spec
    return None


def parse(line: str) -> Command | None:
    """按首个空白切分为"命令 + 参数"（区分大小写；参数可含空格）。"""
    if not line:
        return None
    stripped = line.rstrip(" \t\u3000\r\n")
    if not stripped:
        return None
    parts = _ARG_SPLIT_RE.split(stripped, maxsplit=1)
    name = parts[0]
    arg = parts[1].strip(" \t\u3000") if len(parts) > 1 else ""
    if spec_for(name) is None:
        return None
    return Command(name, arg)


def help_text() -> str:
    """中文帮助：命令（含用法）+ 启动参数 + 固定环境变量，全部由上表生成。"""
    lines = [f"{HELP_TITLE}：", "命令："]
    for spec in COMMANDS:
        usage = spec.usage or spec.name
        lines.append(f"  {usage}  {spec.summary}（{spec.detail}）")
    lines.append("启动参数：")
    for flag, description in STARTUP_ARGS:
        lines.append(f"  {flag}  {description}")
    lines.append("环境变量：")
    for name, description in ENV_VARS:
        lines.append(f"  {name}  {description}")
    lines.append("会话：默认恢复上次会话；快照目录与 records 同级（sessions\\）。")
    lines.append("记录：默认开启（无开关）；会话结束时打印记录文件路径；/delete 会一并删除对应记录。")
    return "\n".join(lines)

"""真实冒烟驱动（人工项的可复现执行脚本，**不是自动化测试用例**）。

用途：对真实 `deepseek-flash` 服务做一次 2 轮多轮对话冒烟，验证：
真实连通、模型名被接受、流式/降级提示、usage（若返回）、零明文、首段延迟与 token 用量。

用法（密钥**只放进子进程环境变量**，不落盘、不打印）：

    set DEEPSEEK_API_KEY=<key>        :: 仅在当前终端/子进程
    python tests/support/live_smoke.py --turns 2

执行说明：产品要求 TTY 输入（`cli.check_interactive`），Windows 命令行无 PTY，
因此脚本使用设计已声明的注入点 `cli.main(stdin=...)`；**网络传输、时钟、配置来源、
记录落盘全部走产品真实路径**（不注入 transport/clock/record_dir），TTY 守卫本身由
TC-008 覆盖。

输出：单段 JSON（已脱敏），含退出码、耗时、逐轮事件字段、token 行、摘要、记录文件
路径与行数、零明文判定。若检测到完整密钥形态泄漏，脚本**不打印原文**，只报
`leak_detected: true` 并以退出码 3 结束。
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from chat_harness import cli  # noqa: E402

#: 完整密钥形态（与 tests/support/acceptance.py 同口径）
KEY_PATTERN = re.compile(r"(?<![A-Za-z0-9_\-])sk-[A-Za-z0-9_\-]{20,}")
MASKED = "sk-****"


class ScriptedTTY:
    """自称终端的最小 stdin：按序返回脚本行，用尽后返回 EOF。"""

    def __init__(self, lines: list[str]) -> None:
        self._lines = list(lines)
        self.index = 0

    def isatty(self) -> bool:
        return True

    def readline(self) -> str:
        if self.index >= len(self._lines):
            return ""
        item = self._lines[self.index]
        self.index += 1
        return item if item.endswith("\n") else item + "\n"


def _event_fields(line: str) -> dict[str, str]:
    payload = line.split("事件：", 1)[1]
    fields: dict[str, str] = {}
    for token in payload.split():
        if "=" in token:
            key, value = token.split("=", 1)
            fields[key] = value
    return fields


def _find_record_path(stdout: str) -> Path | None:
    for line in stdout.splitlines():
        index = line.find("记录文件：")
        if index >= 0:
            raw = line[index + len("记录文件：") :]
            return Path(raw.split("（", 1)[0].strip())
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="真实 deepseek-flash 冒烟（人工项驱动）")
    parser.add_argument("--turns", type=int, default=2, help="连续问答轮数（默认 2）")
    args = parser.parse_args(argv)

    api_key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not api_key.strip():
        print(json.dumps({"error": "DEEPSEEK_API_KEY 未设置（只允许经子进程环境变量提供）"}, ensure_ascii=False))
        return 2

    questions = [
        "请用一句话说明什么是多轮对话的上下文。",
        "把它改写成适合小学生阅读的一句话。",
        "第三问：用一个词概括上面的意思。",
        "第四问：谢谢，请再说一句简短的话。",
    ][: args.turns]
    lines = questions + ["/exit"]

    stdout_buffer = io.StringIO()
    stderr_buffer = io.StringIO()
    started = time.monotonic()
    exit_code = cli.main([], stdin=ScriptedTTY(lines), stdout=stdout_buffer, stderr=stderr_buffer)
    elapsed_s = time.monotonic() - started

    stdout_raw = stdout_buffer.getvalue()
    stderr_raw = stderr_buffer.getvalue()
    record_path = _find_record_path(stdout_raw)
    record_raw = ""
    if record_path is not None and record_path.exists():
        record_raw = record_path.read_text(encoding="utf-8")

    # 零明文判定（在脱敏前的原始输出上做）：
    # ① 完整密钥形态 0 处；② 环境里的密钥值不出现在任何输出面
    leaks = {
        "stdout_pattern": KEY_PATTERN.findall(stdout_raw),
        "stderr_pattern": KEY_PATTERN.findall(stderr_raw),
        "record_pattern": KEY_PATTERN.findall(record_raw),
    }
    key_value_leak = any(api_key in text for text in (stdout_raw, stderr_raw, record_raw))

    masked_stdout = KEY_PATTERN.sub(MASKED, stdout_raw)
    masked_stderr = KEY_PATTERN.sub(MASKED, stderr_raw)
    masked_record = KEY_PATTERN.sub(MASKED, record_raw)

    events = [_event_fields(line) for line in masked_stdout.splitlines() if line.startswith("事件：")]
    token_lines = [line for line in masked_stdout.splitlines() if line.startswith("tokens:")]
    summary = next((line[line.find("会话结束：") :] for line in masked_stdout.splitlines() if "会话结束：" in line), "")
    startup = [line for line in masked_stdout.splitlines() if line.startswith(("模型：", "服务地址：", "记录："))]
    degraded_notices = masked_stdout.count("已降级为整段输出")

    record_lines = [line for line in masked_record.splitlines() if line.strip()]
    assistant_records = [json.loads(line) for line in record_lines if json.loads(line).get("role") == "assistant"]

    report = {
        "turns_requested": args.turns,
        "exit_code": exit_code,
        "elapsed_s": round(elapsed_s, 3),
        "startup": startup,
        "stderr": masked_stderr.strip().splitlines()[:6],
        "events": events,
        "token_lines": token_lines,
        "summary": summary,
        "degraded_notice_count": degraded_notices,
        "record_path": str(record_path) if record_path else None,
        "record_lines": len(record_lines),
        "record_roles": [json.loads(line).get("role") for line in record_lines],
        "record_assistant_tokens": [row.get("tokens") for row in assistant_records],
        "record_usage_status": [row.get("usageStatus") for row in assistant_records],
        "zero_plaintext": {
            "complete_key_hits": leaks,
            "key_value_leak": key_value_leak,
        },
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))

    if key_value_leak or any(leaks.values()):
        print("LEAK DETECTED：输出中出现完整密钥形态或密钥值（内容已脱敏，不打印原文）", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

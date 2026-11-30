"""验收测试辅助层（测试角色新增的测试资产，非产品功能）。

与 `tests/support/drivers.py` / `stub_server.py` 的关系：**复用它们的桩与驱动接口**，
但判定口径由测试角色独立定义（见 `test-plan.md` 第 1、4 节）：
- `run_harness`：真实 CLI + 真实 HTTP 传输 + 本地桩（`cli.main` 全链路）；
- `InProcessTransport`：进程内替身传输，按收到的 `messages` 生成回复（用于上下文/边界）；
- `CountingTransport`：包装真实传输并计数尝试次数（用于"不重试/重试 2 次"判定）；
- `events` / `token_lines`：按澄清件 §6.3、design-p2 IF-037 的**键集与格式**解析输出；
- 密钥扫描：`COMPLETE_KEY_RE` 只认"完整密钥形态"（`sk-` + 20 位以上标识符字符），
  短伪值（`sk-fake-key`）与脱敏形态（`sk-****`）不计入。

全部离线：不联网、不需要真实密钥、不产生费用，可在受限执行环境重复运行。
"""

from __future__ import annotations

import json
import re
import socket
import subprocess
from pathlib import Path
from typing import Any, Iterable

from chat_harness import lockfile
from chat_harness import transport as transport_module
from support import drivers, stub_server

#: 测试用短伪值：不是可用密钥，也不匹配"完整密钥"形态
FAKE_KEY = "sk-fake-key"
#: 首实例/第二实例提示锁文件名（design-p2 MOD-015）
LOCK_NAME = lockfile.LOCK_FILENAME

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONTROL_ROOT = PROJECT_ROOT.parent

#: "完整密钥"形态：`sk-` + 20 位以上连续标识符字符（DeepSeek 真实密钥为 32 位十六进制）。
#: 脱敏形态 `sk-****` 与短伪值均不匹配。
COMPLETE_KEY_RE = re.compile(r"(?<![A-Za-z0-9_\-])sk-[A-Za-z0-9_\-]{20,}")

_SENTINEL = object()


def fake_complete_key() -> str:
    """运行期拼一个**形如真实密钥**的伪值（避免仓库正文出现完整形态，供注入用例）。"""
    return "sk-" + "deadbeef" * 4


def assert_no_complete_key(text: str, where: str = "") -> None:
    hits = COMPLETE_KEY_RE.findall(text or "")
    assert hits == [], f"{where or '输出'}出现完整密钥形态：{hits}"


# --- 传输与运行器 ---
def offline_transport(
    *, connect: float = 2.0, attempt: float = 5.0, idle: float = 2.0
) -> transport_module.Transport:
    """真实 HTTP 传输，超时压小，保证离线用例快且稳定（产品默认值不变）。"""
    return transport_module.Transport(
        transport_module.Timeouts(connect=connect, attempt=attempt, idle=idle)
    )


class CountingTransport:
    """包装真实传输并计数 `post_json` 调用次数（判定"是否重试/重试几次"）。"""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.calls = 0
        self.urls: list[str] = []

    def post_json(self, url: str, headers: Any, payload: dict, *, clock: Any) -> Any:
        self.calls += 1
        self.urls.append(url)
        return self.inner.post_json(url, headers, payload, clock=clock)


def refused_base_url() -> str:
    """取一个当前无人监听的本地端口，构造连接必失败的地址（离线，不依赖外网）。"""
    probe = socket.socket()
    try:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    finally:
        probe.close()
    return f"http://127.0.0.1:{port}/v1"


def env_for(base_url: str, **overrides: str) -> dict[str, str]:
    env = {
        "DEEPSEEK_API_KEY": FAKE_KEY,
        "DEEPSEEK_MODEL": "deepseek-flash",
        "DEEPSEEK_BASE_URL": base_url,
    }
    env.update(overrides)
    return env


def simple_plan(*chunks: str, usage: tuple[int, int] | None = (11, 7)) -> stub_server.StubPlan:
    """默认桩剧本：每轮返回给定 SSE 段（默认两段）+ usage，重复使用。"""
    texts = list(chunks) or ["你好，", "这是验收桩回复。"]
    usage_value: Any = (
        stub_server.OMIT if usage is None else {"prompt_tokens": usage[0], "completion_tokens": usage[1]}
    )
    return stub_server.StubPlan(
        turns=[stub_server.sse_turn(texts, usage=usage_value)], repeat_last=True
    )


class Killed(BaseException):
    """模拟"进程在替换瞬间被强杀"：BaseException 不被产品的降级/兜底逻辑吞掉。"""


class CrashInput:
    """脚本化输入：给定行用尽后抛 `Killed`，模拟"就绪态等待输入时被强杀"。"""

    def __init__(self, lines: Iterable[str]) -> None:
        self._lines = [str(line) for line in lines]
        self.index = 0

    def isatty(self) -> bool:
        return True

    def readline(self) -> str:
        if self.index >= len(self._lines):
            raise Killed()
        item = self._lines[self.index]
        self.index += 1
        return item if item.endswith("\n") else item + "\n"


def run_harness(
    case_dir: Path,
    lines: Iterable[Any],
    *,
    base_url: str | None = None,
    transport: Any | None = None,
    record_dir: Path | None = None,
    env: dict[str, str] | None = None,
    argv: Iterable[str] = (),
    clock: Any | None = None,
    config_path: Path | None = None,
    replace_hook: Any = None,
    fault: Any = None,
    stdin: Any = None,
) -> drivers.CliRun:
    """以真实 `cli.main` 跑一段会话；记录目录/本地配置默认指向用例临时目录。"""
    if env is None:
        assert base_url is not None, "未显式给 env 时必须给 base_url"
        env = env_for(base_url)
    return drivers.run_cli(
        lines,
        transport=transport if transport is not None else offline_transport(),
        record_dir=Path(record_dir) if record_dir is not None else Path(case_dir) / "records",
        env=env,
        argv=list(argv),
        clock=clock,
        config_path=Path(config_path) if config_path is not None else Path(case_dir) / "absent-config.json",
        stdin=stdin,
        replace_hook=replace_hook,
        fault=fault,
    )


# --- 进程内替身传输（按请求内容生成回复） ---
class InProcessTransport:
    """实现 `post_json` 契约的替身：不联网、不写盘。

    - 默认回复 = 「历史：」+ 请求中全部 user 消息（因此"回复里出现上一轮内容"
      只在 harness 真的把历史带进 `messages` 时成立，用于 REQ-003 判定）；
    - `reply=` 可锁定回复正文（长度精确可控，用于 4000/32000 边界判定）；
    - `json_mode=True` 走整段 JSON 形态（用于流式降级判定）。
    """

    def __init__(
        self,
        *,
        reply: str | None = None,
        usage: tuple[int, int] | None = (11, 7),
        json_mode: bool = False,
    ) -> None:
        self.calls: list[dict[str, Any]] = []
        self._reply = reply
        self._usage = usage
        self._json_mode = json_mode

    def reply_for(self, payload: dict) -> str:
        if self._reply is not None:
            return self._reply
        users = [
            str(message.get("content", ""))
            for message in payload.get("messages", [])
            if message.get("role") == "user"
        ]
        return "历史：" + " | ".join(users)

    def post_json(self, url: str, headers: Any, payload: dict, *, clock: Any) -> Any:
        self.calls.append({"url": url, "payload": payload, "headers": dict(headers)})
        text = self.reply_for(payload)
        usage = None if self._usage is None else {
            "prompt_tokens": self._usage[0],
            "completion_tokens": self._usage[1],
        }
        if self._json_mode:
            obj: dict[str, Any] = {
                "choices": [{"index": 0, "message": {"role": "assistant", "content": text}}]
            }
            if usage is not None:
                obj["usage"] = usage
            return drivers.FakeResponse(
                status=200,
                content_type="application/json; charset=utf-8",
                body=json.dumps(obj, ensure_ascii=False).encode("utf-8"),
            )
        return drivers.FakeResponse(
            status=200,
            content_type="text/event-stream; charset=utf-8",
            chunks=[drivers.sse_bytes(text, usage=usage)],
        )

    @property
    def request_count(self) -> int:
        return len(self.calls)

    def last_payload(self) -> dict:
        return self.calls[-1]["payload"]

    def last_messages(self) -> list[dict]:
        return list(self.last_payload().get("messages", []))


# --- 输出解析 ---
def events(stdout: str) -> list[dict[str, str]]:
    return [drivers.event_fields(line) for line in drivers.event_lines(stdout)]


def token_lines(stdout: str) -> list[str]:
    return [line for line in stdout.splitlines() if line.startswith("tokens:")]


_IN_OUT_RE = re.compile(r"输入\s*(\d+)\s*/\s*输出\s*(\d+)")


def parse_token_line(line: str) -> dict[str, tuple[int, int]]:
    """解析 token 行：正常行有「本轮 / 累计」两组数值，缺失用量行只有「累计」一组。"""
    pairs = [(int(a), int(b)) for a, b in _IN_OUT_RE.findall(line)]
    if len(pairs) == 2:
        return {"round": pairs[0], "total": pairs[1]}
    if len(pairs) == 1:
        return {"total": pairs[0]}
    return {}


def summary_line(stdout: str) -> str:
    """退出摘要行；提示符 `> ` 可能与摘要同一行（`/exit`/EOF 时），这里去掉前缀。"""
    marker = "会话结束："
    for line in stdout.splitlines():
        index = line.find(marker)
        if index >= 0:
            return line[index:]
    raise AssertionError(f"未找到会话摘要；stdout=\n{stdout}")


# --- 记录文件 ---
def records_dir(case_dir: Path) -> Path:
    return Path(case_dir) / "records"


def record_files(directory: Path) -> list[Path]:
    directory = Path(directory)
    return sorted(directory.glob("session-*.jsonl")) if directory.exists() else []


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return drivers.read_record(Path(path))


# --- 仓库/交付件扫描 ---
_SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".venv", ".pytest-tmp"}
_SKIP_SUFFIXES = {".pyc", ".png", ".jpg", ".jpeg", ".zip", ".exe", ".dll", ".coverage"}


def git_tracked_files(root: Path = PROJECT_ROOT) -> list[Path]:
    """受版本控制文件；git 不可用时回退为文件系统遍历（扫描口径见 REQ-010）。"""
    try:
        completed = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z"],
            capture_output=True,
            timeout=30,
            check=False,
        )
        if completed.returncode == 0:
            names = [name for name in completed.stdout.decode("utf-8", "replace").split("\0") if name]
            files = [root / name for name in names]
            if files:
                return [path for path in files if path.is_file()]
    except (OSError, subprocess.SubprocessError):  # pragma: no cover - 受限环境回退
        pass
    return list(text_files(root))


def text_files(root: Path) -> Iterable[Path]:
    root = Path(root)
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in _SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() in _SKIP_SUFFIXES:
            continue
        yield path


def read_text(path: Path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:  # pragma: no cover - 读取失败按空文本处理
        return ""

"""错误类目、退出码与文案模板（MOD-004）。

唯一定义点：
- 退出码契约（设计 §3.1）：0 正常 / 1 内部错误 / 2 配置错误 / 3 鉴权失败 /
  4 网络不可达（连接阶段） / 5 模型名不被接受 / 6 限流耗尽 / 7 非交互输入 /
  8 服务端错误耗尽 / 9 超时耗尽 / 10 其它 4xx。
- 判定优先级（设计 §7.6）：连接失败 → 4；401/403 → 3；**429 → 6（永不落入 10）**；
  模型相关 4xx → 5；5xx → 8；请求已发出后超时 → 9；其它 4xx → 10。
- 三段式文案（错误类别 / 原因 / 下一步）。`next_step` 是 FP-009「下一步建议」的
  唯一来源：错误块与事件行 `error_hint` 同源同值。
"""

from __future__ import annotations

import json
from enum import Enum

# --- 退出码常量（唯一来源） ---
EXIT_OK = 0
EXIT_INTERNAL = 1
EXIT_CONFIG = 2
EXIT_AUTH = 3
EXIT_CONNECT = 4
EXIT_MODEL = 5
EXIT_RATE_LIMIT = 6
EXIT_NON_INTERACTIVE = 7
EXIT_SERVER = 8
EXIT_TIMEOUT = 9
EXIT_OTHER_4XX = 10

#: 重试上限（设计 §12.3 局限常量，不提供运行期覆盖）
MAX_RETRIES = 2
#: 退避序列：第 1 次等 1s，第 2 次等 2s
BACKOFF_SECONDS = (1.0, 2.0)

# --- 错误类别文案（中文，唯一来源） ---
CATEGORY_CONFIG = "配置错误"
CATEGORY_AUTH = "鉴权失败"
CATEGORY_RATE_LIMIT = "触发限流"
CATEGORY_NETWORK = "网络错误"
CATEGORY_TIMEOUT = "网络错误/超时"
CATEGORY_MODEL = "模型错误"
CATEGORY_SERVER = "服务端错误"
CATEGORY_REQUEST = "请求错误"
CATEGORY_INTERNAL = "内部错误"
CATEGORY_NON_INTERACTIVE = "非交互输入"


class Phase(str, Enum):
    """失败发生的阶段，决定"无状态码"时的归类。"""

    CONNECT = "connect"
    READ = "read"
    PARSE = "parse"


class AppError(Exception):
    """可判定的应用错误；携带退出码、类目、原因、下一步建议与可否重试。"""

    def __init__(
        self,
        exit_code: int,
        category: str,
        reason: str,
        next_step: str,
        retryable: bool = False,
        http_status: int | None = None,
    ) -> None:
        self.exit_code = int(exit_code)
        self.category = category
        self.reason = reason
        self.next_step = next_step
        self.retryable = bool(retryable)
        self.http_status = http_status
        #: 本轮已发生的重试次数（由 MOD-007 在失败时回填，供事件行使用）
        self.retries = 0
        super().__init__(f"{category}：{reason}")

    # --- 呈现（三段式，唯一来源） ---
    def render(self) -> str:
        return "\n".join(
            [
                f"错误类别：{self.category}",
                f"原因：{self.reason}",
                f"下一步：{self.next_step}",
                f"退出码：{self.exit_code}",
            ]
        )

    # --- 事件行条件键（与错误块同源） ---
    @property
    def error_category(self) -> str:
        return self.category

    @property
    def error_hint(self) -> str:
        return self.next_step

    def __str__(self) -> str:  # pragma: no cover - 调试用
        return f"{self.category}：{self.reason}"


class ConfigError(AppError):
    """配置错误（退出码 2）。"""

    def __init__(self, reason: str, next_step: str = "设置该环境变量后重试") -> None:
        super().__init__(EXIT_CONFIG, CATEGORY_CONFIG, reason, next_step)


class NonInteractiveError(AppError):
    """标准输入不是终端（退出码 7，不计入 REQ-006 六类）。"""

    def __init__(self) -> None:
        super().__init__(
            EXIT_NON_INTERACTIVE,
            CATEGORY_NON_INTERACTIVE,
            "仅支持交互模式，请直接在终端输入",
            "在终端中直接运行 harness",
        )


def _body_text(body: bytes | None) -> str:
    if not body:
        return ""
    if isinstance(body, str):  # 容错：调用方直接传字符串
        return body
    return body.decode("utf-8", "replace")


def extract_error_summary(body: bytes | None, limit: int = 200) -> str:
    """只提取错误摘要（错误码 / 消息首行），**不回显整段响应体**。"""
    text = _body_text(body)
    if not text:
        return ""
    summary = ""
    try:
        obj = json.loads(text)
    except (ValueError, TypeError):
        obj = None
    if isinstance(obj, dict):
        err = obj.get("error")
        if isinstance(err, dict):
            code = err.get("code") or err.get("type") or ""
            message = err.get("message") or ""
            summary = " ".join(str(part) for part in (code, message) if part)
        elif isinstance(err, str):
            summary = err
        elif obj.get("message"):
            summary = str(obj.get("message"))
    if not summary:
        summary = text.strip().splitlines()[0] if text.strip() else ""
    return summary.strip()[:limit]


def _is_model_related(status: int, body: bytes | None) -> bool:
    """模型相关 4xx：错误体明确指向模型不存在/不受支持（WB-012：摘要含 model 关键字）。

    判定只作用于 4xx，且在 401/403、429 之后（设计 §7.6 优先级），
    因此不会把鉴权失败或限流误判为模型错误。
    """
    if not (400 <= status < 500):
        return False
    summary = extract_error_summary(body).lower()
    return "model" in summary


def classify(status: int | None, body: bytes | None, phase: Phase = Phase.READ) -> AppError:
    """把一次失败归一为 `AppError`（返回而不抛）。

    判定顺序即设计 §7.6 的优先级，429 永远先于通用 4xx 兜底。
    """
    if status is None:
        if phase is Phase.CONNECT:
            return AppError(
                EXIT_CONNECT,
                CATEGORY_NETWORK,
                "未能连接模型服务",
                "检查网络与代理设置",
                retryable=False,
            )
        if phase is Phase.PARSE:
            return AppError(
                EXIT_INTERNAL,
                CATEGORY_INTERNAL,
                "响应内容无法解析",
                "重试一次；若持续发生请反馈问题",
                retryable=False,
            )
        return AppError(
            EXIT_TIMEOUT,
            CATEGORY_TIMEOUT,
            f"请求超时（已自动重试 {MAX_RETRIES} 次）",
            "检查网络与代理设置",
            retryable=True,
        )

    status = int(status)
    if status in (401, 403):
        summary = extract_error_summary(body)
        reason = "密钥无效或已失效"
        if summary:
            # 只回显错误摘要（不是响应体全文）；输出面统一经脱敏写入器
            reason = f"{reason}（{summary}）"
        return AppError(
            EXIT_AUTH,
            f"{CATEGORY_AUTH}（{status}）",
            reason,
            "检查密钥；若已轮换请使用新值",
            retryable=False,
            http_status=status,
        )
    if status == 429:
        return AppError(
            EXIT_RATE_LIMIT,
            f"{CATEGORY_RATE_LIMIT}（429）",
            f"已自动重试 {MAX_RETRIES} 次",
            "稍后重试或降低请求频率",
            retryable=True,
            http_status=status,
        )
    if _is_model_related(status, body):
        summary = extract_error_summary(body)
        reason = "服务端不接受当前模型名"
        if summary:
            reason = f"{reason}（{summary}）"
        return AppError(
            EXIT_MODEL,
            CATEGORY_MODEL,
            reason,
            "用启动参数或环境变量DEEPSEEK_MODEL改为服务端支持的模型名",
            retryable=False,
            http_status=status,
        )
    if 500 <= status <= 599:
        return AppError(
            EXIT_SERVER,
            f"{CATEGORY_SERVER}（{status}）",
            "模型服务内部错误",
            "稍后重试；若持续发生请检查服务状态",
            retryable=True,
            http_status=status,
        )
    if 400 <= status < 500:
        summary = extract_error_summary(body)
        reason = "服务端拒绝了本次请求"
        if summary:
            reason = f"{reason}（{summary}）"
        return AppError(
            EXIT_OTHER_4XX,
            f"{CATEGORY_REQUEST}（{status}）",
            reason,
            "检查模型名与服务地址配置，或稍后重试",
            retryable=False,
            http_status=status,
        )
    return AppError(
        EXIT_INTERNAL,
        CATEGORY_INTERNAL,
        f"未预期的响应状态（{status}）",
        "重试一次；若持续发生请反馈问题",
        retryable=False,
        http_status=status,
    )

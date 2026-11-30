"""统一脱敏（MOD-003）。

口径（澄清件 REQ-010）：`sk-` 前缀串输出时脱敏为 `sk-****`；允许出现已脱敏形态；
脱敏必须幂等，且不得把 `sk-****` 二次替换或把普通 "sk" 文本误替换。

`RedactingWriter` 负责跨 `write` 块边界的脱敏：一次 `write("sk-abc")` 被拆成
`"s"` + `"k-abc"` 两次写出时也不得泄漏半截密钥（WB-009）。
"""

from __future__ import annotations

import io
import re
from typing import Any

# 完整形态：`sk-` 前不是标识符字符（避免把 `risk-analysis`、`task-done` 误替换），
# 后接至少一个标识符字符。已脱敏的 `sk-****` 不匹配（`*` 不在字符集内），因此幂等；
# `sk-` 后为空也不匹配。
_KEY_RE = re.compile(r"(?<![A-Za-z0-9_\-])sk-[A-Za-z0-9_\-]+")

# 写入器需要"扣住"的尾部：可能是完整密钥，也可能是密钥的前缀（"s" / "sk"），
# 等待下一次 write 再决定，避免跨块边界泄漏。用 `\Z` 严格锚定文本末尾
# （`$` 会在结尾换行前也匹配，导致换行被吞）。
_TAIL_RE = re.compile(r"(?:sk-[A-Za-z0-9_\-]*|sk|s)\Z")

REDACTED = "sk-****"


def redact(text: str) -> str:
    """把任意文本中的完整 `sk-` 串替换为 `sk-****`（幂等）。"""
    if not text:
        return text
    return _KEY_RE.sub(REDACTED, text)


class RedactingWriter(io.TextIOBase):
    """包装写流，保证任何一次输出都不含完整密钥。

    被扣住的尾部在 `flush()` / `close()` 时必定输出（已脱敏），不会丢内容。
    """

    def __init__(self, raw_stream: Any) -> None:
        self._raw = raw_stream
        self._pending = ""

    # --- 内部 ---
    def _emit(self, text: str) -> None:
        if text:
            self._raw.write(redact(text))

    def _drain(self, text: str, *, final: bool) -> str:
        """把 `text` 中除"可能被延长"的尾部之外的内容立即输出，返回扣下的尾部。"""
        match = _TAIL_RE.search(text)
        if not match:
            self._emit(text)
            return ""
        tail = match.group(0)
        head = text[: match.start()]
        self._emit(head)
        if final:
            self._emit(tail)
            return ""
        return tail

    # --- TextIOBase ---
    def write(self, text: str) -> int:  # type: ignore[override]
        if not isinstance(text, str):
            text = str(text)
        data = self._pending + text
        self._pending = ""
        self._pending = self._drain(data, final=False)
        return len(text)

    def flush(self) -> None:
        if self._pending:
            pending, self._pending = self._pending, ""
            self._emit(pending)
        flush = getattr(self._raw, "flush", None)
        if callable(flush):
            flush()

    def close(self) -> None:
        """只冲刷（含扣住的尾部），**不关闭底层流**（本包装器不拥有该流）。"""
        if self.closed:
            return
        try:
            self.flush()
        finally:
            io.IOBase.close(self)

    @property
    def raw(self) -> Any:
        return self._raw

    # 透传其余属性（encoding / isatty / fileno / getvalue 等由底层流决定）
    def __getattr__(self, name: str) -> Any:
        return getattr(self._raw, name)

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"RedactingWriter({self._raw!r})"

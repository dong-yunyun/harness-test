"""MOD-004 错误类目、退出码与文案（WB-010～WB-014）。"""

from __future__ import annotations

import pytest

from chat_harness import errors
from chat_harness.errors import AppError, Phase, classify

MODEL_BODY = b'{"error": {"code": "model_not_found", "message": "Model Not Exist"}}'
PLAIN_BODY = b'{"error": {"code": "invalid_request", "message": "bad payload"}}'


# --- WB-010：8 条状态码 → 类目路径 ---
@pytest.mark.parametrize(
    "status, body, exit_code",
    [
        (401, b"", 3),
        (403, b"", 3),
        (429, b"", 6),
        (404, MODEL_BODY, 5),
        (500, b"", 8),
        (502, b"", 8),
        (422, PLAIN_BODY, 10),
        (400, PLAIN_BODY, 10),
    ],
)
def test_wb010_status_to_exit_code(status: int, body: bytes, exit_code: int) -> None:
    error = classify(status, body, Phase.READ)
    assert isinstance(error, AppError)
    assert error.exit_code == exit_code
    assert error.category
    assert error.reason
    assert error.next_step


# --- WB-011：429 优先于通用 4xx 兜底；401 不被兜底吞 ---
def test_wb011_rate_limit_never_falls_to_10() -> None:
    error = classify(429, PLAIN_BODY, Phase.READ)
    assert error.exit_code == 6
    assert error.exit_code != errors.EXIT_OTHER_4XX
    assert error.retryable is True


def test_wb011_auth_never_falls_to_10() -> None:
    error = classify(401, PLAIN_BODY, Phase.READ)
    assert error.exit_code == 3
    assert error.retryable is False


# --- WB-012：模型相关 4xx 识别 ---
def test_wb012_model_keyword_detected() -> None:
    assert classify(400, MODEL_BODY, Phase.READ).exit_code == 5


def test_wb012_without_model_keyword() -> None:
    assert classify(400, PLAIN_BODY, Phase.READ).exit_code == 10


# --- WB-013：连接失败不可重试；请求已发出后超时可重试 ---
def test_wb013_connect_phase() -> None:
    error = classify(None, None, Phase.CONNECT)
    assert error.exit_code == 4
    assert error.retryable is False


def test_wb013_read_timeout_phase() -> None:
    error = classify(None, None, Phase.READ)
    assert error.exit_code == 9
    assert error.retryable is True


def test_wb013_parse_phase() -> None:
    error = classify(None, None, Phase.PARSE)
    assert error.exit_code == 1


# --- WB-014：body 为 None / 非法 JSON / 超长 ---
def test_wb014_body_none() -> None:
    error = classify(400, None, Phase.READ)
    assert error.exit_code == 10
    assert "错误类别：" in error.render()


def test_wb014_body_not_json() -> None:
    error = classify(422, b"<html>oops</html>", Phase.READ)
    assert error.exit_code == 10


def test_wb014_body_too_long_only_summary() -> None:
    huge = b'{"error": {"code": "x", "message": "' + b"A" * 5000 + b'"}}'
    summary = errors.extract_error_summary(huge)
    assert len(summary) <= 200
    assert summary.startswith("x ")


# --- 三段式文案与同源字段 ---
def test_render_three_sections_and_exit_code() -> None:
    error = classify(401, b"", Phase.READ)
    text = error.render()
    assert "错误类别：鉴权失败（401）" in text
    assert "原因：" in text
    assert "下一步：" in text
    assert f"退出码：{error.exit_code}" in text


def test_error_hint_equals_next_step() -> None:
    error = classify(429, b"", Phase.READ)
    assert error.error_hint == error.next_step
    assert error.error_category == error.category


def test_config_error_shape() -> None:
    error = errors.ConfigError("缺少 DEEPSEEK_API_KEY")
    assert error.exit_code == 2
    assert error.category == "配置错误"
    assert error.next_step


def test_non_interactive_error_shape() -> None:
    error = errors.NonInteractiveError()
    assert error.exit_code == 7
    assert error.category == "非交互输入"


def test_exit_code_constants_are_distinct() -> None:
    codes = {
        errors.EXIT_INTERNAL,
        errors.EXIT_CONFIG,
        errors.EXIT_AUTH,
        errors.EXIT_CONNECT,
        errors.EXIT_MODEL,
        errors.EXIT_RATE_LIMIT,
        errors.EXIT_NON_INTERACTIVE,
        errors.EXIT_SERVER,
        errors.EXIT_TIMEOUT,
        errors.EXIT_OTHER_4XX,
    }
    assert len(codes) == 10
    assert errors.EXIT_OK == 0

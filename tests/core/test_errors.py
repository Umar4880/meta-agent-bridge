"""Unit tests for MetaError taxonomy and declarative ERROR_MAP."""

from __future__ import annotations

import pytest

from meta_agent_bridge.core.enums import Channel, Surface
from meta_agent_bridge.core.errors import (
    AuthError,
    ErrorCategory,
    MetaError,
    RateLimitError,
    WindowExpiredError,
    classify_error,
)


@pytest.mark.parametrize(
    ("surface", "code", "subcode", "http_status", "expected_cat", "expected_retry"),
    [
        (Surface.WHATSAPP, 190, None, 401, ErrorCategory.AUTH, False),
        (Surface.MESSENGER, 10, 2018278, 400, ErrorCategory.WINDOW_EXPIRED, False),
        (Surface.MESSENGER, 10, None, 403, ErrorCategory.PERMISSION, False),
        (Surface.WHATSAPP, 250, None, 403, ErrorCategory.PERMISSION, False),
        (Surface.WHATSAPP, 131047, None, 400, ErrorCategory.WINDOW_EXPIRED, False),
        (Surface.WHATSAPP, 130429, None, 429, ErrorCategory.RATE_LIMIT, True),
        (Surface.WHATSAPP, 131056, None, 429, ErrorCategory.RATE_LIMIT, True),
        (Surface.INSTAGRAM_DIRECT, 100, None, 400, ErrorCategory.INVALID_PARAM, False),
        (Surface.WHATSAPP, 131052, None, 400, ErrorCategory.MEDIA_ERROR, False),
        (Surface.WHATSAPP, 131026, None, 400, ErrorCategory.RECIPIENT_UNREACHABLE, False),
        (Surface.WHATSAPP, 131000, None, 500, ErrorCategory.TEMPORARY, True),
        (Surface.MESSENGER, None, None, 503, ErrorCategory.TEMPORARY, True),
        (Surface.INSTAGRAM_FB, 999999, None, None, ErrorCategory.UNKNOWN, False),
    ],
)
def test_classify_error(
    surface: Surface,
    code: int | None,
    subcode: int | None,
    http_status: int | None,
    expected_cat: ErrorCategory,
    expected_retry: bool,
) -> None:
    category, retryable = classify_error(surface, code, subcode, http_status)
    assert category is expected_cat
    assert retryable is expected_retry


def test_from_meta_payload_creates_convenience_subclasses() -> None:
    auth_err = MetaError.from_meta_payload(
        surface=Surface.INSTAGRAM_DIRECT,
        payload={"error": {"message": "Invalid OAuth", "code": 190, "fbtrace_id": "trace-1"}},
        http_status=401,
    )
    assert isinstance(auth_err, AuthError)
    assert auth_err.channel is Channel.INSTAGRAM
    assert auth_err.fbtrace_id == "trace-1"

    rate_err = MetaError.from_meta_payload(
        surface=Surface.WHATSAPP,
        payload={"error": {"message": "Too many calls", "code": 130429}},
        http_status=429,
        retry_after=12.5,
    )
    assert isinstance(rate_err, RateLimitError)
    assert rate_err.retryable is True
    assert rate_err.retry_after == 12.5

    win_err = MetaError.from_meta_payload(
        surface=Surface.WHATSAPP,
        payload={"error": {"message": "Re-engagement message", "code": 131047}},
        http_status=400,
    )
    assert isinstance(win_err, WindowExpiredError)
    assert win_err.retryable is False

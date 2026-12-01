"""Unit tests for constant-time HMAC verification and hub.challenge helper."""

from __future__ import annotations

import hashlib
import hmac

import pytest

from meta_agent_bridge.core.crypto import (
    require_valid_signature,
    verify_hub_challenge,
    verify_webhook_signature,
)
from meta_agent_bridge.core.enums import Channel
from meta_agent_bridge.core.errors import SignatureVerificationError


def _sign(payload: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def test_verify_webhook_signature_single_secret() -> None:
    payload = b'{"object":"whatsapp_business_account"}'
    sig = _sign(payload, "my_app_secret")
    assert verify_webhook_signature(payload, sig, "my_app_secret") is True
    assert verify_webhook_signature(payload, sig, "wrong_secret") is False


def test_verify_webhook_signature_multiple_secrets() -> None:
    payload = b'{"object":"instagram"}'
    sig = _sign(payload, "ig_app_secret")
    assert verify_webhook_signature(payload, sig, ["meta_secret", "ig_app_secret"]) is True
    assert verify_webhook_signature(payload, sig, ["meta_secret", "other"]) is False


def test_verify_webhook_signature_rejects_malformed_inputs() -> None:
    payload = b"hello"
    sig = _sign(payload, "secret")
    assert verify_webhook_signature(payload, None, "secret") is False
    assert verify_webhook_signature(payload, "", "secret") is False
    assert verify_webhook_signature(payload, "md5=" + sig[7:], "secret") is False
    assert verify_webhook_signature(payload, "sha256=deadbeef", "secret") is False
    assert verify_webhook_signature(payload, sig, "") is False
    assert verify_webhook_signature(payload, sig, []) is False


def test_require_valid_signature_raises() -> None:
    with pytest.raises(SignatureVerificationError) as exc_info:
        require_valid_signature(b"{}", "sha256=" + "0" * 64, "secret", channel=Channel.INSTAGRAM)
    assert exc_info.value.channel is Channel.INSTAGRAM
    assert exc_info.value.http_status == 401


def test_verify_hub_challenge() -> None:
    challenge = verify_hub_challenge(
        {
            "hub.mode": "subscribe",
            "hub.verify_token": "verify_123",
            "hub.challenge": "987654321",
        },
        "verify_123",
    )
    assert challenge == "987654321"

    with pytest.raises(SignatureVerificationError):
        verify_hub_challenge(
            {
                "hub.mode": "subscribe",
                "hub.verify_token": "wrong",
                "hub.challenge": "987654321",
            },
            "verify_123",
        )

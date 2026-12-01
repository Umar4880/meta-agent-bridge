"""Constant-time webhook signature verification and hub.challenge helper."""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping, Sequence

from meta_agent_bridge.core.enums import Channel
from meta_agent_bridge.core.errors import ErrorCategory, SignatureVerificationError


def verify_webhook_signature(
    payload: bytes,
    signature_header: str | None,
    app_secret: str | Sequence[str],
) -> bool:
    """Verify Meta's `X-Hub-Signature-256` header in constant time.

    Args:
        payload: Raw HTTP request body bytes.
        signature_header: Value of `X-Hub-Signature-256` (e.g. `sha256=<hex>`).
        app_secret: One secret string or a sequence of candidate secrets (for example,
            when supporting both a Meta App Secret and an Instagram App Secret).

    Returns:
        `True` if the signature matches at least one non-empty secret, else `False`.
    """
    if not signature_header:
        return False

    header = signature_header.strip()
    if not header.lower().startswith("sha256="):
        return False

    provided_hex = header[7:].strip().lower()
    if len(provided_hex) != 64:
        return False

    secrets: tuple[str, ...] = (
        (app_secret,) if isinstance(app_secret, str) else tuple(app_secret)
    )

    non_empty_secrets = [secret for secret in secrets if secret]
    if not non_empty_secrets:
        return False

    matched = False
    for secret in non_empty_secrets:
        expected_hex = hmac.new(
            secret.encode("utf-8"),
            payload,
            hashlib.sha256,
        ).hexdigest()
        # Evaluate all secrets without returning early on first match.
        if hmac.compare_digest(expected_hex, provided_hex):
            matched = True
    return matched


def require_valid_signature(
    payload: bytes,
    signature_header: str | None,
    app_secret: str | Sequence[str],
    *,
    channel: Channel = Channel.WHATSAPP,
) -> None:
    """Validate `X-Hub-Signature-256` or raise `SignatureVerificationError`.

    Args:
        payload: Raw HTTP request body bytes.
        signature_header: Value of the `X-Hub-Signature-256` header.
        app_secret: One secret or sequence of candidate secrets.
        channel: Channel context for error reporting.

    Raises:
        SignatureVerificationError: If the signature header is missing or invalid.
    """
    if not verify_webhook_signature(payload, signature_header, app_secret):
        raise SignatureVerificationError(
            category=ErrorCategory.AUTH,
            channel=channel,
            message="Webhook X-Hub-Signature-256 verification failed.",
            http_status=401,
            retryable=False,
        )


def verify_hub_challenge(
    params: Mapping[str, str],
    verify_token: str,
    *,
    channel: Channel = Channel.WHATSAPP,
) -> str:
    """Validate a Meta webhook subscription GET handshake and return `hub.challenge`.

    Args:
        params: Query parameters from the GET verification request.
        verify_token: Expected webhook verify token configured in Meta App Dashboard.
        channel: Channel context for error reporting.

    Returns:
        The `hub.challenge` string to echo back with HTTP 200.

    Raises:
        SignatureVerificationError: If mode, verify token, or challenge is invalid.
    """
    mode = params.get("hub.mode", "")
    token = params.get("hub.verify_token", "")
    challenge = params.get("hub.challenge")

    if (
        mode != "subscribe"
        or not verify_token
        or not hmac.compare_digest(token, verify_token)
        or challenge is None
    ):
        raise SignatureVerificationError(
            category=ErrorCategory.AUTH,
            channel=channel,
            message="Meta webhook hub.challenge verification failed.",
            http_status=403,
            retryable=False,
        )

    return challenge

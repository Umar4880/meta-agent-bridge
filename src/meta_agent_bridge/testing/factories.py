"""Webhook payload factories and HMAC signing helpers for tests."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any


def sign_webhook_payload(
    payload: dict[str, Any] | bytes,
    app_secret: str,
) -> tuple[bytes, str]:
    """Serialize (if needed) and sign a webhook payload with `X-Hub-Signature-256`.

    Args:
        payload: Dictionary payload or raw bytes.
        app_secret: Secret key used to compute HMAC-SHA256.

    Returns:
        Tuple of `(raw_body_bytes, signature_header_value)`.
    """
    raw_bytes = (
        payload
        if isinstance(payload, bytes)
        else json.dumps(payload, separators=(",", ":")).encode("utf-8")
    )
    digest = hmac.new(app_secret.encode("utf-8"), raw_bytes, hashlib.sha256).hexdigest()
    return raw_bytes, f"sha256={digest}"


def make_whatsapp_text_webhook(
    *,
    sender_id: str = "15551234567",
    text: str = "Hello!",
    message_id: str = "wamid.test_1",
    phone_number_id: str = "109876543210",
    timestamp: str = "1764600000",
    use_bsuid: bool = False,
) -> dict[str, Any]:
    """Build a realistic WhatsApp Cloud API text message webhook dictionary."""
    msg: dict[str, Any] = {
        "id": message_id,
        "timestamp": timestamp,
        "type": "text",
        "text": {"body": text},
    }
    contact: dict[str, Any] = {"profile": {"name": "Test User"}}
    if use_bsuid:
        msg["from_user_id"] = sender_id
        contact["user_id"] = sender_id
    else:
        msg["from"] = sender_id
        contact["wa_id"] = sender_id

    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "100000000000001",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "15550009999",
                                "phone_number_id": phone_number_id,
                            },
                            "contacts": [contact],
                            "messages": [msg],
                        },
                    }
                ],
            }
        ],
    }


def make_messenger_text_webhook(
    *,
    sender_id: str = "psid_111",
    page_id: str = "page_90001",
    text: str = "Hello Messenger!",
    message_id: str = "m_test_1",
    timestamp: int = 1764600000123,
    quick_reply_payload: str | None = None,
) -> dict[str, Any]:
    """Build a realistic Facebook Messenger webhook dictionary."""
    message: dict[str, Any] = {"mid": message_id, "text": text}
    if quick_reply_payload is not None:
        message["quick_reply"] = {"payload": quick_reply_payload}

    return {
        "object": "page",
        "entry": [
            {
                "id": page_id,
                "time": timestamp,
                "messaging": [
                    {
                        "sender": {"id": sender_id},
                        "recipient": {"id": page_id},
                        "timestamp": timestamp,
                        "message": message,
                    }
                ],
            }
        ],
    }


def make_instagram_text_webhook(
    *,
    sender_id: str = "igsid_555",
    ig_account_id: str = "ig_acct_777",
    text: str = "Hello Instagram!",
    message_id: str = "ig_test_1",
    timestamp: int = 1764600500000,
) -> dict[str, Any]:
    """Build a realistic Instagram Messaging webhook dictionary."""
    return {
        "object": "instagram",
        "entry": [
            {
                "id": ig_account_id,
                "time": timestamp // 1000,
                "messaging": [
                    {
                        "sender": {"id": sender_id},
                        "recipient": {"id": ig_account_id},
                        "timestamp": timestamp,
                        "message": {"mid": message_id, "text": text},
                    }
                ],
            }
        ],
    }

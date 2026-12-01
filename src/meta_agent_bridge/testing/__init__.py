"""Testing utilities, payload factories, and fake transport for meta-agent-bridge."""

from __future__ import annotations

from meta_agent_bridge.testing.factories import (
    make_instagram_text_webhook,
    make_messenger_text_webhook,
    make_whatsapp_text_webhook,
    sign_webhook_payload,
)
from meta_agent_bridge.testing.fake_transport import FakeMetaTransport, RecordedCall

__all__ = [
    "FakeMetaTransport",
    "RecordedCall",
    "make_instagram_text_webhook",
    "make_messenger_text_webhook",
    "make_whatsapp_text_webhook",
    "sign_webhook_payload",
]

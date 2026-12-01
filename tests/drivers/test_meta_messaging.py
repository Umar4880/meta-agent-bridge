"""Fixture-driven unit tests for MetaMessagingDriver (Messenger & both IG flavors)."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import SecretStr

from meta_agent_bridge.core.capabilities import get_capability_profile
from meta_agent_bridge.core.compiler import compile_response
from meta_agent_bridge.core.credentials import (
    InstagramDirectCredentials,
    InstagramFacebookCredentials,
    MessengerCredentials,
)
from meta_agent_bridge.core.enums import Channel, Surface
from meta_agent_bridge.core.models import (
    AgentMessageEvent,
    AgentResponse,
    AgentStatusEvent,
    Choice,
    DeliveryStatus,
    MediaType,
    OutboundMedia,
    SenderAction,
    TenantTarget,
    UnknownEvent,
)
from meta_agent_bridge.drivers.meta_messaging import MetaMessagingDriver

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"

_FORBIDDEN_TAGS = {
    "CONFIRMED_EVENT_UPDATE",
    "POST_PURCHASE_UPDATE",
    "ACCOUNT_UPDATE",
    "HUMAN_AGENT",
}


def _load_fixture(subdir: str, name: str) -> dict[str, object]:
    return json.loads((FIXTURES_DIR / subdir / name).read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_parse_messenger_batch_fixture() -> None:
    driver = MetaMessagingDriver(Surface.MESSENGER)
    events = driver.parse_webhook(_load_fixture("messenger", "messaging_batch.json"))
    assert len(events) == 4

    qr_ev, pb_ev, deliv_ev, echo_ev = events

    assert isinstance(qr_ev, AgentMessageEvent)
    assert qr_ev.channel is Channel.MESSENGER
    assert qr_ev.target.recipient_id == "psid_111"
    assert qr_ev.target.recipient_type == "psid"
    assert qr_ev.interactive_reply is not None
    assert qr_ev.interactive_reply.reply_type == "quick_reply"
    assert qr_ev.interactive_reply.id == "TRACK_ORDER"

    assert isinstance(pb_ev, AgentMessageEvent)
    assert pb_ev.interactive_reply is not None
    assert pb_ev.interactive_reply.reply_type == "button"
    assert pb_ev.interactive_reply.id == "OPEN_HELP"

    assert isinstance(deliv_ev, AgentStatusEvent)
    assert deliv_ev.status is DeliveryStatus.DELIVERED
    assert deliv_ev.message_ids == ("m_out_1", "m_out_2")

    assert isinstance(echo_ev, UnknownEvent)
    assert echo_ev.reason == "echo_message"


def test_parse_instagram_fixture() -> None:
    driver = MetaMessagingDriver(Surface.INSTAGRAM_DIRECT)
    events = driver.parse_webhook(_load_fixture("instagram", "ig_messaging.json"))
    assert len(events) == 3

    msg_ev, read_ev, story_ev = events
    assert isinstance(msg_ev, AgentMessageEvent)
    assert msg_ev.channel is Channel.INSTAGRAM
    assert msg_ev.surface is Surface.INSTAGRAM_DIRECT
    assert msg_ev.target.recipient_id == "igsid_555"
    assert msg_ev.target.recipient_type == "igsid"
    assert msg_ev.media[0].media_type is MediaType.IMAGE

    assert isinstance(read_ev, AgentStatusEvent)
    assert read_ev.status is DeliveryStatus.READ

    assert isinstance(story_ev, UnknownEvent)
    assert "story_mention" in story_ev.reason


def test_render_instagram_split_and_both_auth_flavors() -> None:
    target = TenantTarget(channel=Channel.INSTAGRAM, recipient_id="igsid_555")
    response = AgentResponse(
        text="Order ready. Ship now?",
        media=(
            OutboundMedia(
                media_type=MediaType.IMAGE,
                url="https://scontent.cdninstagram.com/item.jpg",
            ),
        ),
        choices=(Choice(id="ship", title="Ship Now"), Choice(id="hold", title="Hold")),
        actions=(SenderAction.MARK_READ, SenderAction.TYPING_ON),
    )

    fb_driver = MetaMessagingDriver(Surface.INSTAGRAM_FB)
    fb_creds = InstagramFacebookCredentials(
        access_token=SecretStr("fb-tok"),
        page_id="page_90001",
        ig_account_id="ig_acct_777",
    )
    fb_plan = compile_response(response, get_capability_profile(Surface.INSTAGRAM_FB), target)
    fb_specs = [fb_driver.render_step(s, target, fb_creds) for s in fb_plan.steps]
    assert [s.path for s in fb_specs] == ["page_90001/messages"] * 4

    ig_driver = MetaMessagingDriver(Surface.INSTAGRAM_DIRECT)
    ig_creds = InstagramDirectCredentials(
        access_token=SecretStr("IGA-tok"),
        ig_account_id="ig_acct_777",
    )
    ig_plan = compile_response(response, get_capability_profile(Surface.INSTAGRAM_DIRECT), target)
    ig_specs = [ig_driver.render_step(s, target, ig_creds) for s in ig_plan.steps]
    assert [s.path for s in ig_specs] == ["ig_acct_777/messages"] * 4

    # Verify sender actions, media attachment, and quick replies are split across requests
    assert ig_specs[0].json_body == {
        "recipient": {"id": "igsid_555"},
        "sender_action": "mark_seen",
    }
    assert ig_specs[1].json_body == {
        "recipient": {"id": "igsid_555"},
        "sender_action": "typing_on",
    }
    assert ig_specs[2].json_body is not None
    assert "quick_replies" not in ig_specs[2].json_body["message"]
    assert ig_specs[2].json_body["message"]["attachment"]["type"] == "image"

    assert ig_specs[3].json_body is not None
    assert ig_specs[3].json_body["message"]["text"] == "Order ready. Ship now?"
    assert len(ig_specs[3].json_body["message"]["quick_replies"]) == 2
    assert ig_specs[3].json_body["messaging_type"] == "RESPONSE"

    # Never emit deprecated 2026 tags or automatic HUMAN_AGENT tag
    for spec in fb_specs + ig_specs:
        body = spec.json_body or {}
        assert body.get("tag") not in _FORBIDDEN_TAGS
        assert body.get("messaging_type") != "MESSAGE_TAG"


def test_render_messenger_text_and_extract_message_id() -> None:
    driver = MetaMessagingDriver(Surface.MESSENGER)
    creds = MessengerCredentials(access_token=SecretStr("ms-tok"), page_id="page_1")
    target = TenantTarget(channel=Channel.MESSENGER, recipient_id="psid_1")
    plan = compile_response(
        AgentResponse(text="Hello Messenger!"),
        get_capability_profile(Surface.MESSENGER),
        target,
    )
    spec = driver.render_step(plan.steps[0], target, creds)
    assert spec.path == "page_1/messages"
    assert spec.json_body == {
        "messaging_type": "RESPONSE",
        "recipient": {"id": "psid_1"},
        "message": {"text": "Hello Messenger!"},
    }
    assert driver.extract_message_id({"message_id": "mid.123"}) == "mid.123"

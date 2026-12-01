"""Fixture-driven unit tests for WhatsAppDriver."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import SecretStr

from meta_agent_bridge.core.capabilities import get_capability_profile
from meta_agent_bridge.core.compiler import compile_response
from meta_agent_bridge.core.credentials import WhatsAppCredentials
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
from meta_agent_bridge.drivers.whatsapp import WhatsAppDriver

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "whatsapp"


def _load_fixture(name: str) -> dict[str, object]:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_parse_whatsapp_text_fixture() -> None:
    driver = WhatsAppDriver()
    events = driver.parse_webhook(_load_fixture("text_message.json"))
    assert len(events) == 1
    ev = events[0]
    assert isinstance(ev, AgentMessageEvent)
    assert ev.channel is Channel.WHATSAPP
    assert ev.target.recipient_id == "15551234567"
    assert ev.target.recipient_type == "phone"
    assert ev.target.tenant_id == "109876543210"
    assert ev.text == "Hello support!"


def test_parse_whatsapp_bsuid_fixture() -> None:
    driver = WhatsAppDriver()
    events = driver.parse_webhook(_load_fixture("bsuid_interactive.json"))
    assert len(events) == 1
    ev = events[0]
    assert isinstance(ev, AgentMessageEvent)
    assert ev.target.recipient_id == "US.13491208655302741918"
    assert ev.target.recipient_type == "bsuid"
    assert ev.target.bsuid == "US.13491208655302741918"
    assert ev.target.username == "@jordan_wa"
    assert ev.interactive_reply is not None
    assert ev.interactive_reply.id == "confirm_order"
    assert ev.interactive_reply.reply_type == "button"


def test_parse_whatsapp_media_status_and_unknown_fixture() -> None:
    driver = WhatsAppDriver()
    events = driver.parse_webhook(_load_fixture("media_status_unknown.json"))
    assert len(events) == 3

    media_ev, unknown_ev, status_ev = events
    assert isinstance(media_ev, AgentMessageEvent)
    assert media_ev.media[0].media_type is MediaType.IMAGE
    assert media_ev.media[0].media_id == "9988776655"
    assert media_ev.text == "Receipt photo"

    assert isinstance(unknown_ev, UnknownEvent)
    assert unknown_ev.channel is Channel.WHATSAPP
    assert "future_meta_widget" in unknown_ev.reason

    assert isinstance(status_ev, AgentStatusEvent)
    assert status_ev.status is DeliveryStatus.FAILED
    assert status_ev.error_code == 131047
    assert status_ev.message_ids == ("wamid.OUT1",)


def test_render_whatsapp_bsuid_typing_and_interactive() -> None:
    driver = WhatsAppDriver()
    profile = get_capability_profile(Surface.WHATSAPP)
    creds = WhatsAppCredentials(access_token=SecretStr("tok"), phone_number_id="109876543210")

    bsuid_target = TenantTarget(
        channel=Channel.WHATSAPP,
        recipient_id="US.13491208655302741918",
        recipient_type="bsuid",
    )
    plan = compile_response(
        AgentResponse(
            text="Choose an option",
            actions=(SenderAction.TYPING_ON,),
            reply_to_message_id="wamid.IN1",
            choices=(Choice(id="a", title="Yes"), Choice(id="b", title="No")),
        ),
        profile,
        bsuid_target,
    )

    specs = [driver.render_step(step, bsuid_target, creds) for step in plan.steps]
    assert len(specs) == 2

    typing_body = specs[0].json_body
    assert typing_body is not None
    assert typing_body["status"] == "read"
    assert typing_body["message_id"] == "wamid.IN1"
    assert typing_body["typing_indicator"] == {"type": "text"}

    btn_body = specs[1].json_body
    assert btn_body is not None
    assert btn_body["recipient"] == "US.13491208655302741918"
    assert "to" not in btn_body
    assert btn_body["type"] == "interactive"
    assert btn_body["interactive"]["type"] == "button"


def test_render_whatsapp_phone_list_and_media() -> None:
    driver = WhatsAppDriver()
    profile = get_capability_profile(Surface.WHATSAPP)
    creds = WhatsAppCredentials(access_token=SecretStr("tok"), phone_number_id="109876543210")
    phone_target = TenantTarget(channel=Channel.WHATSAPP, recipient_id="+15551234567")

    rows = tuple(
        Choice(id=f"r{i}", title=f"Item {i}", description=f"Desc {i}", section="Catalog")
        for i in range(4)
    )
    plan = compile_response(
        AgentResponse(
            text="Pick item",
            media=(
                OutboundMedia(
                    media_type=MediaType.DOCUMENT,
                    url="https://example.com/a.pdf",
                    filename="a.pdf",
                ),
            ),
            choices=rows,
            list_button_text="Menu",
        ),
        profile,
        phone_target,
    )

    specs = [driver.render_step(step, phone_target, creds) for step in plan.steps]
    assert len(specs) == 2
    assert specs[0].json_body is not None
    assert specs[0].json_body["to"] == "+15551234567"
    assert specs[0].json_body["document"]["filename"] == "a.pdf"

    assert specs[1].json_body is not None
    assert specs[1].json_body["interactive"]["type"] == "list"
    assert specs[1].json_body["interactive"]["action"]["button"] == "Menu"
    assert specs[1].json_body["interactive"]["action"]["sections"][0]["title"] == "Catalog"

    assert driver.extract_message_id({"messages": [{"id": "wamid.SENT"}]}) == "wamid.SENT"

"""End-to-end tests for SocialBridge and testing utilities."""

from __future__ import annotations

import httpx
import pytest
from pydantic import SecretStr

from meta_agent_bridge import (
    AgentMessageEvent,
    AgentResponse,
    Channel,
    Choice,
    ErrorCategory,
    InstagramDirectCredentials,
    MediaType,
    MetaError,
    OutboundMedia,
    SenderAction,
    SignatureVerificationError,
    SocialBridge,
    Surface,
    UnknownEvent,
    WhatsAppCredentials,
)
from meta_agent_bridge.testing import (
    FakeMetaTransport,
    make_instagram_text_webhook,
    make_messenger_text_webhook,
    make_whatsapp_text_webhook,
    sign_webhook_payload,
)


async def test_parse_webhook_enforces_hmac_by_default_and_supports_multi_secrets() -> None:
    bridge = SocialBridge(transport=FakeMetaTransport())

    raw_wa, sig_wa = sign_webhook_payload(
        make_whatsapp_text_webhook(sender_id="US.13491208655302741918", use_bsuid=True),
        "wa-secret",
    )

    with pytest.raises(SignatureVerificationError):
        bridge.parse_webhook(raw_wa, signature=sig_wa, app_secret="wrong")

    with pytest.raises(SignatureVerificationError):
        bridge.parse_webhook(raw_wa, signature=sig_wa, app_secret=None)

    events = bridge.parse_webhook(raw_wa, signature=sig_wa, app_secret="wa-secret")
    assert len(events) == 1
    assert isinstance(events[0], AgentMessageEvent)
    assert events[0].target.recipient_type == "bsuid"

    raw_ig, sig_ig = sign_webhook_payload(make_instagram_text_webhook(), "ig-only-secret")
    ig_events = bridge.parse_webhook(
        raw_ig,
        signature=sig_ig,
        app_secret=["meta-secret", "ig-only-secret"],
        surface=Surface.INSTAGRAM_DIRECT,
    )
    assert len(ig_events) == 1
    assert isinstance(ig_events[0], AgentMessageEvent)
    assert ig_events[0].channel is Channel.INSTAGRAM
    assert ig_events[0].surface is Surface.INSTAGRAM_DIRECT


async def test_parse_webhook_unknown_fallbacks_and_challenge() -> None:
    bridge = SocialBridge(transport=FakeMetaTransport())

    assert (
        bridge.verify_challenge(
            {"hub.mode": "subscribe", "hub.verify_token": "tok", "hub.challenge": "ch_1"},
            "tok",
        )
        == "ch_1"
    )

    bad_json_events = bridge.parse_webhook(b"{bad json", verify_signature=False)
    assert len(bad_json_events) == 1
    assert isinstance(bad_json_events[0], UnknownEvent)
    assert bad_json_events[0].reason == "invalid_json_payload"

    unknown_obj_events = bridge.parse_webhook(
        b'{"object":"threads","entry":[]}',
        verify_signature=False,
    )
    assert len(unknown_obj_events) == 1
    assert isinstance(unknown_obj_events[0], UnknownEvent)
    assert "threads" in unknown_obj_events[0].reason

    ms_raw, ms_sig = sign_webhook_payload(make_messenger_text_webhook(), "ms-sec")
    ms_events = bridge.parse_webhook(ms_raw, signature=ms_sig, app_secret="ms-sec")
    assert isinstance(ms_events[0], AgentMessageEvent)
    assert ms_events[0].channel is Channel.MESSENGER


async def test_send_and_resumable_send_plan() -> None:
    fake = FakeMetaTransport()
    bridge = SocialBridge(transport=fake)
    creds = InstagramDirectCredentials(
        access_token=SecretStr("IGA-secret"),
        ig_account_id="ig_acct_777",
    )

    raw_ig, sig_ig = sign_webhook_payload(make_instagram_text_webhook(), "sec")
    inbound = bridge.parse_webhook(
        raw_ig,
        signature=sig_ig,
        app_secret="sec",
        surface=Surface.INSTAGRAM_DIRECT,
    )[0]
    assert isinstance(inbound, AgentMessageEvent)

    response = AgentResponse(
        text="Here is your invoice. Pay now?",
        media=(
            OutboundMedia(
                media_type=MediaType.IMAGE,
                url="https://scontent.cdninstagram.com/inv.png",
            ),
        ),
        choices=(Choice(id="pay", title="Pay"), Choice(id="later", title="Later")),
        actions=(SenderAction.MARK_READ,),
    )

    plan = bridge.compile(response, inbound.target, creds)
    assert len(plan.steps) == 3

    # Step 1 succeeds, Step 2 hits an ambiguous network timeout -> status="unknown"
    fake.enqueue_response({"message_id": "mid.step1"})
    fake.enqueue_error(
        MetaError(
            category=ErrorCategory.NETWORK,
            channel=Channel.INSTAGRAM,
            message="ReadTimeout",
            retryable=True,
            delivery_ambiguous=True,
        )
    )

    partial = await bridge.send_plan(plan, creds)
    assert partial.succeeded is False
    assert len(partial.results) == 2
    assert partial.results[0].status == "sent"
    assert partial.results[1].status == "unknown"
    assert partial.failed_step_id == plan.steps[1].step_id

    # Resume from the failed/unknown step: executes only steps 2 & 3 (no duplicate step 1!)
    resumed = await bridge.send_plan(plan, creds, resume_from=partial.failed_step_id)
    assert resumed.succeeded is True
    assert len(resumed.results) == 2
    assert resumed.results[0].step_id == plan.steps[1].step_id
    assert resumed.results[1].step_id == plan.steps[2].step_id
    assert len(fake.calls) == 4  # 2 initial calls + 2 resumed calls


async def test_send_with_httpx_mock_transport_and_validation_guards() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == httpx.URL("https://graph.facebook.com/v27.0/pn_1/messages")
        return httpx.Response(200, json={"messages": [{"id": "wamid.ok"}]})

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client,
        SocialBridge(client=client) as bridge,
    ):
        wa_creds = WhatsAppCredentials(access_token=SecretStr("tok"), phone_number_id="pn_1")
        ig_creds = InstagramDirectCredentials(access_token=SecretStr("tok"), ig_account_id="ig_1")

        raw_wa, sig_wa = sign_webhook_payload(make_whatsapp_text_webhook(), "wa-sec")
        ev = bridge.parse_webhook(raw_wa, signature=sig_wa, app_secret="wa-sec")[0]
        assert isinstance(ev, AgentMessageEvent)

        result = await bridge.send(AgentResponse(text="Hi back!"), ev.target, wa_creds)
        assert result.succeeded is True
        assert result.external_message_ids == ("wamid.ok",)

        plan = bridge.compile(AgentResponse(text="Hi"), ev.target, wa_creds)
        with pytest.raises(MetaError) as mismatch_err:
            await bridge.send_plan(plan, ig_creds)
        assert mismatch_err.value.category is ErrorCategory.INVALID_PARAM

        with pytest.raises(MetaError) as bad_step_err:
            await bridge.send_plan(plan, wa_creds, resume_from="nonexistent_step")
        assert bad_step_err.value.category is ErrorCategory.INVALID_PARAM

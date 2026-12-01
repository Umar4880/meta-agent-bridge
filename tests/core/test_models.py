"""Unit tests for canonical core models, JSON round-trips, and sans-I/O boundaries."""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime

import pytest
from pydantic import SecretStr, ValidationError

from meta_agent_bridge.core.capabilities import CAPABILITY_PROFILES
from meta_agent_bridge.core.compiler import compile_response
from meta_agent_bridge.core.credentials import (
    InstagramDirectCredentials,
    InstagramFacebookCredentials,
    MessengerCredentials,
    WhatsAppCredentials,
)
from meta_agent_bridge.core.enums import Channel, Surface
from meta_agent_bridge.core.errors import ErrorCategory, RateLimitError
from meta_agent_bridge.core.models import (
    AgentEventAdapter,
    AgentMessageEvent,
    AgentResponse,
    AgentStatusEvent,
    CompiledPlan,
    DeliveryStatus,
    DispatchResult,
    InboundMedia,
    InteractiveReply,
    MediaType,
    StepResult,
    TenantTarget,
    UnknownEvent,
)


def test_events_json_round_trip() -> None:
    ts = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    target = TenantTarget(
        channel=Channel.WHATSAPP,
        recipient_id="US.13491208655302741918",
        recipient_type="bsuid",
        tenant_id="123456",
        bsuid="US.13491208655302741918",
    )
    msg_event = AgentMessageEvent(
        event_id="evt_msg_1",
        channel=Channel.WHATSAPP,
        surface=Surface.WHATSAPP,
        target=target,
        message_id="wamid.1",
        timestamp=ts,
        text="Hello!",
        media=(InboundMedia(media_type=MediaType.IMAGE, media_id="med_1"),),
        interactive_reply=InteractiveReply(reply_type="button", id="btn_yes", title="Yes"),
        raw={"entry": []},
    )
    status_event = AgentStatusEvent(
        event_id="evt_stat_1",
        channel=Channel.MESSENGER,
        surface=Surface.MESSENGER,
        target=TenantTarget(channel=Channel.MESSENGER, recipient_id="psid_1", tenant_id="page_1"),
        status=DeliveryStatus.READ,
        message_ids=("mid.1", "mid.2"),
        timestamp=ts,
        raw={},
    )
    unknown_event = UnknownEvent(
        event_id="evt_unk_1",
        channel=Channel.INSTAGRAM,
        surface=Surface.INSTAGRAM_DIRECT,
        reason="unsupported_field",
        raw={"foo": "bar"},
    )

    for event in (msg_event, status_event, unknown_event):
        dumped = event.model_dump_json()
        restored = AgentEventAdapter.validate_json(dumped)
        assert restored == event
        assert restored.schema_version == "1.0"


def test_compiled_plan_and_dispatch_result_round_trip() -> None:
    profile = CAPABILITY_PROFILES[Surface.WHATSAPP]
    target = TenantTarget(channel=Channel.WHATSAPP, recipient_id="+15551234567", tenant_id="pn_1")
    plan = compile_response(AgentResponse(text="Ping"), profile, target)
    restored_plan = CompiledPlan.model_validate_json(plan.model_dump_json())
    assert restored_plan == plan

    err = RateLimitError(
        category=ErrorCategory.RATE_LIMIT,
        channel=Channel.WHATSAPP,
        message="Slow down",
        code=130429,
        http_status=429,
        retryable=True,
        retry_after=5.0,
    )
    dispatch = DispatchResult(
        plan_id=plan.plan_id,
        surface=Surface.WHATSAPP,
        channel=Channel.WHATSAPP,
        results=(
            StepResult(step_id=plan.steps[0].step_id, status="failed", error=err),
        ),
    )
    restored_dispatch = DispatchResult.model_validate_json(dispatch.model_dump_json())
    assert restored_dispatch.succeeded is False
    assert restored_dispatch.failed_step_id == plan.steps[0].step_id
    restored_err = restored_dispatch.results[0].error
    assert isinstance(restored_err, RateLimitError)
    assert restored_err.retry_after == 5.0


def test_credentials_redact_secrets_and_route_hosts() -> None:
    wa = WhatsAppCredentials(access_token=SecretStr("secret-wa"), phone_number_id="1001")
    ms = MessengerCredentials(access_token=SecretStr("secret-ms"), page_id="2002")
    ig_fb = InstagramFacebookCredentials(
        access_token=SecretStr("secret-igfb"), page_id="2002", ig_account_id="3003"
    )
    ig_dir = InstagramDirectCredentials(
        access_token=SecretStr("secret-igdir"),
        ig_account_id="3003",
    )

    assert wa.base_url == "https://graph.facebook.com/v27.0"
    assert ms.base_url == "https://graph.facebook.com/v27.0"
    assert ig_fb.base_url == "https://graph.facebook.com/v27.0"
    assert ig_fb.channel is Channel.INSTAGRAM
    assert ig_dir.base_url == "https://graph.instagram.com/v27.0"
    assert ig_dir.channel is Channel.INSTAGRAM

    for cred, secret_val in (
        (wa, "secret-wa"),
        (ms, "secret-ms"),
        (ig_fb, "secret-igfb"),
        (ig_dir, "secret-igdir"),
    ):
        assert secret_val not in repr(cred)
        assert secret_val not in str(cred)

    with pytest.raises(ValidationError):
        WhatsAppCredentials(
            access_token=SecretStr("x"),
            phone_number_id="1001",
            api_version="27.0",
        )


def test_core_has_zero_httpx_or_driver_imports() -> None:
    code = (
        "import sys; "
        "import meta_agent_bridge.core; "
        "assert 'httpx' not in sys.modules; "
        "assert not any(m.startswith('meta_agent_bridge.transport') for m in sys.modules); "
        "assert not any(m.startswith('meta_agent_bridge.drivers') for m in sys.modules)"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr

"""Unit tests for ResponseCompiler across Meta surface capability profiles."""

from __future__ import annotations

import pytest

from meta_agent_bridge.core.capabilities import get_capability_profile
from meta_agent_bridge.core.compiler import compile_response
from meta_agent_bridge.core.enums import Channel, Surface
from meta_agent_bridge.core.errors import ErrorCategory, MetaError
from meta_agent_bridge.core.models import (
    ActionStep,
    AgentResponse,
    ButtonsStep,
    Choice,
    ListStep,
    MediaStep,
    MediaType,
    OutboundMedia,
    SenderAction,
    TenantTarget,
    TextStep,
)


def test_whatsapp_text_chunking_and_determinism() -> None:
    profile = get_capability_profile(Surface.WHATSAPP)
    target = TenantTarget(channel=Channel.WHATSAPP, recipient_id="+15550001111")
    long_text = ("word " * 1000).strip()
    response = AgentResponse(text=long_text)

    plan1 = compile_response(response, profile, target)
    plan2 = compile_response(response, profile, target)
    assert plan1 == plan2
    assert len(plan1.steps) == 2
    assert all(isinstance(step, TextStep) for step in plan1.steps)
    assert all(len(step.text) <= 4096 for step in plan1.steps if isinstance(step, TextStep))


def test_whatsapp_choices_map_to_buttons_then_list() -> None:
    profile = get_capability_profile(Surface.WHATSAPP)
    target = TenantTarget(channel=Channel.WHATSAPP, recipient_id="+15550001111")

    three = tuple(Choice(id=f"c{i}", title=f"Option {i}") for i in range(3))
    plan_btn = compile_response(AgentResponse(text="Pick one", choices=three), profile, target)
    assert len(plan_btn.steps) == 1
    assert isinstance(plan_btn.steps[0], ButtonsStep)
    assert plan_btn.steps[0].body == "Pick one"

    five = tuple(Choice(id=f"c{i}", title=f"Option {i}") for i in range(5))
    plan_list = compile_response(
        AgentResponse(text="Pick from list", choices=five, list_button_text="Browse"),
        profile,
        target,
    )
    assert len(plan_list.steps) == 1
    assert isinstance(plan_list.steps[0], ListStep)
    assert plan_list.steps[0].button_text == "Browse"
    assert len(plan_list.steps[0].rows) == 5


def test_instagram_splits_media_and_quick_replies() -> None:
    profile = get_capability_profile(Surface.INSTAGRAM_DIRECT)
    target = TenantTarget(channel=Channel.INSTAGRAM, recipient_id="igsid_999")
    response = AgentResponse(
        text="Here is your receipt. Confirm?",
        media=(OutboundMedia(media_type=MediaType.IMAGE, url="https://example.com/a.png"),),
        choices=(
            Choice(id="confirm", title="Confirm"),
            Choice(id="cancel", title="Cancel"),
        ),
    )

    plan = compile_response(response, profile, target)
    assert [type(s) for s in plan.steps] == [MediaStep, ButtonsStep]
    assert isinstance(plan.steps[1], ButtonsStep)
    assert plan.steps[1].body == "Here is your receipt. Confirm?"


def test_whatsapp_couples_typing_and_mark_read() -> None:
    profile = get_capability_profile(Surface.WHATSAPP)
    target = TenantTarget(channel=Channel.WHATSAPP, recipient_id="+15550001111")
    response = AgentResponse(
        text="Working on it",
        actions=(SenderAction.MARK_READ, SenderAction.TYPING_ON, SenderAction.TYPING_OFF),
        reply_to_message_id="wamid.incoming",
    )

    plan = compile_response(response, profile, target)
    action_steps = [s for s in plan.steps if isinstance(s, ActionStep)]
    assert len(action_steps) == 1
    assert action_steps[0].action is SenderAction.TYPING_ON
    assert action_steps[0].target_message_id == "wamid.incoming"


def test_messenger_keeps_separate_sender_actions() -> None:
    profile = get_capability_profile(Surface.MESSENGER)
    target = TenantTarget(channel=Channel.MESSENGER, recipient_id="psid_123")
    response = AgentResponse(
        text="Done",
        actions=(SenderAction.MARK_READ, SenderAction.TYPING_ON, SenderAction.TYPING_OFF),
    )

    plan = compile_response(response, profile, target)
    action_steps = [s for s in plan.steps if isinstance(s, ActionStep)]
    assert [s.action for s in action_steps] == [
        SenderAction.MARK_READ,
        SenderAction.TYPING_ON,
        SenderAction.TYPING_OFF,
    ]


def test_compiler_rejects_limit_violations_and_empty_responses() -> None:
    ig_profile = get_capability_profile(Surface.INSTAGRAM_FB)
    ig_target = TenantTarget(channel=Channel.INSTAGRAM, recipient_id="igsid_1")

    too_many = tuple(Choice(id=f"c{i}", title=f"Opt {i}") for i in range(14))
    with pytest.raises(MetaError) as exc_info:
        compile_response(AgentResponse(text="Hi", choices=too_many), ig_profile, ig_target)
    assert exc_info.value.category is ErrorCategory.INVALID_PARAM

    too_long_title = (Choice(id="ok", title="This title is definitely over twenty chars"),)
    with pytest.raises(MetaError) as exc_info2:
        compile_response(AgentResponse(text="Hi", choices=too_long_title), ig_profile, ig_target)
    assert exc_info2.value.category is ErrorCategory.INVALID_PARAM

    with pytest.raises(MetaError) as exc_info3:
        compile_response(AgentResponse(), ig_profile, ig_target)
    assert exc_info3.value.category is ErrorCategory.INVALID_PARAM

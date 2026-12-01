"""Pure sans-I/O compiler transforming AgentResponse into CompiledPlan."""

from __future__ import annotations

from collections.abc import Sequence

from meta_agent_bridge.core.capabilities import CapabilityProfile
from meta_agent_bridge.core.errors import ErrorCategory, MetaError
from meta_agent_bridge.core.models import (
    ActionStep,
    AgentResponse,
    ButtonsStep,
    Choice,
    CompiledPlan,
    CompiledStep,
    ListStep,
    MediaStep,
    SenderAction,
    TenantTarget,
    TextStep,
    make_deterministic_id,
)

_DEFAULT_CHOICES_BODY = "Choose an option:"


def _chunk_text(text: str, max_length: int) -> list[str]:
    """Split text into chunks of at most `max_length` characters on clean boundaries."""
    if not text:
        return []
    if max_length <= 0:
        return [text]

    chunks: list[str] = []
    remaining = text
    while len(remaining) > max_length:
        window = remaining[:max_length]
        split_at = -1
        for separator in ("\n\n", "\n", " "):
            idx = window.rfind(separator)
            if idx > 0:
                split_at = idx
                break

        if split_at > 0:
            head = remaining[:split_at].rstrip()
            tail = remaining[split_at:].lstrip()
            if head:
                chunks.append(head)
                remaining = tail
                continue

        chunks.append(remaining[:max_length])
        remaining = remaining[max_length:]

    if remaining:
        chunks.append(remaining)
    return chunks


def _validate_choice_limits(
    choices: Sequence[Choice],
    *,
    profile: CapabilityProfile,
    use_list: bool,
) -> None:
    """Validate choice labels, IDs, descriptions, and counts against `CapabilityProfile`."""
    if use_list:
        if len(choices) > profile.max_list_rows:
            raise MetaError(
                category=ErrorCategory.INVALID_PARAM,
                channel=profile.channel,
                message=(
                    f"{profile.surface.value} supports at most {profile.max_list_rows} "
                    f"list rows, got {len(choices)}."
                ),
            )
        sections = {choice.section or "Options" for choice in choices}
        if len(sections) > profile.max_list_sections:
            raise MetaError(
                category=ErrorCategory.INVALID_PARAM,
                channel=profile.channel,
                message=(
                    f"{profile.surface.value} supports at most {profile.max_list_sections} "
                    f"list sections, got {len(sections)}."
                ),
            )
        for choice in choices:
            if len(choice.title) > profile.max_list_row_title_length:
                raise MetaError(
                    category=ErrorCategory.INVALID_PARAM,
                    channel=profile.channel,
                    message=(
                        f"List row title {choice.title!r} exceeds "
                        f"{profile.max_list_row_title_length} characters."
                    ),
                )
            if len(choice.id) > profile.max_list_row_id_length:
                raise MetaError(
                    category=ErrorCategory.INVALID_PARAM,
                    channel=profile.channel,
                    message=(
                        f"List row id exceeds {profile.max_list_row_id_length} characters."
                    ),
                )
            if (
                choice.description is not None
                and len(choice.description) > profile.max_list_row_description_length
            ):
                raise MetaError(
                    category=ErrorCategory.INVALID_PARAM,
                    channel=profile.channel,
                    message=(
                        f"List row description exceeds "
                        f"{profile.max_list_row_description_length} characters."
                    ),
                )
        return

    max_buttons = (
        profile.max_reply_buttons
        if profile.max_reply_buttons > 0
        else profile.max_quick_replies
    )
    if len(choices) > max_buttons:
        raise MetaError(
            category=ErrorCategory.INVALID_PARAM,
            channel=profile.channel,
            message=(
                f"{profile.surface.value} supports at most {max_buttons} "
                f"buttons/quick replies, got {len(choices)}."
            ),
        )
    for choice in choices:
        if len(choice.title) > profile.max_button_title_length:
            raise MetaError(
                category=ErrorCategory.INVALID_PARAM,
                channel=profile.channel,
                message=(
                    f"Button title {choice.title!r} exceeds "
                    f"{profile.max_button_title_length} characters."
                ),
            )
        if len(choice.id) > profile.max_button_id_length:
            raise MetaError(
                category=ErrorCategory.INVALID_PARAM,
                channel=profile.channel,
                message=(
                    f"Button id exceeds {profile.max_button_id_length} characters."
                ),
            )


def _with_step_id(index: int, step: CompiledStep, target: TenantTarget) -> CompiledStep:
    """Attach a deterministic `step_id` derived from index, target, and step payload."""
    step_id = make_deterministic_id(
        "step",
        index,
        target.channel.value,
        target.recipient_id,
        step.model_dump(exclude={"step_id"}, mode="json"),
    )
    return step.model_copy(update={"step_id": step_id})


def compile_response(
    response: AgentResponse,
    profile: CapabilityProfile,
    target: TenantTarget,
) -> CompiledPlan:
    """Compile a canonical `AgentResponse` into a deterministic `CompiledPlan`.

    Enforces surface text length chunking, WhatsApp button/list selection,
    WhatsApp coupled typing/read receipts, and Instagram's media + quick-reply split.

    Args:
        response: The agent's channel-neutral outbound intent.
        profile: Verified `CapabilityProfile` for the target surface.
        target: Recipient and tenant routing target.

    Returns:
        A deterministic, JSON-serializable `CompiledPlan`.

    Raises:
        MetaError: If the response is empty or violates hard surface limits.
    """
    raw_steps: list[CompiledStep] = []

    # 1. Sender actions (typing / mark_read)
    if profile.supports_separate_sender_actions:
        for action in response.actions:
            raw_steps.append(
                ActionStep(
                    step_id="pending",
                    action=action,
                    target_message_id=response.reply_to_message_id,
                )
            )
    elif response.reply_to_message_id and (
        SenderAction.TYPING_ON in response.actions or SenderAction.MARK_READ in response.actions
    ):
        coupled_action = (
            SenderAction.TYPING_ON
            if SenderAction.TYPING_ON in response.actions
            else SenderAction.MARK_READ
        )
        raw_steps.append(
            ActionStep(
                step_id="pending",
                action=coupled_action,
                target_message_id=response.reply_to_message_id,
            )
        )

    # 2. Text chunking
    text_chunks = _chunk_text(response.text, profile.max_text_length) if response.text else []

    # 3. Choices & Media assembly
    has_media = bool(response.media)
    has_choices = bool(response.choices)

    if has_choices:
        use_list = (
            profile.max_reply_buttons > 0
            and len(response.choices) > profile.max_reply_buttons
            and profile.max_list_rows > 0
        )
        _validate_choice_limits(response.choices, profile=profile, use_list=use_list)

        if response.choices_prompt is not None:
            prompt_chunks = _chunk_text(response.choices_prompt, profile.max_text_length)
            leading_text = text_chunks + prompt_chunks[:-1]
            choices_body = prompt_chunks[-1] if prompt_chunks else _DEFAULT_CHOICES_BODY
        elif text_chunks:
            leading_text = text_chunks[:-1]
            choices_body = text_chunks[-1]
        else:
            leading_text = []
            choices_body = _DEFAULT_CHOICES_BODY

        for chunk in leading_text:
            raw_steps.append(
                TextStep(
                    step_id="pending",
                    text=chunk,
                    reply_to_message_id=response.reply_to_message_id,
                )
            )

        # Always emit media before interactive choices so Instagram's restriction
        # (no quick replies on attachment messages) and WhatsApp's flow are honored cleanly.
        if has_media:
            for item in response.media:
                raw_steps.append(
                    MediaStep(
                        step_id="pending",
                        media=item,
                        reply_to_message_id=response.reply_to_message_id,
                    )
                )

        if use_list:
            raw_steps.append(
                ListStep(
                    step_id="pending",
                    body=choices_body,
                    button_text=response.list_button_text,
                    rows=response.choices,
                    reply_to_message_id=response.reply_to_message_id,
                )
            )
        else:
            raw_steps.append(
                ButtonsStep(
                    step_id="pending",
                    body=choices_body,
                    buttons=response.choices,
                    reply_to_message_id=response.reply_to_message_id,
                )
            )
    else:
        for chunk in text_chunks:
            raw_steps.append(
                TextStep(
                    step_id="pending",
                    text=chunk,
                    reply_to_message_id=response.reply_to_message_id,
                )
            )
        for item in response.media:
            raw_steps.append(
                MediaStep(
                    step_id="pending",
                    media=item,
                    reply_to_message_id=response.reply_to_message_id,
                )
            )

    if not raw_steps:
        raise MetaError(
            category=ErrorCategory.INVALID_PARAM,
            channel=profile.channel,
            message="AgentResponse produced no compilable steps.",
        )

    steps = tuple(
        _with_step_id(idx, step, target) for idx, step in enumerate(raw_steps)
    )
    plan_id = make_deterministic_id(
        "plan",
        profile.surface.value,
        target.channel.value,
        target.recipient_id,
        [step.model_dump(mode="json") for step in steps],
    )
    return CompiledPlan(
        plan_id=plan_id,
        surface=profile.surface,
        channel=profile.channel,
        target=target,
        steps=steps,
    )

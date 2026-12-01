"""Canonical Pydantic v2 data contracts for events, intents, plans, and results."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from meta_agent_bridge.core.enums import Channel, Surface
from meta_agent_bridge.core.errors import MetaError


def make_deterministic_id(prefix: str, *parts: object) -> str:
    """Create a deterministic, URL-safe identifier from canonical parts.

    Args:
        prefix: Short prefix identifying the ID kind (e.g., `"evt"`, `"step"`, `"plan"`).
        *parts: JSON-serializable values that uniquely identify the item.

    Returns:
        A deterministic string identifier of the form `"{prefix}_{sha256_hex[:20]}"`.
    """
    serialized = json.dumps(parts, sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:20]
    return f"{prefix}_{digest}"


class MediaType(StrEnum):
    """Supported canonical media attachment categories."""

    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"
    DOCUMENT = "document"
    STICKER = "sticker"


class DeliveryStatus(StrEnum):
    """Canonical outbound message delivery/read receipt states."""

    SENT = "sent"
    DELIVERED = "delivered"
    READ = "read"
    FAILED = "failed"
    UNKNOWN = "unknown"


class SenderAction(StrEnum):
    """Canonical ephemeral chat state actions."""

    TYPING_ON = "typing_on"
    TYPING_OFF = "typing_off"
    MARK_READ = "mark_read"


class TenantTarget(BaseModel):
    """Channel-neutral recipient and tenant routing identifier."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    channel: Channel
    recipient_id: str = Field(..., min_length=1)
    recipient_type: Literal["auto", "phone", "bsuid", "psid", "igsid"] = "auto"
    tenant_id: str | None = None
    bsuid: str | None = None
    username: str | None = None


class InboundMedia(BaseModel):
    """Normalized inbound media attachment metadata."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    media_type: MediaType
    media_id: str | None = None
    url: str | None = None
    mime_type: str | None = None
    sha256: str | None = None
    filename: str | None = None
    caption: str | None = None
    is_voice: bool = False


class InteractiveReply(BaseModel):
    """Normalized reply from a button, list selection, or quick reply."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    reply_type: Literal["button", "list", "quick_reply"]
    id: str = Field(..., min_length=1)
    title: str | None = None
    description: str | None = None


class LocationData(BaseModel):
    """Normalized geographic location attachment."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    latitude: float
    longitude: float
    name: str | None = None
    address: str | None = None


class AgentMessageEvent(BaseModel):
    """Canonical inbound user message event across all Meta surfaces."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    kind: Literal["message"] = "message"
    schema_version: str = "1.0"
    event_id: str = Field(..., min_length=1)
    channel: Channel
    surface: Surface
    target: TenantTarget
    message_id: str = Field(..., min_length=1)
    timestamp: datetime
    text: str | None = None
    media: tuple[InboundMedia, ...] = ()
    interactive_reply: InteractiveReply | None = None
    location: LocationData | None = None
    reply_to_message_id: str | None = None
    referral: dict[str, Any] | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


class AgentStatusEvent(BaseModel):
    """Canonical inbound delivery, read, or failure receipt event."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    kind: Literal["status"] = "status"
    schema_version: str = "1.0"
    event_id: str = Field(..., min_length=1)
    channel: Channel
    surface: Surface
    target: TenantTarget
    status: DeliveryStatus
    message_ids: tuple[str, ...] = ()
    timestamp: datetime
    error_code: int | None = None
    error_message: str | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


class UnknownEvent(BaseModel):
    """Safe fallback event for unrecognized Meta webhook payloads."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    kind: Literal["unknown"] = "unknown"
    schema_version: str = "1.0"
    event_id: str = Field(..., min_length=1)
    channel: Channel | None = None
    surface: Surface | None = None
    reason: str = "unrecognized_payload"
    raw: dict[str, Any] = Field(default_factory=dict)


type AgentEvent = Annotated[
    AgentMessageEvent | AgentStatusEvent | UnknownEvent,
    Field(discriminator="kind"),
]

AgentEventAdapter: TypeAdapter[AgentEvent] = TypeAdapter(AgentEvent)


class Choice(BaseModel):
    """Channel-neutral interactive option (button, list row, or quick reply)."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    description: str | None = None
    section: str | None = None


class OutboundMedia(BaseModel):
    """Channel-neutral outbound media attachment."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    media_type: MediaType
    url: str | None = None
    media_id: str | None = None
    caption: str | None = None
    filename: str | None = None

    @model_validator(mode="after")
    def _validate_source(self) -> OutboundMedia:
        if not self.url and not self.media_id:
            msg = "OutboundMedia requires either 'url' or 'media_id'."
            raise ValueError(msg)
        return self


class AgentResponse(BaseModel):
    """Canonical outbound agent intent before surface compilation."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    text: str | None = None
    media: tuple[OutboundMedia, ...] = ()
    choices: tuple[Choice, ...] = ()
    choices_prompt: str | None = None
    list_button_text: str = Field(default="Options", min_length=1, max_length=20)
    actions: tuple[SenderAction, ...] = ()
    reply_to_message_id: str | None = None


class TextStep(BaseModel):
    """Channel-neutral compiled text message step."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    kind: Literal["text"] = "text"
    step_id: str = Field(..., min_length=1)
    text: str = Field(..., min_length=1)
    reply_to_message_id: str | None = None


class MediaStep(BaseModel):
    """Channel-neutral compiled media attachment step."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    kind: Literal["media"] = "media"
    step_id: str = Field(..., min_length=1)
    media: OutboundMedia
    reply_to_message_id: str | None = None


class ButtonsStep(BaseModel):
    """Channel-neutral compiled reply buttons / quick replies step."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    kind: Literal["buttons"] = "buttons"
    step_id: str = Field(..., min_length=1)
    body: str = Field(..., min_length=1)
    buttons: tuple[Choice, ...] = Field(..., min_length=1)
    reply_to_message_id: str | None = None


class ListStep(BaseModel):
    """Channel-neutral compiled interactive list menu step."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    kind: Literal["list"] = "list"
    step_id: str = Field(..., min_length=1)
    body: str = Field(..., min_length=1)
    button_text: str = Field(default="Options", min_length=1)
    rows: tuple[Choice, ...] = Field(..., min_length=1)
    reply_to_message_id: str | None = None


class ActionStep(BaseModel):
    """Channel-neutral compiled sender action step (typing / mark read)."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    kind: Literal["action"] = "action"
    step_id: str = Field(..., min_length=1)
    action: SenderAction
    target_message_id: str | None = None


type CompiledStep = Annotated[
    TextStep | MediaStep | ButtonsStep | ListStep | ActionStep,
    Field(discriminator="kind"),
]


class CompiledPlan(BaseModel):
    """Deterministic, JSON-serializable execution plan produced by the compiler."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    plan_id: str = Field(..., min_length=1)
    schema_version: str = "1.0"
    surface: Surface
    channel: Channel
    target: TenantTarget
    steps: tuple[CompiledStep, ...] = Field(..., min_length=1)


class RequestSpec(BaseModel):
    """Driver-rendered HTTP request specification executed by transport."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    method: Literal["GET", "POST", "DELETE"] = "POST"
    path: str = Field(..., min_length=1)
    json_body: dict[str, Any] | None = None
    params: dict[str, str] | None = None


class StepResult(BaseModel):
    """Execution outcome for a single `CompiledStep`."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    step_id: str = Field(..., min_length=1)
    status: Literal["sent", "failed", "unknown"]
    external_message_id: str | None = None
    error: MetaError | None = None


class DispatchResult(BaseModel):
    """Aggregated execution outcome for a `CompiledPlan`."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    plan_id: str = Field(..., min_length=1)
    surface: Surface
    channel: Channel
    results: tuple[StepResult, ...] = ()

    @property
    def succeeded(self) -> bool:
        """Return `True` if every executed step succeeded."""
        return bool(self.results) and all(result.status == "sent" for result in self.results)

    @property
    def failed_step_id(self) -> str | None:
        """Return the first step ID with status `'failed'` or `'unknown'`, if any."""
        for result in self.results:
            if result.status != "sent":
                return result.step_id
        return None

    @property
    def external_message_ids(self) -> tuple[str, ...]:
        """Return all non-null external message IDs produced by sent steps."""
        return tuple(
            result.external_message_id
            for result in self.results
            if result.external_message_id is not None
        )

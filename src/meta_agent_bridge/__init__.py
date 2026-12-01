"""Agentic-first omnichannel Meta messaging SDK."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from meta_agent_bridge.core import (
    CAPABILITY_PROFILES,
    ERROR_MAP,
    VERIFIED_META_DATE,
    ActionStep,
    AgentEvent,
    AgentEventAdapter,
    AgentMessageEvent,
    AgentResponse,
    AgentStatusEvent,
    AuthError,
    ButtonsStep,
    CapabilityProfile,
    Channel,
    Choice,
    CompiledPlan,
    CompiledStep,
    Credentials,
    DeliveryStatus,
    DispatchResult,
    ErrorCategory,
    InboundMedia,
    InstagramDirectCredentials,
    InstagramFacebookCredentials,
    InteractiveReply,
    ListStep,
    LocationData,
    MediaStep,
    MediaType,
    MessengerCredentials,
    MetaError,
    OutboundMedia,
    RateLimitError,
    RequestSpec,
    SenderAction,
    SignatureVerificationError,
    StepResult,
    Surface,
    TenantTarget,
    TextStep,
    UnknownEvent,
    WhatsAppCredentials,
    WindowExpiredError,
    classify_error,
    compile_response,
    get_capability_profile,
    make_deterministic_id,
    require_valid_signature,
    verify_hub_challenge,
    verify_webhook_signature,
)

if TYPE_CHECKING:
    from meta_agent_bridge.bridge import SocialBridge

__version__ = "0.1.0"


def __getattr__(name: str) -> Any:
    """Lazily load `SocialBridge` so importing `core` remains strictly sans-I/O."""
    if name == "SocialBridge":
        from meta_agent_bridge.bridge import SocialBridge

        return SocialBridge
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)


__all__ = [
    "CAPABILITY_PROFILES",
    "ERROR_MAP",
    "VERIFIED_META_DATE",
    "ActionStep",
    "AgentEvent",
    "AgentEventAdapter",
    "AgentMessageEvent",
    "AgentResponse",
    "AgentStatusEvent",
    "AuthError",
    "ButtonsStep",
    "CapabilityProfile",
    "Channel",
    "Choice",
    "CompiledPlan",
    "CompiledStep",
    "Credentials",
    "DeliveryStatus",
    "DispatchResult",
    "ErrorCategory",
    "InboundMedia",
    "InstagramDirectCredentials",
    "InstagramFacebookCredentials",
    "InteractiveReply",
    "ListStep",
    "LocationData",
    "MediaStep",
    "MediaType",
    "MessengerCredentials",
    "MetaError",
    "OutboundMedia",
    "RateLimitError",
    "RequestSpec",
    "SenderAction",
    "SignatureVerificationError",
    "SocialBridge",
    "StepResult",
    "Surface",
    "TenantTarget",
    "TextStep",
    "UnknownEvent",
    "WhatsAppCredentials",
    "WindowExpiredError",
    "__version__",
    "classify_error",
    "compile_response",
    "get_capability_profile",
    "make_deterministic_id",
    "require_valid_signature",
    "verify_hub_challenge",
    "verify_webhook_signature",
]

"""Driver protocol translating native Meta JSON payloads to/from core models."""

from __future__ import annotations

from typing import Any, Protocol

from meta_agent_bridge.core.credentials import Credentials
from meta_agent_bridge.core.enums import Surface
from meta_agent_bridge.core.models import (
    AgentEvent,
    CompiledStep,
    RequestSpec,
    TenantTarget,
)


class ChannelDriver(Protocol):
    """Protocol implemented by every Meta surface driver family."""

    @property
    def surface(self) -> Surface:
        """Return the Meta API surface handled by this driver instance."""
        ...

    def parse_webhook(self, payload: dict[str, Any]) -> list[AgentEvent]:
        """Parse a Meta webhook JSON payload into canonical `AgentEvent` objects.

        Unrecognized or partial payloads must return `UnknownEvent` rather than
        raising validation errors.
        """
        ...

    def render_step(
        self,
        step: CompiledStep,
        target: TenantTarget,
        credentials: Credentials,
    ) -> RequestSpec:
        """Render a channel-neutral `CompiledStep` into a Meta HTTP `RequestSpec`."""
        ...

    def extract_message_id(self, response_json: dict[str, Any]) -> str | None:
        """Extract the external Meta message ID from a successful send response."""
        ...

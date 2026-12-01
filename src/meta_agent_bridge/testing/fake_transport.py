"""In-memory fake Meta transport for testing agents without Meta App Review."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any

from meta_agent_bridge.core.credentials import Credentials
from meta_agent_bridge.core.enums import Surface
from meta_agent_bridge.core.errors import MetaError
from meta_agent_bridge.core.models import RequestSpec


@dataclass(frozen=True, slots=True)
class RecordedCall:
    """Captured outbound request metadata (without exposing bearer tokens)."""

    surface: Surface
    base_url: str
    method: str
    path: str
    json_body: dict[str, Any] | None
    params: dict[str, str] | None


class FakeMetaTransport:
    """In-memory `AsyncTransportProtocol` implementation for deterministic tests."""

    def __init__(self) -> None:
        """Initialize an empty fake transport with call recording and outcome queues."""
        self.calls: list[RecordedCall] = []
        self._outcomes: deque[dict[str, Any] | MetaError] = deque()
        self._counter = 0

    def enqueue_response(self, response_json: dict[str, Any]) -> None:
        """Queue a synthetic JSON response for the next `execute()` call."""
        self._outcomes.append(response_json)

    def enqueue_error(self, error: MetaError) -> None:
        """Queue a `MetaError` to be raised on the next `execute()` call."""
        self._outcomes.append(error)

    async def execute(self, spec: RequestSpec, credentials: Credentials) -> dict[str, Any]:
        """Record the rendered `RequestSpec` and return/raise the next queued outcome."""
        self.calls.append(
            RecordedCall(
                surface=credentials.surface,
                base_url=credentials.base_url,
                method=spec.method,
                path=spec.path,
                json_body=spec.json_body,
                params=spec.params,
            )
        )
        self._counter += 1

        if self._outcomes:
            outcome = self._outcomes.popleft()
            if isinstance(outcome, MetaError):
                raise outcome
            return outcome

        if credentials.surface is Surface.WHATSAPP:
            return {
                "messaging_product": "whatsapp",
                "messages": [{"id": f"wamid.fake_{self._counter}"}],
            }
        return {"message_id": f"mid.fake_{self._counter}"}

    async def aclose(self) -> None:
        """No-op close hook satisfying `AsyncTransportProtocol`."""
        return None

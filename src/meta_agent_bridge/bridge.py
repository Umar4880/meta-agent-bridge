"""Public async facade wiring parsing, compilation, and resumable dispatch."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Literal

import httpx

from meta_agent_bridge.core.capabilities import get_capability_profile
from meta_agent_bridge.core.compiler import compile_response
from meta_agent_bridge.core.credentials import Credentials
from meta_agent_bridge.core.crypto import require_valid_signature, verify_hub_challenge
from meta_agent_bridge.core.enums import Channel, Surface
from meta_agent_bridge.core.errors import (
    ErrorCategory,
    MetaError,
    SignatureVerificationError,
)
from meta_agent_bridge.core.models import (
    AgentEvent,
    AgentResponse,
    CompiledPlan,
    DispatchResult,
    StepResult,
    TenantTarget,
    UnknownEvent,
    make_deterministic_id,
)
from meta_agent_bridge.drivers import get_driver
from meta_agent_bridge.transport.http import AsyncTransportProtocol, GraphTransport
from meta_agent_bridge.transport.media import MediaDownloader

_WEBHOOK_OBJECT_SURFACE_MAP: dict[str, Surface] = {
    "whatsapp_business_account": Surface.WHATSAPP,
    "page": Surface.MESSENGER,
    "instagram": Surface.INSTAGRAM_FB,
}


class SocialBridge:
    """Agentic-first omnichannel Meta messaging facade."""

    def __init__(
        self,
        *,
        client: httpx.AsyncClient | None = None,
        transport: AsyncTransportProtocol | None = None,
    ) -> None:
        """Initialize the omnichannel `SocialBridge`.

        Args:
            client: Optional caller-managed `httpx.AsyncClient` passed to `GraphTransport`.
            transport: Optional custom transport (such as `FakeMetaTransport` in tests).
        """
        self._transport: AsyncTransportProtocol = (
            transport if transport is not None else GraphTransport(client=client)
        )
        self._media_downloader: MediaDownloader | None = (
            MediaDownloader(self._transport)
            if isinstance(self._transport, GraphTransport)
            else None
        )

    @property
    def transport(self) -> AsyncTransportProtocol:
        """Return the underlying async transport instance."""
        return self._transport

    @property
    def media(self) -> MediaDownloader:
        """Return the SSRF-safe `MediaDownloader` backed by `GraphTransport`.

        Raises:
            RuntimeError: If initialized with a custom non-HTTP transport.
        """
        if self._media_downloader is None:
            msg = "MediaDownloader is only available when using GraphTransport."
            raise RuntimeError(msg)
        return self._media_downloader

    async def __aenter__(self) -> SocialBridge:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close transport resources owned by this bridge."""
        await self._transport.aclose()

    def verify_challenge(
        self,
        params: Mapping[str, str],
        verify_token: str,
        *,
        channel: Channel = Channel.WHATSAPP,
    ) -> str:
        """Validate a Meta webhook GET handshake and return `hub.challenge`."""
        return verify_hub_challenge(params, verify_token, channel=channel)

    def parse_webhook(
        self,
        raw_body: bytes | str,
        *,
        signature: str | None = None,
        app_secret: str | Sequence[str] | None = None,
        surface: Surface | None = None,
        verify_signature: bool = True,
    ) -> list[AgentEvent]:
        """Verify and parse a Meta webhook POST payload into canonical `AgentEvent`s.

        Args:
            raw_body: Exact raw HTTP body bytes (or UTF-8 string).
            signature: Value of the `X-Hub-Signature-256` request header.
            app_secret: Secret or candidate secrets (for example Meta + IG App Secrets).
            surface: Optional explicit `Surface` override (useful to tag IG Direct webhooks
                as `Surface.INSTAGRAM_DIRECT` instead of the default `INSTAGRAM_FB`).
            verify_signature: Whether to enforce HMAC-SHA256 verification (default `True`).

        Returns:
            List of parsed `AgentEvent` objects (`UnknownEvent` on unrecognized shapes).

        Raises:
            SignatureVerificationError: If `verify_signature=True` and verification fails.
        """
        body_bytes = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
        error_channel = surface.channel if surface is not None else Channel.WHATSAPP

        if verify_signature:
            if app_secret is None:
                raise SignatureVerificationError(
                    category=ErrorCategory.AUTH,
                    channel=error_channel,
                    message="app_secret is required when verify_signature=True.",
                    http_status=401,
                    retryable=False,
                )
            require_valid_signature(
                body_bytes,
                signature,
                app_secret,
                channel=error_channel,
            )

        try:
            payload = json.loads(body_bytes)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return [
                UnknownEvent(
                    event_id=make_deterministic_id("evt", "invalid_json", len(body_bytes)),
                    channel=surface.channel if surface is not None else None,
                    surface=surface,
                    reason="invalid_json_payload",
                    raw={},
                )
            ]

        if not isinstance(payload, dict):
            return [
                UnknownEvent(
                    event_id=make_deterministic_id(
                        "evt", "non_object_json", type(payload).__name__
                    ),
                    channel=surface.channel if surface is not None else None,
                    surface=surface,
                    reason="non_object_json_payload",
                    raw={},
                )
            ]

        resolved_surface = surface
        if resolved_surface is None:
            raw_object = payload.get("object")
            if isinstance(raw_object, str):
                resolved_surface = _WEBHOOK_OBJECT_SURFACE_MAP.get(raw_object)

        if resolved_surface is None:
            return [
                UnknownEvent(
                    event_id=make_deterministic_id("evt", "unknown_object", payload),
                    reason=f"unknown_webhook_object:{payload.get('object')}",
                    raw=payload,
                )
            ]

        driver = get_driver(resolved_surface)
        return driver.parse_webhook(payload)

    def compile(
        self,
        response: AgentResponse,
        target: TenantTarget,
        credentials_or_surface: Credentials | Surface,
    ) -> CompiledPlan:
        """Compile an `AgentResponse` into a deterministic `CompiledPlan`."""
        surface = (
            credentials_or_surface
            if isinstance(credentials_or_surface, Surface)
            else credentials_or_surface.surface
        )
        profile = get_capability_profile(surface)
        return compile_response(response, profile, target)

    async def send_plan(
        self,
        plan: CompiledPlan,
        credentials: Credentials,
        *,
        resume_from: str | None = None,
    ) -> DispatchResult:
        """Execute a `CompiledPlan` sequentially, optionally resuming from a failed step.

        Args:
            plan: Compiled execution plan produced by `compile()`.
            credentials: Tenant credentials matching `plan.surface`.
            resume_from: Optional `step_id` from a prior partial `DispatchResult` to resume from.

        Returns:
            `DispatchResult` containing per-step outcomes (`sent`, `failed`, or `unknown`).

        Raises:
            MetaError: If `credentials.surface` mismatches `plan.surface` or `resume_from`
                is not found in `plan.steps`.
        """
        if credentials.surface is not plan.surface:
            raise MetaError(
                category=ErrorCategory.INVALID_PARAM,
                channel=plan.channel,
                message=(
                    f"Plan surface {plan.surface.value!r} does not match "
                    f"credentials surface {credentials.surface.value!r}."
                ),
            )

        steps_to_run = plan.steps
        if resume_from is not None:
            match_index = next(
                (idx for idx, step in enumerate(plan.steps) if step.step_id == resume_from),
                None,
            )
            if match_index is None:
                raise MetaError(
                    category=ErrorCategory.INVALID_PARAM,
                    channel=plan.channel,
                    message=f"Step {resume_from!r} was not found in CompiledPlan {plan.plan_id!r}.",
                )
            steps_to_run = plan.steps[match_index:]

        driver = get_driver(plan.surface)
        results: list[StepResult] = []

        for step in steps_to_run:
            spec = driver.render_step(step, plan.target, credentials)
            try:
                response_json = await self._transport.execute(spec, credentials)
            except MetaError as exc:
                status: Literal["unknown", "failed"] = (
                    "unknown"
                    if exc.category is ErrorCategory.NETWORK and exc.delivery_ambiguous
                    else "failed"
                )
                results.append(
                    StepResult(
                        step_id=step.step_id,
                        status=status,
                        error=exc,
                    )
                )
                break

            external_id = driver.extract_message_id(response_json)
            results.append(
                StepResult(
                    step_id=step.step_id,
                    status="sent",
                    external_message_id=external_id,
                )
            )

        return DispatchResult(
            plan_id=plan.plan_id,
            surface=plan.surface,
            channel=plan.channel,
            results=tuple(results),
        )

    async def send(
        self,
        response: AgentResponse,
        target: TenantTarget,
        credentials: Credentials,
    ) -> DispatchResult:
        """Compile an `AgentResponse` and dispatch it to Meta."""
        plan = self.compile(response, target, credentials)
        return await self.send_plan(plan, credentials)

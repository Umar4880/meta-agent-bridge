"""FastAPI omnichannel webhook server connecting Meta channels to an AI agent."""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from typing import Any

import httpx
from agent import NvidiaSalesSupportAgent
from config import Settings
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request, Response
from store import AgentStateStore

from meta_agent_bridge import (
    AgentMessageEvent,
    AgentResponse,
    AgentStatusEvent,
    Channel,
    MetaError,
    SignatureVerificationError,
    SocialBridge,
    Surface,
    UnknownEvent,
    WhatsAppCredentials,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
_logger = logging.getLogger("nvidia_sales_agent.app")

settings = Settings()  # type: ignore[call-arg]
store = AgentStateStore()
http_client = httpx.AsyncClient(
    timeout=httpx.Timeout(connect=5.0, read=25.0, write=15.0, pool=5.0)
)
bridge = SocialBridge(client=http_client)
agent = NvidiaSalesSupportAgent(settings=settings, store=store, http_client=http_client)


@asynccontextmanager
async def lifespan(_app: FastAPI):  # type: ignore[no-untyped-def]
    _logger.info("Omnichannel agent started (model=%s)", settings.nvidia_model)
    yield
    await bridge.aclose()
    await http_client.aclose()


app = FastAPI(title="meta-agent-bridge Omnichannel Sales & Support Agent", lifespan=lifespan)


async def _process_inbound_message(event: AgentMessageEvent) -> None:
    creds = settings.resolve_credentials(event.surface)
    if creds is None:
        _logger.warning(
            "No credentials configured for surface=%s; skipping reply for event_id=%s",
            event.surface.value,
            event.event_id,
        )
        return

    media_notes: list[str] = []
    for item in event.media:
        try:
            if isinstance(creds, WhatsAppCredentials) and item.media_id:
                dl = await bridge.media.download_whatsapp_media(item.media_id, creds)
                media_notes.append(
                    f"{item.media_type.value} ({dl.content_type}, {dl.file_size} bytes)"
                )
            elif item.url:
                dl = await bridge.media.download_url(item.url, channel=event.channel)
                media_notes.append(
                    f"{item.media_type.value} ({dl.content_type}, {dl.file_size} bytes)"
                )
        except MetaError as exc:
            _logger.warning("Media download failed: %s (%s)", exc.category.value, exc.message)
            media_notes.append(
                f"{item.media_type.value} (download skipped: {exc.category.value})"
            )

    try:
        response = await agent.handle_message(event, downloaded_media_notes=media_notes)
    except Exception as exc:
        _logger.exception("LLM agent failed for event_id=%s: %s", event.event_id, exc)
        response = AgentResponse(
            text="Sorry, I hit a temporary issue checking that. Please try again in a moment!",
            reply_to_message_id=event.message_id,
        )

    plan = bridge.compile(response, event.target, creds)
    result = await bridge.send_plan(plan, creds)
    _logger.info(
        "Dispatched plan_id=%s surface=%s succeeded=%s external_ids=%s",
        result.plan_id,
        result.surface.value,
        result.succeeded,
        result.external_message_ids,
    )
    if not result.succeeded:
        for step_res in result.results:
            if step_res.status != "sent" and step_res.error is not None:
                _logger.error(
                    "Step failed step_id=%s status=%s category=%s code=%s msg=%s",
                    step_res.step_id,
                    step_res.status,
                    step_res.error.category.value,
                    step_res.error.code,
                    step_res.error.message,
                )


@app.get("/health")
async def health() -> dict[str, Any]:
    """Basic readiness endpoint showing configured surfaces."""
    configured = [
        s.value for s in Surface if settings.resolve_credentials(s) is not None
    ]
    return {"status": "ok", "model": settings.nvidia_model, "configured_surfaces": configured}


@app.get("/webhook")
async def verify_webhook(request: Request) -> Response:
    """Handle Meta webhook GET verification handshake."""
    try:
        challenge = bridge.verify_challenge(
            request.query_params,
            settings.meta_verify_token,
            channel=Channel.WHATSAPP,
        )
        return Response(content=challenge, media_type="text/plain")
    except SignatureVerificationError as exc:
        raise HTTPException(status_code=403, detail=exc.message) from exc


@app.post("/webhook")
async def ingest_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_hub_signature_256: str | None = Header(default=None),
) -> dict[str, Any]:
    """Verify HMAC signature, parse Meta webhook payload, and enqueue agent replies."""
    raw_body = await request.body()
    surface_override = Surface.INSTAGRAM_DIRECT if settings.instagram_use_direct else None

    secrets = settings.app_secrets()
    if settings.verify_signature and not secrets:
        raise HTTPException(
            status_code=500,
            detail="META_APP_SECRET is not configured while VERIFY_SIGNATURE=true.",
        )

    try:
        parsed_peek = json.loads(raw_body) if raw_body else {}
        explicit_surface = (
            surface_override
            if isinstance(parsed_peek, dict) and parsed_peek.get("object") == "instagram"
            else None
        )
        events = bridge.parse_webhook(
            raw_body,
            signature=x_hub_signature_256,
            app_secret=secrets or None,
            surface=explicit_surface,
            verify_signature=settings.verify_signature,
        )
    except SignatureVerificationError as exc:
        raise HTTPException(status_code=401, detail=exc.message) from exc

    accepted = 0
    for event in events:
        if not store.mark_seen(event.event_id):
            _logger.info("Duplicate event_id=%s ignored", event.event_id)
            continue

        if isinstance(event, AgentMessageEvent):
            accepted += 1
            background_tasks.add_task(_process_inbound_message, event)
        elif isinstance(event, AgentStatusEvent):
            _logger.info(
                "Status event surface=%s status=%s mids=%s",
                event.surface.value,
                event.status.value,
                event.message_ids,
            )
        elif isinstance(event, UnknownEvent):
            _logger.info(
                "UnknownEvent surface=%s reason=%s",
                event.surface.value if event.surface else None,
                event.reason,
            )

    return {"accepted": accepted, "total_events": len(events)}

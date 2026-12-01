"""Shared driver for Facebook Messenger, Instagram (FB Login), and Instagram (IG Login)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from meta_agent_bridge.core.credentials import (
    Credentials,
    InstagramDirectCredentials,
    InstagramFacebookCredentials,
    MessengerCredentials,
)
from meta_agent_bridge.core.enums import Channel, Surface
from meta_agent_bridge.core.errors import ErrorCategory, MetaError
from meta_agent_bridge.core.models import (
    ActionStep,
    AgentEvent,
    AgentMessageEvent,
    AgentStatusEvent,
    ButtonsStep,
    CompiledStep,
    DeliveryStatus,
    InboundMedia,
    InteractiveReply,
    LocationData,
    MediaStep,
    MediaType,
    RequestSpec,
    SenderAction,
    TenantTarget,
    TextStep,
    UnknownEvent,
    make_deterministic_id,
)

_MESSAGING_SURFACES: frozenset[Surface] = frozenset(
    {Surface.MESSENGER, Surface.INSTAGRAM_FB, Surface.INSTAGRAM_DIRECT}
)

_ATTACHMENT_INBOUND_MAP: dict[str, MediaType] = {
    "image": MediaType.IMAGE,
    "audio": MediaType.AUDIO,
    "video": MediaType.VIDEO,
    "file": MediaType.DOCUMENT,
}

_ATTACHMENT_OUTBOUND_MAP: dict[MediaType, str] = {
    MediaType.IMAGE: "image",
    MediaType.AUDIO: "audio",
    MediaType.VIDEO: "video",
    MediaType.DOCUMENT: "file",
    MediaType.STICKER: "image",
}

_SENDER_ACTION_MAP: dict[SenderAction, str] = {
    SenderAction.TYPING_ON: "typing_on",
    SenderAction.TYPING_OFF: "typing_off",
    SenderAction.MARK_READ: "mark_seen",
}


def _parse_messaging_timestamp(raw_ts: object) -> datetime:
    try:
        numeric = float(str(raw_ts))
    except (ValueError, TypeError):
        return datetime.fromtimestamp(0, tz=UTC)
    if numeric > 10_000_000_000:
        numeric /= 1000.0
    try:
        return datetime.fromtimestamp(numeric, tz=UTC)
    except (ValueError, OverflowError):
        return datetime.fromtimestamp(0, tz=UTC)


class MetaMessagingDriver:
    """Parameterized driver for Messenger, Instagram (FB Login), and Instagram (IG Login)."""

    def __init__(self, surface: Surface) -> None:
        """Initialize the driver for a specific Messenger/Instagram surface.

        Args:
            surface: One of `Surface.MESSENGER`, `Surface.INSTAGRAM_FB`, or
                `Surface.INSTAGRAM_DIRECT`.

        Raises:
            ValueError: If `surface` is not a Messenger/Instagram surface.
        """
        if surface not in _MESSAGING_SURFACES:
            msg = f"MetaMessagingDriver does not support surface {surface!r}."
            raise ValueError(msg)
        self._surface = surface

    @property
    def surface(self) -> Surface:
        """Return the configured Meta surface."""
        return self._surface

    def parse_webhook(self, payload: dict[str, Any]) -> list[AgentEvent]:
        """Parse an `entry[].messaging[]` webhook payload into canonical events.

        Args:
            payload: Parsed JSON webhook body from Meta.

        Returns:
            List of `AgentMessageEvent`, `AgentStatusEvent`, or `UnknownEvent`.
        """
        entries = payload.get("entry")
        if not isinstance(entries, list) or not entries:
            return [
                UnknownEvent(
                    event_id=make_deterministic_id(
                        "evt", self._surface.value, "missing_entry", payload
                    ),
                    channel=self._surface.channel,
                    surface=self._surface,
                    reason="missing_or_empty_entry",
                    raw=payload,
                )
            ]

        events: list[AgentEvent] = []
        for entry in entries:
            if not isinstance(entry, dict):
                events.append(
                    UnknownEvent(
                        event_id=make_deterministic_id(
                            "evt", self._surface.value, "bad_entry", entry
                        ),
                        channel=self._surface.channel,
                        surface=self._surface,
                        reason="invalid_entry_item",
                        raw={"entry": entry},
                    )
                )
                continue

            tenant_id = str(entry["id"]) if entry.get("id") is not None else None
            messaging_items = entry.get("messaging")
            if not isinstance(messaging_items, list) or not messaging_items:
                events.append(
                    UnknownEvent(
                        event_id=make_deterministic_id(
                            "evt", self._surface.value, "missing_messaging", entry
                        ),
                        channel=self._surface.channel,
                        surface=self._surface,
                        reason="missing_messaging_array",
                        raw=entry,
                    )
                )
                continue

            for item in messaging_items:
                if isinstance(item, dict):
                    events.append(self._parse_messaging_item(item, tenant_id))

        return events

    def _parse_messaging_item(
        self,
        item: dict[str, Any],
        tenant_id: str | None,
    ) -> AgentEvent:
        sender_obj = item.get("sender")
        sender_id = (
            str(sender_obj["id"])
            if isinstance(sender_obj, dict) and sender_obj.get("id") is not None
            else None
        )
        if not sender_id:
            return UnknownEvent(
                event_id=make_deterministic_id("evt", self._surface.value, "missing_sender", item),
                channel=self._surface.channel,
                surface=self._surface,
                reason="missing_sender_id",
                raw=item,
            )

        recipient_type: str = "psid" if self._surface is Surface.MESSENGER else "igsid"
        target = TenantTarget(
            channel=self._surface.channel,
            recipient_id=sender_id,
            recipient_type="psid" if recipient_type == "psid" else "igsid",
            tenant_id=tenant_id,
        )
        timestamp = _parse_messaging_timestamp(item.get("timestamp"))

        if isinstance(item.get("message"), dict):
            return self._parse_message(item, item["message"], target, timestamp)

        if isinstance(item.get("postback"), dict):
            return self._parse_postback(item, item["postback"], target, timestamp)

        if isinstance(item.get("delivery"), dict):
            delivery = item["delivery"]
            raw_mids = delivery.get("mids")
            mids = (
                tuple(str(m) for m in raw_mids if m is not None)
                if isinstance(raw_mids, list)
                else ()
            )
            status_ts = (
                _parse_messaging_timestamp(delivery["watermark"])
                if delivery.get("watermark") is not None
                else timestamp
            )
            return AgentStatusEvent(
                event_id=make_deterministic_id(
                    "evt", self._surface.value, "delivery", sender_id, mids, status_ts.isoformat()
                ),
                channel=self._surface.channel,
                surface=self._surface,
                target=target,
                status=DeliveryStatus.DELIVERED,
                message_ids=mids,
                timestamp=status_ts,
                raw=item,
            )

        if isinstance(item.get("read"), dict):
            read_obj = item["read"]
            status_ts = (
                _parse_messaging_timestamp(read_obj["watermark"])
                if read_obj.get("watermark") is not None
                else timestamp
            )
            return AgentStatusEvent(
                event_id=make_deterministic_id(
                    "evt", self._surface.value, "read", sender_id, status_ts.isoformat()
                ),
                channel=self._surface.channel,
                surface=self._surface,
                target=target,
                status=DeliveryStatus.READ,
                message_ids=(),
                timestamp=status_ts,
                raw=item,
            )

        return UnknownEvent(
            event_id=make_deterministic_id("evt", self._surface.value, "unknown_item", item),
            channel=self._surface.channel,
            surface=self._surface,
            reason="unsupported_messaging_event",
            raw=item,
        )

    def _parse_message(
        self,
        item: dict[str, Any],
        msg: dict[str, Any],
        target: TenantTarget,
        timestamp: datetime,
    ) -> AgentEvent:
        if msg.get("is_echo") is True:
            return UnknownEvent(
                event_id=make_deterministic_id("evt", self._surface.value, "echo", msg),
                channel=self._surface.channel,
                surface=self._surface,
                reason="echo_message",
                raw=item,
            )

        msg_id = msg.get("mid")
        if not isinstance(msg_id, str) or not msg_id:
            return UnknownEvent(
                event_id=make_deterministic_id("evt", self._surface.value, "missing_mid", item),
                channel=self._surface.channel,
                surface=self._surface,
                reason="missing_message_mid",
                raw=item,
            )

        text = str(msg["text"]) if msg.get("text") is not None else None

        interactive_reply: InteractiveReply | None = None
        qr = msg.get("quick_reply")
        if isinstance(qr, dict) and qr.get("payload") is not None:
            interactive_reply = InteractiveReply(
                reply_type="quick_reply",
                id=str(qr["payload"]),
                title=text,
            )

        reply_to = msg.get("reply_to")
        reply_to_id = (
            str(reply_to["mid"])
            if isinstance(reply_to, dict) and reply_to.get("mid") is not None
            else None
        )
        referral = msg.get("referral") if isinstance(msg.get("referral"), dict) else None

        media_items: list[InboundMedia] = []
        location: LocationData | None = None
        unknown_attachment_types: list[str] = []

        raw_attachments = msg.get("attachments")
        if isinstance(raw_attachments, list):
            for att in raw_attachments:
                if not isinstance(att, dict):
                    continue
                att_type = str(att.get("type", ""))
                att_payload = att.get("payload")
                if not isinstance(att_payload, dict):
                    unknown_attachment_types.append(att_type)
                    continue

                if att_type in _ATTACHMENT_INBOUND_MAP:
                    media_items.append(
                        InboundMedia(
                            media_type=_ATTACHMENT_INBOUND_MAP[att_type],
                            url=(
                                str(att_payload["url"])
                                if att_payload.get("url") is not None
                                else None
                            ),
                        )
                    )
                elif att_type == "location":
                    coords = att_payload.get("coordinates")
                    if isinstance(coords, dict):
                        lat = coords.get("lat")
                        lon = coords.get("long")
                        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
                            location = LocationData(
                                latitude=float(lat),
                                longitude=float(lon),
                                name=(
                                    str(att.get("title"))
                                    if att.get("title") is not None
                                    else None
                                ),
                            )
                else:
                    unknown_attachment_types.append(att_type)

        if (
            text is None
            and not media_items
            and interactive_reply is None
            and location is None
        ):
            reason = (
                f"unsupported_attachment:{','.join(unknown_attachment_types)}"
                if unknown_attachment_types
                else "empty_or_unsupported_message"
            )
            return UnknownEvent(
                event_id=make_deterministic_id("evt", self._surface.value, "unk_msg", msg_id),
                channel=self._surface.channel,
                surface=self._surface,
                reason=reason,
                raw=item,
            )

        return AgentMessageEvent(
            event_id=make_deterministic_id("evt", self._surface.value, "msg", msg_id),
            channel=self._surface.channel,
            surface=self._surface,
            target=target,
            message_id=msg_id,
            timestamp=timestamp,
            text=text,
            media=tuple(media_items),
            interactive_reply=interactive_reply,
            location=location,
            reply_to_message_id=reply_to_id,
            referral=referral,
            raw=item,
        )

    def _parse_postback(
        self,
        item: dict[str, Any],
        postback: dict[str, Any],
        target: TenantTarget,
        timestamp: datetime,
    ) -> AgentEvent:
        payload_val = postback.get("payload")
        title_val = postback.get("title")
        if payload_val is None and title_val is None:
            return UnknownEvent(
                event_id=make_deterministic_id("evt", self._surface.value, "bad_postback", item),
                channel=self._surface.channel,
                surface=self._surface,
                reason="malformed_postback",
                raw=item,
            )

        mid = (
            str(postback["mid"])
            if postback.get("mid") is not None
            else make_deterministic_id(
                "mid", self._surface.value, target.recipient_id, timestamp.isoformat(), postback
            )
        )
        reply_id = str(payload_val if payload_val is not None else title_val)
        title = str(title_val) if title_val is not None else None
        referral = postback.get("referral") if isinstance(postback.get("referral"), dict) else None

        return AgentMessageEvent(
            event_id=make_deterministic_id("evt", self._surface.value, "postback", mid),
            channel=self._surface.channel,
            surface=self._surface,
            target=target,
            message_id=mid,
            timestamp=timestamp,
            text=title,
            interactive_reply=InteractiveReply(
                reply_type="button",
                id=reply_id,
                title=title,
            ),
            referral=referral,
            raw=item,
        )

    def _resolve_send_path(self, credentials: Credentials) -> str:
        if self._surface is Surface.MESSENGER and isinstance(credentials, MessengerCredentials):
            return f"{credentials.page_id}/messages"
        if self._surface is Surface.INSTAGRAM_FB and isinstance(
            credentials, InstagramFacebookCredentials
        ):
            return f"{credentials.page_id}/messages"
        if self._surface is Surface.INSTAGRAM_DIRECT and isinstance(
            credentials, InstagramDirectCredentials
        ):
            return f"{credentials.ig_account_id}/messages"

        raise MetaError(
            category=ErrorCategory.INVALID_PARAM,
            channel=self._surface.channel,
            message=(
                f"Credential type {type(credentials).__name__} does not match "
                f"driver surface {self._surface.value}."
            ),
        )

    def render_step(
        self,
        step: CompiledStep,
        target: TenantTarget,
        credentials: Credentials,
    ) -> RequestSpec:
        """Render a `CompiledStep` into a Messenger/Instagram `RequestSpec`.

        Never emits deprecated 2026 Messenger tags or automatic `HUMAN_AGENT` tags.
        """
        path = self._resolve_send_path(credentials)
        recipient = {"id": target.recipient_id}

        if isinstance(step, ActionStep):
            return RequestSpec(
                method="POST",
                path=path,
                json_body={
                    "recipient": recipient,
                    "sender_action": _SENDER_ACTION_MAP[step.action],
                },
            )

        if isinstance(step, TextStep):
            return RequestSpec(
                method="POST",
                path=path,
                json_body={
                    "messaging_type": "RESPONSE",
                    "recipient": recipient,
                    "message": {"text": step.text},
                },
            )

        if isinstance(step, MediaStep):
            att_type = _ATTACHMENT_OUTBOUND_MAP[step.media.media_type]
            payload_obj: dict[str, Any] = (
                {"attachment_id": step.media.media_id}
                if step.media.media_id
                else {"url": step.media.url}
            )
            return RequestSpec(
                method="POST",
                path=path,
                json_body={
                    "messaging_type": "RESPONSE",
                    "recipient": recipient,
                    "message": {
                        "attachment": {
                            "type": att_type,
                            "payload": payload_obj,
                        }
                    },
                },
            )

        if isinstance(step, ButtonsStep):
            quick_replies = [
                {
                    "content_type": "text",
                    "title": btn.title,
                    "payload": btn.id,
                }
                for btn in step.buttons
            ]
            return RequestSpec(
                method="POST",
                path=path,
                json_body={
                    "messaging_type": "RESPONSE",
                    "recipient": recipient,
                    "message": {
                        "text": step.body,
                        "quick_replies": quick_replies,
                    },
                },
            )

        raise MetaError(
            category=ErrorCategory.INVALID_PARAM,
            channel=Channel.MESSENGER
            if self._surface is Surface.MESSENGER
            else Channel.INSTAGRAM,
            message=f"Unsupported step type {type(step).__name__} for {self._surface.value}.",
        )

    def extract_message_id(self, response_json: dict[str, Any]) -> str | None:
        """Extract `message_id` from a Messenger or Instagram Send API response."""
        msg_id = response_json.get("message_id")
        return msg_id if isinstance(msg_id, str) else None

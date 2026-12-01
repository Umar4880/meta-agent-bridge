"""WhatsApp Cloud API driver (v27.0) supporting BSUIDs and coupled typing/read receipts."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from meta_agent_bridge.core.credentials import Credentials, WhatsAppCredentials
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
    ListStep,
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

_BSUID_RE = re.compile(r"^[A-Z]{2}\.\d+$")

_WA_STATUS_MAP: dict[str, DeliveryStatus] = {
    "sent": DeliveryStatus.SENT,
    "delivered": DeliveryStatus.DELIVERED,
    "read": DeliveryStatus.READ,
    "failed": DeliveryStatus.FAILED,
}

_WA_MEDIA_TYPES: frozenset[str] = frozenset({"image", "audio", "video", "document", "sticker"})


def _parse_unix_timestamp(raw_ts: object) -> datetime:
    try:
        return datetime.fromtimestamp(int(str(raw_ts)), tz=UTC)
    except (ValueError, TypeError, OverflowError):
        return datetime.fromtimestamp(0, tz=UTC)


def _is_bsuid_target(target: TenantTarget) -> bool:
    if target.recipient_type == "bsuid":
        return True
    if target.recipient_type == "phone":
        return False
    if _BSUID_RE.match(target.recipient_id):
        return True
    return "." in target.recipient_id or not target.recipient_id.lstrip("+").isdigit()


class WhatsAppDriver:
    """Driver for the WhatsApp Cloud API (`graph.facebook.com`)."""

    @property
    def surface(self) -> Surface:
        """Return `Surface.WHATSAPP`."""
        return Surface.WHATSAPP

    def parse_webhook(self, payload: dict[str, Any]) -> list[AgentEvent]:
        """Parse a WhatsApp Cloud API webhook payload into canonical events.

        Args:
            payload: Parsed JSON webhook body from Meta.

        Returns:
            List of `AgentMessageEvent`, `AgentStatusEvent`, or `UnknownEvent`.
        """
        entries = payload.get("entry")
        if not isinstance(entries, list) or not entries:
            return [
                UnknownEvent(
                    event_id=make_deterministic_id("evt", "wa", "missing_entry", payload),
                    channel=Channel.WHATSAPP,
                    surface=Surface.WHATSAPP,
                    reason="missing_or_empty_entry",
                    raw=payload,
                )
            ]

        events: list[AgentEvent] = []
        for entry in entries:
            if not isinstance(entry, dict):
                events.append(
                    UnknownEvent(
                        event_id=make_deterministic_id("evt", "wa", "bad_entry", entry),
                        channel=Channel.WHATSAPP,
                        surface=Surface.WHATSAPP,
                        reason="invalid_entry_item",
                        raw={"entry": entry},
                    )
                )
                continue

            changes = entry.get("changes")
            if not isinstance(changes, list) or not changes:
                events.append(
                    UnknownEvent(
                        event_id=make_deterministic_id("evt", "wa", "missing_changes", entry),
                        channel=Channel.WHATSAPP,
                        surface=Surface.WHATSAPP,
                        reason="missing_changes",
                        raw=entry,
                    )
                )
                continue

            for change in changes:
                if not isinstance(change, dict):
                    continue
                events.extend(self._parse_change(change))

        return events

    def _parse_change(self, change: dict[str, Any]) -> list[AgentEvent]:
        if change.get("field") != "messages" or not isinstance(change.get("value"), dict):
            return [
                UnknownEvent(
                    event_id=make_deterministic_id("evt", "wa", "change", change),
                    channel=Channel.WHATSAPP,
                    surface=Surface.WHATSAPP,
                    reason=f"unsupported_change_field:{change.get('field')}",
                    raw=change,
                )
            ]

        value: dict[str, Any] = change["value"]
        metadata = value.get("metadata")
        tenant_id = (
            str(metadata["phone_number_id"])
            if isinstance(metadata, dict) and metadata.get("phone_number_id") is not None
            else None
        )

        contact_info = self._index_contacts(value.get("contacts"))
        events: list[AgentEvent] = []

        messages = value.get("messages")
        if isinstance(messages, list):
            for msg in messages:
                if isinstance(msg, dict):
                    events.append(self._parse_message(msg, tenant_id, contact_info))

        statuses = value.get("statuses")
        if isinstance(statuses, list):
            for status_obj in statuses:
                if isinstance(status_obj, dict):
                    events.append(self._parse_status(status_obj, tenant_id))

        if not events:
            events.append(
                UnknownEvent(
                    event_id=make_deterministic_id("evt", "wa", "empty_value", value),
                    channel=Channel.WHATSAPP,
                    surface=Surface.WHATSAPP,
                    reason="unrecognized_messages_value",
                    raw=value,
                )
            )

        return events

    @staticmethod
    def _index_contacts(raw_contacts: object) -> dict[str, dict[str, str]]:
        indexed: dict[str, dict[str, str]] = {}
        if not isinstance(raw_contacts, list):
            return indexed
        for contact in raw_contacts:
            if not isinstance(contact, dict):
                continue
            info: dict[str, str] = {}
            profile = contact.get("profile")
            if isinstance(profile, dict):
                if isinstance(profile.get("name"), str):
                    info["name"] = profile["name"]
                if isinstance(profile.get("username"), str):
                    info["username"] = profile["username"]
            if isinstance(contact.get("user_id"), str):
                info["bsuid"] = contact["user_id"]
            if isinstance(contact.get("wa_id"), str):
                indexed[contact["wa_id"]] = info
            if isinstance(contact.get("user_id"), str):
                indexed[contact["user_id"]] = info
        return indexed

    def _parse_message(
        self,
        msg: dict[str, Any],
        tenant_id: str | None,
        contact_info: dict[str, dict[str, str]],
    ) -> AgentEvent:
        msg_id = msg.get("id")
        raw_from = msg.get("from")
        raw_bsuid = msg.get("from_user_id") or msg.get("user_id")
        from_str = str(raw_from) if raw_from is not None else None
        bsuid_str = str(raw_bsuid) if raw_bsuid is not None else None

        lookup_key = from_str or bsuid_str or ""
        contact = contact_info.get(lookup_key, {})
        bsuid_final = bsuid_str or contact.get("bsuid")
        username = contact.get("username")

        recipient_id = from_str or bsuid_final
        if not isinstance(msg_id, str) or not msg_id or not recipient_id:
            return UnknownEvent(
                event_id=make_deterministic_id("evt", "wa", "malformed_msg", msg),
                channel=Channel.WHATSAPP,
                surface=Surface.WHATSAPP,
                reason="missing_message_id_or_sender",
                raw=msg,
            )

        is_bsuid = (from_str is None and bsuid_final is not None) or bool(
            _BSUID_RE.match(recipient_id)
        )
        target = TenantTarget(
            channel=Channel.WHATSAPP,
            recipient_id=recipient_id,
            recipient_type="bsuid" if is_bsuid else "phone",
            tenant_id=tenant_id,
            bsuid=bsuid_final,
            username=username,
        )

        context = msg.get("context")
        reply_to = (
            str(context["id"])
            if isinstance(context, dict) and context.get("id") is not None
            else None
        )
        referral = msg.get("referral") if isinstance(msg.get("referral"), dict) else None
        timestamp = _parse_unix_timestamp(msg.get("timestamp"))
        event_id = make_deterministic_id("evt", "wa", "msg", msg_id)

        msg_type = msg.get("type")
        text: str | None = None
        media: tuple[InboundMedia, ...] = ()
        interactive_reply: InteractiveReply | None = None
        location: LocationData | None = None

        if msg_type == "text" and isinstance(msg.get("text"), dict):
            body = msg["text"].get("body")
            text = str(body) if body is not None else None
        elif isinstance(msg_type, str) and msg_type in _WA_MEDIA_TYPES:
            media_obj = msg.get(msg_type)
            if not isinstance(media_obj, dict):
                return UnknownEvent(
                    event_id=event_id,
                    channel=Channel.WHATSAPP,
                    surface=Surface.WHATSAPP,
                    reason=f"malformed_media:{msg_type}",
                    raw=msg,
                )
            caption = str(media_obj["caption"]) if media_obj.get("caption") is not None else None
            media = (
                InboundMedia(
                    media_type=MediaType(msg_type),
                    media_id=str(media_obj["id"]) if media_obj.get("id") is not None else None,
                    mime_type=(
                        str(media_obj["mime_type"])
                        if media_obj.get("mime_type") is not None
                        else None
                    ),
                    sha256=(
                        str(media_obj["sha256"]) if media_obj.get("sha256") is not None else None
                    ),
                    filename=(
                        str(media_obj["filename"])
                        if media_obj.get("filename") is not None
                        else None
                    ),
                    caption=caption,
                    is_voice=bool(media_obj.get("voice", False)),
                ),
            )
            text = caption
        elif msg_type == "interactive" and isinstance(msg.get("interactive"), dict):
            interactive = msg["interactive"]
            itype = interactive.get("type")
            if itype == "button_reply" and isinstance(interactive.get("button_reply"), dict):
                br = interactive["button_reply"]
                interactive_reply = InteractiveReply(
                    reply_type="button",
                    id=str(br.get("id", "")),
                    title=str(br["title"]) if br.get("title") is not None else None,
                )
                text = interactive_reply.title
            elif itype == "list_reply" and isinstance(interactive.get("list_reply"), dict):
                lr = interactive["list_reply"]
                interactive_reply = InteractiveReply(
                    reply_type="list",
                    id=str(lr.get("id", "")),
                    title=str(lr["title"]) if lr.get("title") is not None else None,
                    description=(
                        str(lr["description"]) if lr.get("description") is not None else None
                    ),
                )
                text = interactive_reply.title
            else:
                return UnknownEvent(
                    event_id=event_id,
                    channel=Channel.WHATSAPP,
                    surface=Surface.WHATSAPP,
                    reason=f"unsupported_interactive_type:{itype}",
                    raw=msg,
                )
        elif msg_type == "button" and isinstance(msg.get("button"), dict):
            btn = msg["button"]
            btn_id = str(btn.get("payload") or btn.get("text") or "")
            if not btn_id:
                return UnknownEvent(
                    event_id=event_id,
                    channel=Channel.WHATSAPP,
                    surface=Surface.WHATSAPP,
                    reason="malformed_button_reply",
                    raw=msg,
                )
            interactive_reply = InteractiveReply(
                reply_type="button",
                id=btn_id,
                title=str(btn["text"]) if btn.get("text") is not None else None,
            )
            text = interactive_reply.title
        elif msg_type == "location" and isinstance(msg.get("location"), dict):
            loc = msg["location"]
            lat = loc.get("latitude")
            lon = loc.get("longitude")
            if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
                return UnknownEvent(
                    event_id=event_id,
                    channel=Channel.WHATSAPP,
                    surface=Surface.WHATSAPP,
                    reason="malformed_location",
                    raw=msg,
                )
            location = LocationData(
                latitude=float(lat),
                longitude=float(lon),
                name=str(loc["name"]) if loc.get("name") is not None else None,
                address=str(loc["address"]) if loc.get("address") is not None else None,
            )
        else:
            return UnknownEvent(
                event_id=event_id,
                channel=Channel.WHATSAPP,
                surface=Surface.WHATSAPP,
                reason=f"unsupported_message_type:{msg_type}",
                raw=msg,
            )

        return AgentMessageEvent(
            event_id=event_id,
            channel=Channel.WHATSAPP,
            surface=Surface.WHATSAPP,
            target=target,
            message_id=msg_id,
            timestamp=timestamp,
            text=text,
            media=media,
            interactive_reply=interactive_reply,
            location=location,
            reply_to_message_id=reply_to,
            referral=referral,
            raw=msg,
        )

    def _parse_status(
        self,
        status_obj: dict[str, Any],
        tenant_id: str | None,
    ) -> AgentEvent:
        msg_id = status_obj.get("id")
        recipient = status_obj.get("recipient_id") or status_obj.get("recipient_user_id")
        if not isinstance(msg_id, str) or not isinstance(recipient, str) or not recipient:
            return UnknownEvent(
                event_id=make_deterministic_id("evt", "wa", "malformed_status", status_obj),
                channel=Channel.WHATSAPP,
                surface=Surface.WHATSAPP,
                reason="malformed_status",
                raw=status_obj,
            )

        raw_status = str(status_obj.get("status", "")).lower()
        delivery_status = _WA_STATUS_MAP.get(raw_status, DeliveryStatus.UNKNOWN)
        bsuid = (
            str(status_obj["recipient_user_id"])
            if status_obj.get("recipient_user_id") is not None
            else None
        )
        is_bsuid = bool(_BSUID_RE.match(recipient)) or (
            status_obj.get("recipient_id") is None and bsuid is not None
        )

        error_code: int | None = None
        error_message: str | None = None
        errors = status_obj.get("errors")
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            first_err = errors[0]
            raw_code = first_err.get("code")
            if isinstance(raw_code, int) and not isinstance(raw_code, bool):
                error_code = raw_code
            raw_msg = first_err.get("message") or first_err.get("title")
            if raw_msg is not None:
                error_message = str(raw_msg)

        target = TenantTarget(
            channel=Channel.WHATSAPP,
            recipient_id=recipient,
            recipient_type="bsuid" if is_bsuid else "phone",
            tenant_id=tenant_id,
            bsuid=bsuid,
        )
        return AgentStatusEvent(
            event_id=make_deterministic_id("evt", "wa", "status", msg_id, raw_status),
            channel=Channel.WHATSAPP,
            surface=Surface.WHATSAPP,
            target=target,
            status=delivery_status,
            message_ids=(msg_id,),
            timestamp=_parse_unix_timestamp(status_obj.get("timestamp")),
            error_code=error_code,
            error_message=error_message,
            raw=status_obj,
        )

    def render_step(
        self,
        step: CompiledStep,
        target: TenantTarget,
        credentials: Credentials,
    ) -> RequestSpec:
        """Render a `CompiledStep` into a WhatsApp Cloud API `RequestSpec`.

        Args:
            step: Compiled step to render.
            target: Target WhatsApp user (phone number or BSUID).
            credentials: `WhatsAppCredentials` for path routing.

        Returns:
            A `RequestSpec` ready for `GraphTransport.execute()`.

        Raises:
            MetaError: If credentials are wrong type or an action lacks `target_message_id`.
        """
        if not isinstance(credentials, WhatsAppCredentials):
            raise MetaError(
                category=ErrorCategory.INVALID_PARAM,
                channel=Channel.WHATSAPP,
                message="WhatsAppDriver requires WhatsAppCredentials.",
            )

        path = f"{credentials.phone_number_id}/messages"
        recipient_key = "recipient" if _is_bsuid_target(target) else "to"

        if isinstance(step, ActionStep):
            if not step.target_message_id:
                raise MetaError(
                    category=ErrorCategory.INVALID_PARAM,
                    channel=Channel.WHATSAPP,
                    message="WhatsApp typing/read actions require target_message_id.",
                )
            body: dict[str, Any] = {
                "messaging_product": "whatsapp",
                "status": "read",
                "message_id": step.target_message_id,
            }
            if step.action is SenderAction.TYPING_ON:
                body["typing_indicator"] = {"type": "text"}
            return RequestSpec(method="POST", path=path, json_body=body)

        base_body: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            recipient_key: target.recipient_id,
        }

        if isinstance(step, TextStep):
            body = {
                **base_body,
                "type": "text",
                "text": {"body": step.text},
            }
            if step.reply_to_message_id:
                body["context"] = {"message_id": step.reply_to_message_id}
            return RequestSpec(method="POST", path=path, json_body=body)

        if isinstance(step, MediaStep):
            media_key = step.media.media_type.value
            media_payload: dict[str, Any] = (
                {"id": step.media.media_id}
                if step.media.media_id
                else {"link": step.media.url}
            )
            if step.media.caption and step.media.media_type in {
                MediaType.IMAGE,
                MediaType.VIDEO,
                MediaType.DOCUMENT,
            }:
                media_payload["caption"] = step.media.caption
            if step.media.filename and step.media.media_type is MediaType.DOCUMENT:
                media_payload["filename"] = step.media.filename
            body = {
                **base_body,
                "type": media_key,
                media_key: media_payload,
            }
            if step.reply_to_message_id:
                body["context"] = {"message_id": step.reply_to_message_id}
            return RequestSpec(method="POST", path=path, json_body=body)

        if isinstance(step, ButtonsStep):
            buttons = [
                {
                    "type": "reply",
                    "reply": {"id": btn.id, "title": btn.title},
                }
                for btn in step.buttons
            ]
            body = {
                **base_body,
                "type": "interactive",
                "interactive": {
                    "type": "button",
                    "body": {"text": step.body},
                    "action": {"buttons": buttons},
                },
            }
            if step.reply_to_message_id:
                body["context"] = {"message_id": step.reply_to_message_id}
            return RequestSpec(method="POST", path=path, json_body=body)

        if not isinstance(step, ListStep):
            raise MetaError(
                category=ErrorCategory.INVALID_PARAM,
                channel=Channel.WHATSAPP,
                message=f"Unsupported step type {type(step).__name__} for WhatsApp.",
            )

        grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
        for row in step.rows:
            row_dict: dict[str, str] = {"id": row.id, "title": row.title}
            if row.description:
                row_dict["description"] = row.description
            grouped[row.section or "Options"].append(row_dict)

        sections = [
            {"title": section_title, "rows": rows}
            for section_title, rows in grouped.items()
        ]
        body = {
            **base_body,
            "type": "interactive",
            "interactive": {
                "type": "list",
                "body": {"text": step.body},
                "action": {"button": step.button_text, "sections": sections},
            },
        }
        if step.reply_to_message_id:
            body["context"] = {"message_id": step.reply_to_message_id}
        return RequestSpec(method="POST", path=path, json_body=body)

    def extract_message_id(self, response_json: dict[str, Any]) -> str | None:
        """Extract WhatsApp `wamid` from `messages[0].id`."""
        messages = response_json.get("messages")
        if isinstance(messages, list) and messages and isinstance(messages[0], dict):
            msg_id = messages[0].get("id")
            if isinstance(msg_id, str):
                return msg_id
        return None

"""Declarative capability profiles for Meta messaging surfaces."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict

from meta_agent_bridge.core.enums import Channel, Surface

VERIFIED_META_DATE = date(2026, 12, 1)


class CapabilityProfile(BaseModel):
    """Declarative platform limits and constraints for a Meta surface."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    surface: Surface
    channel: Channel
    verified_on: date
    max_text_length: int
    max_reply_buttons: int
    max_quick_replies: int
    max_button_title_length: int
    max_button_id_length: int
    max_list_sections: int
    max_list_rows: int
    max_list_row_title_length: int
    max_list_row_description_length: int
    max_list_row_id_length: int
    allows_choices_with_media: bool
    supports_separate_sender_actions: bool
    requires_message_id_for_typing: bool


CAPABILITY_PROFILES: dict[Surface, CapabilityProfile] = {
    Surface.WHATSAPP: CapabilityProfile(
        surface=Surface.WHATSAPP,
        channel=Channel.WHATSAPP,
        verified_on=VERIFIED_META_DATE,
        max_text_length=4096,
        max_reply_buttons=3,
        max_quick_replies=0,
        max_button_title_length=20,
        max_button_id_length=256,
        max_list_sections=10,
        max_list_rows=10,
        max_list_row_title_length=24,
        max_list_row_description_length=72,
        max_list_row_id_length=200,
        allows_choices_with_media=False,
        supports_separate_sender_actions=False,
        requires_message_id_for_typing=True,
    ),
    Surface.MESSENGER: CapabilityProfile(
        surface=Surface.MESSENGER,
        channel=Channel.MESSENGER,
        verified_on=VERIFIED_META_DATE,
        max_text_length=2000,
        max_reply_buttons=0,
        max_quick_replies=13,
        max_button_title_length=20,
        max_button_id_length=1000,
        max_list_sections=0,
        max_list_rows=0,
        max_list_row_title_length=0,
        max_list_row_description_length=0,
        max_list_row_id_length=0,
        allows_choices_with_media=True,
        supports_separate_sender_actions=True,
        requires_message_id_for_typing=False,
    ),
    Surface.INSTAGRAM_FB: CapabilityProfile(
        surface=Surface.INSTAGRAM_FB,
        channel=Channel.INSTAGRAM,
        verified_on=VERIFIED_META_DATE,
        max_text_length=1000,
        max_reply_buttons=0,
        max_quick_replies=13,
        max_button_title_length=20,
        max_button_id_length=1000,
        max_list_sections=0,
        max_list_rows=0,
        max_list_row_title_length=0,
        max_list_row_description_length=0,
        max_list_row_id_length=0,
        allows_choices_with_media=False,
        supports_separate_sender_actions=True,
        requires_message_id_for_typing=False,
    ),
    Surface.INSTAGRAM_DIRECT: CapabilityProfile(
        surface=Surface.INSTAGRAM_DIRECT,
        channel=Channel.INSTAGRAM,
        verified_on=VERIFIED_META_DATE,
        max_text_length=1000,
        max_reply_buttons=0,
        max_quick_replies=13,
        max_button_title_length=20,
        max_button_id_length=1000,
        max_list_sections=0,
        max_list_rows=0,
        max_list_row_title_length=0,
        max_list_row_description_length=0,
        max_list_row_id_length=0,
        allows_choices_with_media=False,
        supports_separate_sender_actions=True,
        requires_message_id_for_typing=False,
    ),
}


def get_capability_profile(surface: Surface) -> CapabilityProfile:
    """Return the verified `CapabilityProfile` for a Meta surface.

    Args:
        surface: The target Meta API surface.

    Returns:
        The frozen `CapabilityProfile` for that surface.
    """
    return CAPABILITY_PROFILES[surface]

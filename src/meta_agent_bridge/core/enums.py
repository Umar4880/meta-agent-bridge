"""Shared channel and surface enums for meta-agent-bridge."""

from __future__ import annotations

from enum import StrEnum


class Channel(StrEnum):
    """Canonical agent-facing messaging channel."""

    WHATSAPP = "whatsapp"
    MESSENGER = "messenger"
    INSTAGRAM = "instagram"


class Surface(StrEnum):
    """Concrete Meta API surface / auth flavor."""

    WHATSAPP = "whatsapp"
    MESSENGER = "messenger"
    INSTAGRAM_FB = "instagram_fb"
    INSTAGRAM_DIRECT = "instagram_direct"

    @property
    def channel(self) -> Channel:
        """Return the canonical channel corresponding to this API surface."""
        if self is Surface.WHATSAPP:
            return Channel.WHATSAPP
        if self is Surface.MESSENGER:
            return Channel.MESSENGER
        return Channel.INSTAGRAM

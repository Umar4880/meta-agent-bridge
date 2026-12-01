"""Surface drivers translating Meta Graph API JSON to/from core models."""

from __future__ import annotations

from meta_agent_bridge.core.enums import Surface
from meta_agent_bridge.drivers.base import ChannelDriver
from meta_agent_bridge.drivers.meta_messaging import MetaMessagingDriver
from meta_agent_bridge.drivers.whatsapp import WhatsAppDriver


def get_driver(surface: Surface) -> ChannelDriver:
    """Return the `ChannelDriver` implementation for a Meta `Surface`."""
    if surface is Surface.WHATSAPP:
        return WhatsAppDriver()
    return MetaMessagingDriver(surface)


__all__ = [
    "ChannelDriver",
    "MetaMessagingDriver",
    "WhatsAppDriver",
    "get_driver",
]

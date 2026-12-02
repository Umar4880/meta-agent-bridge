"""In-memory conversation history, deduplication, and demo business data."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

PRODUCTS: list[dict[str, Any]] = [
    {
        "sku": "NG-PRO-14",
        "name": "NovaBook Pro 14",
        "category": "Laptop",
        "price_usd": 1499,
        "in_stock": True,
        "highlights": "14-inch OLED, 32GB RAM, 1TB NVMe, 18h battery",
        "warranty": "2-year hardware warranty + 30-day free returns",
    },
    {
        "sku": "NG-AIR-13",
        "name": "NovaBook Air 13",
        "category": "Laptop",
        "price_usd": 999,
        "in_stock": True,
        "highlights": "Ultra-light 1.1kg, 16GB RAM, 512GB SSD",
        "warranty": "1-year standard warranty + 30-day free returns",
    },
    {
        "sku": "NG-POD-ANC",
        "name": "NovaPods Studio ANC",
        "category": "Audio",
        "price_usd": 249,
        "in_stock": True,
        "highlights": "Adaptive noise cancellation, 40h case battery, USB-C",
        "warranty": "1-year replacement warranty",
    },
    {
        "sku": "NG-DOCK-TB4",
        "name": "NovaDock Thunderbolt 4",
        "category": "Accessory",
        "price_usd": 199,
        "in_stock": False,
        "restock_eta": "3 business days",
        "highlights": "96W host charging, dual 4K display, 2.5GbE",
        "warranty": "2-year replacement warranty",
    },
]

ORDERS: dict[str, dict[str, Any]] = {
    "ORD-1042": {
        "order_id": "ORD-1042",
        "item": "NovaBook Pro 14",
        "status": "shipped",
        "carrier": "DHL Express",
        "eta": "Arriving tomorrow by 6:00 PM",
    },
    "ORD-1088": {
        "order_id": "ORD-1088",
        "item": "NovaPods Studio ANC",
        "status": "delivered",
        "delivered_at": "2 days ago",
        "return_eligible": True,
    },
    "ORD-1105": {
        "order_id": "ORD-1105",
        "item": "NovaDock Thunderbolt 4",
        "status": "processing",
        "eta": "Ships within 3 business days",
    },
}


@dataclass
class AgentStateStore:
    """Single-process in-memory state for the example Sales & Support agent."""

    seen_event_ids: set[str] = field(default_factory=set)
    conversations: dict[tuple[str, str], list[dict[str, Any]]] = field(default_factory=dict)
    tickets: list[dict[str, Any]] = field(default_factory=list)

    def mark_seen(self, event_id: str) -> bool:
        """Return `True` if this `event_id` is new, `False` if already processed."""
        if event_id in self.seen_event_ids:
            return False
        self.seen_event_ids.add(event_id)
        return True

    def get_history(self, channel: str, recipient_id: str) -> list[dict[str, Any]]:
        """Return recent message turns for a `(channel, recipient_id)` thread."""
        return self.conversations.setdefault((channel, recipient_id), [])

    def append_turn(
        self,
        channel: str,
        recipient_id: str,
        role: str,
        content: str,
    ) -> None:
        """Append a turn and cap conversation memory to the last 12 turns."""
        history = self.get_history(channel, recipient_id)
        history.append({"role": role, "content": content})
        if len(history) > 12:
            del history[:-12]

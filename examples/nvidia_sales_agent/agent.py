"""OpenAI-compatible (NVIDIA NIM) Sales & Support AI agent with tool calling."""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
from config import Settings
from pydantic import BaseModel, Field
from store import ORDERS, PRODUCTS, AgentStateStore

from meta_agent_bridge import (
    AgentMessageEvent,
    AgentResponse,
    Choice,
    SenderAction,
)

_logger = logging.getLogger("nvidia_sales_agent.agent")

SYSTEM_PROMPT = """\
You are Maya, a helpful, concise Sales & Support AI specialist for NovaGear Tech Store.
You assist customers contacting us via WhatsApp, Messenger, and Instagram.

Guidelines:
- Always use tools (`search_products`, `lookup_order`, `create_support_ticket`) whenever the
  customer asks about products, pricing, stock, warranty, order tracking, returns, or needs a
  support ticket. Never invent prices or order statuses.
- Keep replies concise, friendly, and clear for mobile messaging.
- CRITICAL: `reply_text` MUST be complete and self-contained — ALWAYS include all product names,
  SKUs, prices, key specs, stock status, or order details directly inside `reply_text`. NEVER
  put only an intro like "Here are the laptops:" in `reply_text` and rely on `choices` to show
  details, because some channels (such as Instagram Web) hide quick-reply chips and do not
  render `description`.
- Use `choices` (up to 3) ONLY for short optional next-step action buttons (e.g., "Compare
  laptops", "Check ORD-1042", "Open ticket").
- IMPORTANT: Every choice `title` MUST be 20 characters or fewer (hard Meta API limit) and `id`
  must be a short snake_case identifier.

Respond ONLY with valid JSON matching this schema:
{
  "reply_text": "string (required, complete self-contained customer reply)",
  "choices": [
    {"id": "short_id", "title": "<= 20 chars", "description": "optional <= 72 chars"}
  ]
}"""

TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_products",
            "description": (
                "Search NovaGear product catalog by keyword, category, or SKU. "
                "Pass an empty string to list all products."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Keyword, SKU, or category (e.g. laptop, NG-PRO-14).",
                    }
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_order",
            "description": (
                "Look up customer order status, carrier, and return eligibility by order ID."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {
                        "type": "string",
                        "description": "Order identifier such as ORD-1042.",
                    }
                },
                "required": ["order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_support_ticket",
            "description": "Create a support or warranty/return ticket for the customer.",
            "parameters": {
                "type": "object",
                "properties": {
                    "issue_summary": {"type": "string"},
                    "priority": {"type": "string", "enum": ["normal", "high"]},
                },
                "required": ["issue_summary", "priority"],
            },
        },
    },
]


class _AgentChoice(BaseModel):
    id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    description: str | None = None


class _AgentStructuredReply(BaseModel):
    reply_text: str = Field(..., min_length=1)
    choices: list[_AgentChoice] = Field(default_factory=list)


class NvidiaSalesSupportAgent:
    """Sales & Support agent backed by OpenAI-compatible Chat Completions + tools."""

    def __init__(
        self,
        settings: Settings,
        store: AgentStateStore,
        http_client: httpx.AsyncClient,
    ) -> None:
        self._settings = settings
        self._store = store
        self._client = http_client

    def _run_tool(self, name: str, raw_args: str, customer_id: str) -> str:
        try:
            args = json.loads(raw_args) if raw_args else {}
        except json.JSONDecodeError:
            args = {}

        if name == "search_products":
            query = str(args.get("query", "")).strip().lower()
            matches = [
                p
                for p in PRODUCTS
                if not query
                or query in p["name"].lower()
                or query in p["category"].lower()
                or query in p["sku"].lower()
                or query in p["highlights"].lower()
            ]
            return json.dumps({"products": matches or PRODUCTS})

        if name == "lookup_order":
            order_id = str(args.get("order_id", "")).strip().upper()
            order = ORDERS.get(order_id)
            if order is None:
                return json.dumps(
                    {
                        "found": False,
                        "message": (
                            f"Order {order_id!r} not found. "
                            "Demo IDs: ORD-1042, ORD-1088, ORD-1105."
                        ),
                    }
                )
            return json.dumps({"found": True, "order": order})

        if name == "create_support_ticket":
            ticket_id = f"TKT-{1001 + len(self._store.tickets)}"
            ticket = {
                "ticket_id": ticket_id,
                "customer_id": customer_id,
                "issue_summary": str(args.get("issue_summary", "Customer inquiry")),
                "priority": str(args.get("priority", "normal")),
                "status": "open",
            }
            self._store.tickets.append(ticket)
            return json.dumps({"created": True, "ticket": ticket})

        return json.dumps({"error": f"Unknown tool {name}"})

    async def _call_llm(
        self,
        messages: list[dict[str, Any]],
        *,
        use_tools: bool = True,
    ) -> dict[str, Any]:
        url = f"{self._settings.nvidia_base_url.rstrip('/')}/chat/completions"
        body: dict[str, Any] = {
            "model": self._settings.nvidia_model,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": 1200,
        }
        if use_tools:
            body["tools"] = TOOLS
            body["tool_choice"] = "auto"

        resp = await self._client.post(
            url,
            headers={
                "Authorization": f"Bearer {self._settings.nvidia_api_key.get_secret_value()}",
                "Content-Type": "application/json",
            },
            json=body,
            timeout=30.0,
        )
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        return data

    @staticmethod
    def _format_user_turn(
        event: AgentMessageEvent,
        downloaded_media_notes: list[str],
    ) -> str:
        parts: list[str] = [f"[Channel: {event.channel.value} | Surface: {event.surface.value}]"]
        if event.interactive_reply is not None:
            parts.append(
                f"[User clicked {event.interactive_reply.reply_type}: "
                f"id={event.interactive_reply.id!r}, title={event.interactive_reply.title!r}]"
            )
        if event.text:
            parts.append(event.text)
        if event.location is not None:
            parts.append(
                f"[Shared location: lat={event.location.latitude}, "
                f"lon={event.location.longitude}, name={event.location.name}]"
            )
        if downloaded_media_notes:
            parts.append("[Attachments: " + "; ".join(downloaded_media_notes) + "]")
        return "\n".join(parts)

    @staticmethod
    def _parse_structured_output(raw_content: str) -> _AgentStructuredReply:
        cleaned = raw_content.strip()
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()
            if len(lines) >= 3:
                cleaned = "\n".join(lines[1:-1]).strip()
                if cleaned.startswith("json"):
                    cleaned = cleaned[4:].strip()
        try:
            parsed = json.loads(cleaned)
            return _AgentStructuredReply.model_validate(parsed)
        except Exception:
            pass

        # Extract JSON object even when preceded/followed by prose or markdown fences.
        decoder = json.JSONDecoder()
        idx = 0
        while (start := raw_content.find("{", idx)) != -1:
            try:
                parsed, _ = decoder.raw_decode(raw_content, start)
                if isinstance(parsed, dict):
                    return _AgentStructuredReply.model_validate(parsed)
            except Exception:
                pass
            idx = start + 1

        return _AgentStructuredReply(reply_text=cleaned or "How can I help today?")

    async def handle_message(
        self,
        event: AgentMessageEvent,
        *,
        downloaded_media_notes: list[str],
    ) -> AgentResponse:
        """Generate a channel-neutral `AgentResponse` via tool-calling LLM."""
        user_turn = self._format_user_turn(event, downloaded_media_notes)
        history = self._store.get_history(event.channel.value, event.target.recipient_id)

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            *history,
            {"role": "user", "content": user_turn},
        ]

        final_text = ""
        for _ in range(4):
            completion = await self._call_llm(messages, use_tools=True)
            choice = completion["choices"][0]
            assistant_msg = choice["message"]
            tool_calls = assistant_msg.get("tool_calls") or []

            if not tool_calls:
                final_text = str(assistant_msg.get("content") or "")
                break

            messages.append(assistant_msg)
            for tc in tool_calls:
                fn = tc["function"]
                tool_output = self._run_tool(
                    fn["name"],
                    fn.get("arguments", "{}"),
                    event.target.recipient_id,
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": tool_output,
                    }
                )
        else:
            completion = await self._call_llm(messages, use_tools=False)
            final_text = str(completion["choices"][0]["message"].get("content") or "")

        structured = self._parse_structured_output(final_text)

        self._store.append_turn(event.channel.value, event.target.recipient_id, "user", user_turn)
        self._store.append_turn(
            event.channel.value,
            event.target.recipient_id,
            "assistant",
            structured.reply_text,
        )

        # Clamp choice lengths to Meta's 20-char button title limit just in case LLM runs over.
        safe_choices = tuple(
            Choice(
                id=c.id[:200],
                title=c.title[:20].strip() or "Select",
                description=c.description[:72] if c.description else None,
            )
            for c in structured.choices[:3]
        )

        return AgentResponse(
            text=structured.reply_text,
            choices=safe_choices,
            actions=(SenderAction.MARK_READ, SenderAction.TYPING_ON),
            reply_to_message_id=event.message_id,
        )

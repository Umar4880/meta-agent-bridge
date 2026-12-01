"""Unit tests for GraphTransport using httpx.MockTransport."""

from __future__ import annotations

import httpx
import pytest
from pydantic import SecretStr

from meta_agent_bridge.core.credentials import (
    InstagramDirectCredentials,
    WhatsAppCredentials,
)
from meta_agent_bridge.core.errors import (
    AuthError,
    ErrorCategory,
    MetaError,
    RateLimitError,
    WindowExpiredError,
)
from meta_agent_bridge.core.models import RequestSpec
from meta_agent_bridge.transport.http import GraphTransport, parse_retry_after


async def test_injected_client_is_not_closed() -> None:
    transport_mock = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"messages": [{"id": "wamid.1"}]})
    )
    client = httpx.AsyncClient(transport=transport_mock)
    async with GraphTransport(client=client) as gt:
        creds = WhatsAppCredentials(access_token=SecretStr("tok"), phone_number_id="123")
        data = await gt.execute(RequestSpec(path="123/messages", json_body={"x": 1}), creds)
        assert data["messages"][0]["id"] == "wamid.1"

    assert client.is_closed is False
    await client.aclose()


async def test_managed_client_is_closed_on_exit() -> None:
    gt = GraphTransport()
    async with gt:
        assert gt._client.is_closed is False
    assert gt._client.is_closed is True


async def test_per_call_auth_and_host_routing() -> None:
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), request.headers["Authorization"]))
        return httpx.Response(200, json={"message_id": "mid.1"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        gt = GraphTransport(client=client)
        wa = WhatsAppCredentials(access_token=SecretStr("token-wa"), phone_number_id="pn_1")
        ig = InstagramDirectCredentials(access_token=SecretStr("token-ig"), ig_account_id="ig_1")

        await gt.execute(RequestSpec(path="pn_1/messages", json_body={}), wa)
        await gt.execute(RequestSpec(path="me/messages", json_body={}), ig)

    assert seen == [
        ("https://graph.facebook.com/v27.0/pn_1/messages", "Bearer token-wa"),
        ("https://graph.instagram.com/v27.0/me/messages", "Bearer token-ig"),
    ]


async def test_meta_error_mapping_and_retry_after() -> None:
    responses = iter(
        [
            httpx.Response(
                429,
                headers={"Retry-After": "7"},
                json={"error": {"message": "Rate limit", "code": 130429, "fbtrace_id": "t1"}},
            ),
            httpx.Response(
                400,
                json={"error": {"message": "Window closed", "code": 131047}},
            ),
            httpx.Response(
                401,
                json={"error": {"message": "Bad token", "code": 190}},
            ),
        ]
    )

    def handler(_request: httpx.Request) -> httpx.Response:
        return next(responses)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        gt = GraphTransport(client=client)
        creds = WhatsAppCredentials(access_token=SecretStr("t"), phone_number_id="pn_1")
        spec = RequestSpec(path="pn_1/messages", json_body={})

        with pytest.raises(RateLimitError) as e1:
            await gt.execute(spec, creds)
        assert e1.value.retry_after == 7.0
        assert e1.value.retryable is True
        assert e1.value.fbtrace_id == "t1"

        with pytest.raises(WindowExpiredError):
            await gt.execute(spec, creds)

        with pytest.raises(AuthError):
            await gt.execute(spec, creds)


async def test_timeout_and_connect_error_ambiguity() -> None:
    def raise_read_timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out reading", request=request)

    def raise_connect_error(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("dns fail", request=request)

    creds = WhatsAppCredentials(access_token=SecretStr("t"), phone_number_id="pn_1")
    spec = RequestSpec(path="pn_1/messages", json_body={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(raise_read_timeout)) as c1:
        with pytest.raises(MetaError) as e_read:
            await GraphTransport(client=c1).execute(spec, creds)
        assert e_read.value.category is ErrorCategory.NETWORK
        assert e_read.value.delivery_ambiguous is True

    async with httpx.AsyncClient(transport=httpx.MockTransport(raise_connect_error)) as c2:
        with pytest.raises(MetaError) as e_conn:
            await GraphTransport(client=c2).execute(spec, creds)
        assert e_conn.value.category is ErrorCategory.NETWORK
        assert e_conn.value.delivery_ambiguous is False


def test_parse_retry_after() -> None:
    assert parse_retry_after(None) is None
    assert parse_retry_after("15") == 15.0
    assert parse_retry_after("-3") == 0.0
    assert parse_retry_after("not-a-date") is None

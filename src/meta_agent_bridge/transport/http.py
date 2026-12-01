"""Async HTTP transport for Meta Graph API execution."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Protocol

import httpx

from meta_agent_bridge.core.credentials import Credentials
from meta_agent_bridge.core.enums import Channel
from meta_agent_bridge.core.errors import ErrorCategory, MetaError
from meta_agent_bridge.core.models import RequestSpec

_logger = logging.getLogger("meta_agent_bridge.transport")

DEFAULT_TIMEOUT = httpx.Timeout(connect=5.0, read=15.0, write=15.0, pool=5.0)


def parse_retry_after(header_value: str | None) -> float | None:
    """Parse an HTTP `Retry-After` header into seconds.

    Args:
        header_value: Raw `Retry-After` header value (seconds or HTTP-date).

    Returns:
        Non-negative delay in seconds, or `None` if absent or unparseable.
    """
    if not header_value:
        return None
    stripped = header_value.strip()
    if not stripped:
        return None

    try:
        seconds = float(stripped)
        return max(0.0, seconds)
    except ValueError:
        pass

    try:
        parsed_dt = parsedate_to_datetime(stripped)
        if parsed_dt.tzinfo is None:
            parsed_dt = parsed_dt.replace(tzinfo=UTC)
        delta = (parsed_dt - datetime.now(UTC)).total_seconds()
        return max(0.0, delta)
    except (TypeError, ValueError, OverflowError):
        return None


class AsyncTransportProtocol(Protocol):
    """Protocol implemented by `GraphTransport` and `FakeMetaTransport`."""

    async def execute(self, spec: RequestSpec, credentials: Credentials) -> dict[str, Any]:
        """Execute a `RequestSpec` against Meta Graph API using per-call credentials."""
        ...

    async def aclose(self) -> None:
        """Close owned underlying transport resources."""
        ...


class GraphTransport:
    """Async `httpx` transport supporting multi-tenant per-call authentication."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        """Initialize the Graph API transport.

        Args:
            client: Optional caller-managed `httpx.AsyncClient`. If provided, this
                transport will never close it. If omitted, a managed client with
                explicit timeouts is created and closed via `aclose()` or `async with`.
        """
        if client is not None:
            self._client = client
            self._owns_client = False
        else:
            self._client = httpx.AsyncClient(timeout=DEFAULT_TIMEOUT)
            self._owns_client = True

    async def __aenter__(self) -> GraphTransport:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the internal `httpx.AsyncClient` if owned by this transport."""
        if self._owns_client:
            await self._client.aclose()

    async def execute(self, spec: RequestSpec, credentials: Credentials) -> dict[str, Any]:
        """Execute a Meta Graph API request with per-call Bearer authentication.

        Args:
            spec: Driver-rendered `RequestSpec` containing method, path, body, and params.
            credentials: Surface credentials providing base URL and access token.

        Returns:
            Parsed JSON response dictionary from Meta.

        Raises:
            MetaError: Mapped Meta Graph API error or network/timeout error.
        """
        base = credentials.base_url.rstrip("/")
        path = spec.path.lstrip("/")
        url = f"{base}/{path}"
        headers = {
            "Authorization": f"Bearer {credentials.access_token.get_secret_value()}",
        }

        response = await self._send_raw(
            method=spec.method,
            url=url,
            channel=credentials.channel,
            headers=headers,
            json_body=spec.json_body,
            params=spec.params,
            follow_redirects=False,
        )

        if response.is_error:
            payload = self._safe_json_dict(response)
            retry_after = parse_retry_after(response.headers.get("Retry-After"))
            err = MetaError.from_meta_payload(
                surface=credentials.surface,
                payload=payload,
                http_status=response.status_code,
                retry_after=retry_after,
                fallback_message=f"Meta API returned HTTP {response.status_code}",
            )
            _logger.warning(
                "Meta API error method=%s path=%s status=%s category=%s fbtrace_id=%s",
                spec.method,
                path,
                response.status_code,
                err.category.value,
                err.fbtrace_id,
            )
            raise err

        if not response.content:
            return {}

        parsed = self._safe_json_dict(response)
        if parsed is None:
            raise MetaError(
                category=ErrorCategory.UNKNOWN,
                channel=credentials.channel,
                message="Meta API returned a non-JSON success response.",
                http_status=response.status_code,
                retryable=False,
            )
        return parsed

    async def fetch_raw(
        self,
        url: str,
        *,
        channel: Channel,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        """Fetch an arbitrary pre-validated HTTPS URL without automatic redirects.

        Args:
            url: Pre-validated HTTPS URL.
            channel: Channel context for error attribution.
            headers: Optional request headers (e.g. Bearer token for WhatsApp CDN).

        Returns:
            Raw `httpx.Response`.

        Raises:
            MetaError: On network failure or timeout.
        """
        return await self._send_raw(
            method="GET",
            url=url,
            channel=channel,
            headers=headers,
            json_body=None,
            params=None,
            follow_redirects=False,
        )

    async def _send_raw(
        self,
        *,
        method: str,
        url: str,
        channel: Channel,
        headers: dict[str, str] | None,
        json_body: dict[str, Any] | None,
        params: dict[str, str] | None,
        follow_redirects: bool,
    ) -> httpx.Response:
        try:
            return await self._client.request(
                method=method,
                url=url,
                headers=headers,
                json=json_body,
                params=params,
                follow_redirects=follow_redirects,
            )
        except (httpx.ConnectTimeout, httpx.ConnectError) as exc:
            raise MetaError(
                category=ErrorCategory.NETWORK,
                channel=channel,
                message=f"Connection error communicating with Meta: {type(exc).__name__}",
                retryable=True,
                delivery_ambiguous=False,
            ) from exc
        except (
            httpx.ReadTimeout,
            httpx.WriteTimeout,
            httpx.PoolTimeout,
            httpx.TimeoutException,
            httpx.RemoteProtocolError,
            httpx.TransportError,
        ) as exc:
            raise MetaError(
                category=ErrorCategory.NETWORK,
                channel=channel,
                message=(
                    f"Ambiguous transport failure communicating with Meta: {type(exc).__name__}"
                ),
                retryable=True,
                delivery_ambiguous=True,
            ) from exc

    @staticmethod
    def _safe_json_dict(response: httpx.Response) -> dict[str, Any] | None:
        try:
            data = response.json()
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

"""SSRF-safe media downloader for Meta CDN URLs and WhatsApp media IDs."""

from __future__ import annotations

import hashlib
import ipaddress
from collections.abc import Sequence
from urllib.parse import urljoin, urlsplit

from pydantic import BaseModel, ConfigDict

from meta_agent_bridge.core.credentials import Credentials, WhatsAppCredentials
from meta_agent_bridge.core.enums import Channel
from meta_agent_bridge.core.errors import ErrorCategory, MetaError
from meta_agent_bridge.core.models import RequestSpec
from meta_agent_bridge.transport.http import GraphTransport

DEFAULT_ALLOWED_HOST_SUFFIXES: tuple[str, ...] = (
    ".fbcdn.net",
    ".cdninstagram.com",
    ".fbsbx.com",
    ".whatsapp.net",
    ".facebook.com",
    ".instagram.com",
)

_REDIRECT_STATUS_CODES: frozenset[int] = frozenset({301, 302, 303, 307, 308})


class DownloadedMedia(BaseModel):
    """Downloaded media payload and verified metadata."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    content: bytes
    content_type: str | None = None
    sha256: str
    file_size: int


def _is_allowed_host(hostname: str, allowed_suffixes: Sequence[str]) -> bool:
    normalized = hostname.rstrip(".").lower()
    if not normalized or normalized in {"localhost", "localhost.localdomain"}:
        return False
    if normalized.endswith((".local", ".internal")):
        return False

    try:
        ipaddress.ip_address(normalized)
        # Reject all direct IP literals (prevents loopback, private, link-local, metadata SSRF).
        return False
    except ValueError:
        pass

    for suffix in allowed_suffixes:
        clean_suffix = suffix.lower()
        bare = clean_suffix.lstrip(".")
        if normalized == bare or normalized.endswith(clean_suffix):
            return True
    return False


def validate_media_url(
    url: str,
    *,
    allowed_host_suffixes: Sequence[str] = DEFAULT_ALLOWED_HOST_SUFFIXES,
    channel: Channel = Channel.WHATSAPP,
) -> str:
    """Validate that a media download URL is HTTPS and targets an allowed Meta CDN host.

    Args:
        url: Candidate download URL.
        allowed_host_suffixes: Allowlisted hostname suffixes.
        channel: Channel context for `MetaError` attribution.

    Returns:
        The validated URL string.

    Raises:
        MetaError: With `ErrorCategory.MEDIA_ERROR` if the URL fails SSRF validation.
    """
    parsed = urlsplit(url)
    if parsed.scheme.lower() != "https":
        raise MetaError(
            category=ErrorCategory.MEDIA_ERROR,
            channel=channel,
            message="Refusing non-HTTPS media download URL.",
        )
    if parsed.username is not None or parsed.password is not None:
        raise MetaError(
            category=ErrorCategory.MEDIA_ERROR,
            channel=channel,
            message="Refusing media URL containing embedded credentials.",
        )
    hostname = parsed.hostname
    if not hostname or not _is_allowed_host(hostname, allowed_host_suffixes):
        raise MetaError(
            category=ErrorCategory.MEDIA_ERROR,
            channel=channel,
            message="Refusing media URL outside allowlisted Meta CDN hosts.",
        )
    return url


class MediaDownloader:
    """SSRF-safe async media fetcher for WhatsApp `media_id`s and Meta CDN URLs."""

    def __init__(
        self,
        transport: GraphTransport,
        *,
        allowed_host_suffixes: Sequence[str] = DEFAULT_ALLOWED_HOST_SUFFIXES,
        max_bytes: int = 25 * 1024 * 1024,
        max_redirects: int = 3,
    ) -> None:
        """Initialize the SSRF-safe media downloader.

        Args:
            transport: Underlying `GraphTransport` sharing the `httpx.AsyncClient`.
            allowed_host_suffixes: Allowlisted host suffixes for CDN downloads.
            max_bytes: Maximum allowed download size in bytes.
            max_redirects: Maximum validated HTTPS redirects to follow.
        """
        self._transport = transport
        self._allowed_host_suffixes = tuple(allowed_host_suffixes)
        self._max_bytes = max_bytes
        self._max_redirects = max_redirects

    async def download_whatsapp_media(
        self,
        media_id: str,
        credentials: WhatsAppCredentials,
    ) -> DownloadedMedia:
        """Perform WhatsApp's 2-step media lookup and authenticated CDN download.

        Args:
            media_id: WhatsApp Cloud API media ID from an inbound webhook.
            credentials: Tenant `WhatsAppCredentials` for lookup and CDN Bearer auth.

        Returns:
            `DownloadedMedia` containing bytes, content type, SHA-256, and size.

        Raises:
            MetaError: If lookup fails, URL fails SSRF validation, or download fails.
        """
        metadata = await self._transport.execute(
            RequestSpec(method="GET", path=media_id),
            credentials,
        )
        media_url = metadata.get("url")
        if not isinstance(media_url, str) or not media_url:
            raise MetaError(
                category=ErrorCategory.MEDIA_ERROR,
                channel=Channel.WHATSAPP,
                message="WhatsApp media lookup response missing download URL.",
            )

        return await self.download_url(
            media_url,
            channel=Channel.WHATSAPP,
            credentials=credentials,
        )

    async def download_url(
        self,
        url: str,
        *,
        channel: Channel = Channel.MESSENGER,
        credentials: Credentials | None = None,
    ) -> DownloadedMedia:
        """Validate and download a Meta CDN media URL, following only safe redirects.

        Args:
            url: Direct CDN media URL.
            channel: Channel context for error reporting.
            credentials: Optional credentials (required for WhatsApp CDN URLs).

        Returns:
            `DownloadedMedia` containing bytes, content type, SHA-256, and size.

        Raises:
            MetaError: On SSRF violation, size cap breach, redirect overflow, or HTTP error.
        """
        current_url = validate_media_url(
            url,
            allowed_host_suffixes=self._allowed_host_suffixes,
            channel=channel,
        )
        initial_host = urlsplit(current_url).hostname

        for _ in range(self._max_redirects + 1):
            headers: dict[str, str] | None = None
            if credentials is not None and urlsplit(current_url).hostname == initial_host:
                headers = {
                    "Authorization": f"Bearer {credentials.access_token.get_secret_value()}"
                }

            response = await self._transport.fetch_raw(
                current_url,
                channel=channel,
                headers=headers,
            )

            if response.status_code in _REDIRECT_STATUS_CODES:
                location = response.headers.get("Location")
                if not location:
                    raise MetaError(
                        category=ErrorCategory.MEDIA_ERROR,
                        channel=channel,
                        message="Media CDN returned redirect without Location header.",
                        http_status=response.status_code,
                    )
                next_url = urljoin(current_url, location)
                current_url = validate_media_url(
                    next_url,
                    allowed_host_suffixes=self._allowed_host_suffixes,
                    channel=channel,
                )
                continue

            if response.is_error:
                raise MetaError(
                    category=ErrorCategory.MEDIA_ERROR,
                    channel=channel,
                    message=f"Media download failed with HTTP {response.status_code}.",
                    http_status=response.status_code,
                    retryable=response.status_code >= 500 or response.status_code == 429,
                )

            content_length = response.headers.get("Content-Length")
            if (
                content_length is not None
                and content_length.isdigit()
                and int(content_length) > self._max_bytes
            ):
                raise MetaError(
                        category=ErrorCategory.MEDIA_ERROR,
                        channel=channel,
                        message="Media payload exceeds configured max_bytes limit.",
                    )

            content = response.content
            if len(content) > self._max_bytes:
                raise MetaError(
                    category=ErrorCategory.MEDIA_ERROR,
                    channel=channel,
                    message="Media payload exceeds configured max_bytes limit.",
                )

            digest = hashlib.sha256(content).hexdigest()
            return DownloadedMedia(
                content=content,
                content_type=response.headers.get("Content-Type"),
                sha256=digest,
                file_size=len(content),
            )

        raise MetaError(
            category=ErrorCategory.MEDIA_ERROR,
            channel=channel,
            message="Media download exceeded maximum safe redirect count.",
        )

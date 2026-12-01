"""Unit tests for SSRF-safe MediaDownloader."""

from __future__ import annotations

import hashlib

import httpx
import pytest
from pydantic import SecretStr

from meta_agent_bridge.core.credentials import WhatsAppCredentials
from meta_agent_bridge.core.enums import Channel
from meta_agent_bridge.core.errors import ErrorCategory, MetaError
from meta_agent_bridge.transport.http import GraphTransport
from meta_agent_bridge.transport.media import MediaDownloader, validate_media_url


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://lookaside.fbsbx.com/file.jpg",
        "https://127.0.0.1/secret",
        "https://169.254.169.254/latest/meta-data/",
        "https://[::1]/admin",
        "https://localhost/internal",
        "https://metadata.google.internal/computeMetadata/v1/",
        "https://evil.com/payload.png",
        "https://user:pass@lookaside.fbsbx.com/file.jpg",
    ],
)
def test_validate_media_url_blocks_ssrf(bad_url: str) -> None:
    with pytest.raises(MetaError) as exc_info:
        validate_media_url(bad_url, channel=Channel.WHATSAPP)
    assert exc_info.value.category is ErrorCategory.MEDIA_ERROR


def test_validate_media_url_allows_meta_cdns() -> None:
    assert validate_media_url("https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=1")
    assert validate_media_url("https://scontent.cdninstagram.com/v/t51.2885-15/img.jpg")
    assert validate_media_url("https://scontent.xx.fbcdn.net/v/t1.0-9/pic.png")


async def test_whatsapp_two_step_media_download() -> None:
    body = b"fake-jpeg-bytes"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "graph.facebook.com":
            assert request.headers["Authorization"] == "Bearer wa-tok"
            return httpx.Response(
                200,
                json={"url": "https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=9"},
            )
        if request.url.host == "lookaside.fbsbx.com":
            assert request.headers["Authorization"] == "Bearer wa-tok"
            return httpx.Response(200, content=body, headers={"Content-Type": "image/jpeg"})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        downloader = MediaDownloader(GraphTransport(client=client))
        creds = WhatsAppCredentials(access_token=SecretStr("wa-tok"), phone_number_id="pn_1")
        media = await downloader.download_whatsapp_media("med_9", creds)

    assert media.content == body
    assert media.content_type == "image/jpeg"
    assert media.file_size == len(body)
    assert media.sha256 == hashlib.sha256(body).hexdigest()


async def test_redirect_to_disallowed_host_is_blocked() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://169.254.169.254/latest"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        downloader = MediaDownloader(GraphTransport(client=client))
        with pytest.raises(MetaError) as exc_info:
            await downloader.download_url("https://scontent.xx.fbcdn.net/a.png")
    assert exc_info.value.category is ErrorCategory.MEDIA_ERROR


async def test_max_bytes_limit_enforced() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        downloader = MediaDownloader(GraphTransport(client=client), max_bytes=100)
        with pytest.raises(MetaError) as exc_info:
            await downloader.download_url("https://scontent.cdninstagram.com/big.mp4")
    assert exc_info.value.category is ErrorCategory.MEDIA_ERROR

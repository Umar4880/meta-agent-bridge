"""Typed credential models per Meta surface and authentication flavor."""

from __future__ import annotations

import re
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from meta_agent_bridge.core.enums import Channel, Surface

_API_VERSION_RE: Final[re.Pattern[str]] = re.compile(r"^v\d+\.\d+$")


class _BaseCredentials(BaseModel):
    """Shared configuration and validation for Meta surface credentials."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    access_token: SecretStr = Field(..., description="Bearer token for Meta Graph API calls.")
    api_version: str = Field(default="v27.0", description="Meta Graph API version string.")

    @field_validator("api_version")
    @classmethod
    def _validate_api_version(cls, value: str) -> str:
        if not _API_VERSION_RE.match(value):
            msg = f"Invalid api_version {value!r}; expected format like 'v27.0'."
            raise ValueError(msg)
        return value

    @property
    def base_host(self) -> str:
        """Return the base HTTPS host for this credential flavor."""
        raise NotImplementedError

    @property
    def base_url(self) -> str:
        """Return the versioned base URL for Graph API calls."""
        return f"https://{self.base_host}/{self.api_version}"

    @property
    def surface(self) -> Surface:
        """Return the concrete Meta API surface."""
        raise NotImplementedError

    @property
    def channel(self) -> Channel:
        """Return the canonical channel."""
        return self.surface.channel


class WhatsAppCredentials(_BaseCredentials):
    """Credentials for WhatsApp Cloud API via `graph.facebook.com`."""

    phone_number_id: str = Field(
        ...,
        min_length=1,
        description="WhatsApp Business phone number ID.",
    )

    @property
    def base_host(self) -> str:
        return "graph.facebook.com"

    @property
    def surface(self) -> Surface:
        return Surface.WHATSAPP


class MessengerCredentials(_BaseCredentials):
    """Credentials for Facebook Messenger via Page Access Token on `graph.facebook.com`."""

    page_id: str = Field(..., min_length=1, description="Facebook Page ID.")

    @property
    def base_host(self) -> str:
        return "graph.facebook.com"

    @property
    def surface(self) -> Surface:
        return Surface.MESSENGER


class InstagramFacebookCredentials(_BaseCredentials):
    """Credentials for Instagram Messaging via Facebook Login (`graph.facebook.com`)."""

    page_id: str = Field(..., min_length=1, description="Linked Facebook Page ID.")
    ig_account_id: str = Field(..., min_length=1, description="Instagram Business Account ID.")

    @property
    def base_host(self) -> str:
        return "graph.facebook.com"

    @property
    def surface(self) -> Surface:
        return Surface.INSTAGRAM_FB


class InstagramDirectCredentials(_BaseCredentials):
    """Credentials for Instagram Messaging via Instagram Login (`graph.instagram.com`)."""

    ig_account_id: str = Field(..., min_length=1, description="Instagram Professional Account ID.")

    @property
    def base_host(self) -> str:
        return "graph.instagram.com"

    @property
    def surface(self) -> Surface:
        return Surface.INSTAGRAM_DIRECT


type Credentials = (
    WhatsAppCredentials
    | MessengerCredentials
    | InstagramFacebookCredentials
    | InstagramDirectCredentials
)

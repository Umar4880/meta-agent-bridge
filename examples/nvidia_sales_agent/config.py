"""Configuration and multi-surface credential resolution for the example agent."""

from __future__ import annotations

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from meta_agent_bridge import (
    Credentials,
    InstagramDirectCredentials,
    InstagramFacebookCredentials,
    MessengerCredentials,
    Surface,
    WhatsAppCredentials,
)


class Settings(BaseSettings):
    """Environment-backed settings for Meta surfaces and OpenAI-compatible LLM."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # OpenAI-compatible LLM (NVIDIA NIM by default)
    nvidia_api_key: SecretStr
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    nvidia_model: str = "nvidia/nemotron-3.5-lightning-30b-a3b"

    # Webhook verification
    meta_verify_token: str = "meta-agent-bridge-verify-123"
    meta_app_secret: SecretStr | None = None
    instagram_app_secret: SecretStr | None = None
    verify_signature: bool = True

    # WhatsApp
    whatsapp_access_token: SecretStr | None = None
    whatsapp_phone_number_id: str | None = None

    # Messenger
    messenger_access_token: SecretStr | None = None
    messenger_page_id: str | None = None

    # Instagram (FB Login)
    ig_fb_access_token: SecretStr | None = None
    ig_fb_page_id: str | None = None
    ig_fb_account_id: str | None = None

    # Instagram (IG Direct Login)
    ig_direct_access_token: SecretStr | None = None
    ig_direct_account_id: str | None = None
    instagram_use_direct: bool = False

    def app_secrets(self) -> list[str]:
        """Return non-empty candidate app secrets for HMAC-SHA256 verification."""
        secrets: list[str] = []
        if self.meta_app_secret is not None:
            val = self.meta_app_secret.get_secret_value().strip()
            if val:
                secrets.append(val)
        if self.instagram_app_secret is not None:
            val = self.instagram_app_secret.get_secret_value().strip()
            if val:
                secrets.append(val)
        return secrets

    def resolve_credentials(self, surface: Surface) -> Credentials | None:
        """Resolve configured credentials for a given Meta surface."""
        if (
            surface is Surface.WHATSAPP
            and self.whatsapp_access_token
            and self.whatsapp_phone_number_id
        ):
            return WhatsAppCredentials(
                access_token=self.whatsapp_access_token,
                phone_number_id=self.whatsapp_phone_number_id,
            )

        if (
            surface is Surface.MESSENGER
            and self.messenger_access_token
            and self.messenger_page_id
        ):
            return MessengerCredentials(
                access_token=self.messenger_access_token,
                page_id=self.messenger_page_id,
            )

        if (
            surface is Surface.INSTAGRAM_FB
            and self.ig_fb_access_token
            and self.ig_fb_page_id
            and self.ig_fb_account_id
        ):
            return InstagramFacebookCredentials(
                access_token=self.ig_fb_access_token,
                page_id=self.ig_fb_page_id,
                ig_account_id=self.ig_fb_account_id,
            )

        if (
            surface is Surface.INSTAGRAM_DIRECT
            and self.ig_direct_access_token
            and self.ig_direct_account_id
        ):
            return InstagramDirectCredentials(
                access_token=self.ig_direct_access_token,
                ig_account_id=self.ig_direct_account_id,
            )

        return None

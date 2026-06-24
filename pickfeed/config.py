"""Configuration loaded from environment via pydantic-settings."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Postgres
    database_url: str

    # Anthropic
    anthropic_api_key: str = ""
    extractor_model: str = "claude-sonnet-4-6"
    scout_model: str = "claude-sonnet-4-6"

    # xAI (Grok) — alternative to Anthropic
    xai_api_key: str = ""

    # X / Twitter — Playwright scraper (uses username/password)
    x_bearer_token: str = ""
    x_username: str = ""
    x_email: str = ""
    x_password: str = ""
    x_cookies_path: str = "./x_cookies.json"

    # WhatsApp Cloud API
    whatsapp_phone_number_id: str
    whatsapp_access_token: str
    whatsapp_verify_token: str
    whatsapp_app_secret: str

    # Poller
    poll_interval_seconds: int = 300

    # Webhook server
    webhook_host: str = "0.0.0.0"
    webhook_port: int = 8000


@lru_cache
def get_settings() -> Settings:
    return Settings()

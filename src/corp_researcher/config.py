"""Typed application configuration loaded from environment variables."""

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings validated via pydantic-settings."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM providers
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    openai_api_key: str | None = None
    openai_model: str = "gpt-4o-mini"

    # SEC EDGAR Fair Access Policy
    sec_user_agent: str = "AICorporateResearcher dev@example.com"
    sec_rate_limit_rps: int = Field(default=8, ge=1, le=10)

    # Storage
    database_url: str = "sqlite:///./data/researcher.db"

    # Optional access gate for public deployments
    app_access_key: str | None = None

    # Local API endpoint for Streamlit UI
    api_base_url: str = "http://127.0.0.1:8000"

    @field_validator(
        "gemini_api_key",
        "gemini_model",
        "openai_api_key",
        "openai_model",
        "sec_user_agent",
        "app_access_key",
        "api_base_url",
        mode="before",
    )
    @classmethod
    def _strip_wrapping_quotes(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip().strip('"').strip("'").strip()
            return cleaned or None if value != "" else cleaned
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()

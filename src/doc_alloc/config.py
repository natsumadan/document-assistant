"""Application configuration and LangSmith/Gemini settings."""

from __future__ import annotations

import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Gemini 2.5 Flash
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"

    # LangSmith (APAC region default)
    langsmith_tracing: bool = False
    langsmith_endpoint: str = "https://apac.api.smith.langchain.com"
    langsmith_api_key: str | None = None
    langsmith_project: str = "document-assistant"

    # Shared SQLite database
    clinic_db_path: Path = Path("clinic.db")

    # OCR / matching thresholds
    ocr_min_chars: int = 80
    auto_file_min_score: float = 0.85
    collision_delta_threshold: float = 0.15


def get_settings(db_path: str | Path | None = None) -> Settings:
    """Return Settings, optionally overriding clinic_db_path."""
    settings = Settings()
    if db_path is not None:
        settings.clinic_db_path = Path(db_path)
    return settings


def configure_langsmith(settings: Settings) -> None:
    """Propagate LangSmith APAC environment variables if tracing is enabled."""
    if settings.langsmith_tracing and settings.langsmith_api_key:
        os.environ.setdefault("LANGSMITH_TRACING", "true")
        os.environ.setdefault("LANGSMITH_ENDPOINT", settings.langsmith_endpoint)
        os.environ.setdefault("LANGSMITH_API_KEY", settings.langsmith_api_key)
        os.environ.setdefault("LANGSMITH_PROJECT", settings.langsmith_project)

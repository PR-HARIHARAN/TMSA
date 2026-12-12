"""Application configuration loaded from environment variables."""

from __future__ import annotations

from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime configuration; fails fast when required keys are missing."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # Required credentials
    groq_api_key: SecretStr = Field(
        ...,
        validation_alias=AliasChoices("GROQ_API_KEY", "groq_api_key"),
    )
    adzuna_app_id: SecretStr = Field(
        ...,
        validation_alias=AliasChoices("ADZUNA_APP_ID", "app_id", "adzuna_app_id"),
    )
    adzuna_app_key: SecretStr = Field(
        ...,
        validation_alias=AliasChoices("ADZUNA_APP_KEY", "app_key", "adzuna_app_key"),
    )

    # LLM models (Groq)
    llm_model_fast: str = "openai/gpt-oss-20b"
    llm_model_primary: str = "openai/gpt-oss-120b"
    llm_model_fallback: str = "qwen/qwen3.8-27b"

    # Adzuna API behavior
    jobs_api_mode: Literal["live", "replay"] = "replay"
    adzuna_default_country: str = "gb"

    # Agent controls & budgets
    agent_mode: Literal["simulated", "live"] = "simulated"
    approve_plan: bool = False
    max_postings_analysed: int = Field(default=400, ge=1, le=2000)
    max_api_calls_per_run: int = Field(default=10, ge=1, le=100)
    run_timeout_seconds: int = Field(default=120, ge=10, le=600)

    # Persistence & Supabase Postgres pool
    checkpointer_backend: Literal["memory", "sqlite", "supabase", "postgres"] = "supabase"
    sqlite_path: str = "talent_scout.sqlite"
    supabase_url: str = ""
    supabase_key: SecretStr = SecretStr("")
    database_url: SecretStr = Field(
        default=SecretStr(""),
        validation_alias=AliasChoices("DATABASE_URL", "SUPABASE_DB_URL", "database_url"),
    )
    db_pool_min_size: int = Field(default=1, ge=1, le=10)
    db_pool_max_size: int = Field(default=5, ge=1, le=20)

    # FastAPI & Auth
    supabase_jwt_mode: Literal["jwks", "hs256"] = "jwks"
    supabase_jwt_secret: SecretStr = SecretStr("")
    supabase_jwt_audience: str = "authenticated"
    cors_allow_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )
    max_request_body_bytes: int = Field(default=65_536, ge=1024, le=1_048_576)
    max_concurrent_runs: int = Field(default=10, ge=1, le=100)
    max_user_concurrent_runs: int = Field(default=2, ge=1, le=20)
    run_active_timeout_seconds: int = Field(default=300, ge=30, le=1800)

    # Observability
    log_level: str = "INFO"

    @field_validator("groq_api_key", "adzuna_app_id", "adzuna_app_key")
    @classmethod
    def _require_non_empty_secret(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("Required secret must not be empty")
        return value


def load_settings() -> Settings:
    """Instantiate and validate application settings from environment/.env."""
    return Settings()  # type: ignore[call-arg]

"""Application configuration loaded from environment variables."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime configuration; fails fast when required keys are missing."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # LLM (Groq)
    groq_api_key: SecretStr = Field(
        default=SecretStr(""),
        validation_alias=AliasChoices("GROQ_API_KEY", "groq_api_key"),
    )
    groq_api_keys: SecretStr = Field(
        default=SecretStr(""),
        validation_alias=AliasChoices("GROQ_API_KEYS", "groq_api_keys"),
    )
    adzuna_app_id: SecretStr = Field(
        default=SecretStr(""),
        validation_alias=AliasChoices("ADZUNA_APP_ID", "app_id", "adzuna_app_id"),
    )
    adzuna_app_key: SecretStr = Field(
        default=SecretStr(""),
        validation_alias=AliasChoices("ADZUNA_APP_KEY", "app_key", "adzuna_app_key"),
    )

    # LLM models (Groq)
    llm_model_fast: str = "openai/gpt-oss-20b"
    llm_model_primary: str = "openai/gpt-oss-120b"
    llm_model_fallback: str = "openai/gpt-oss-20b"

    # Adzuna API behavior
    jobs_api_mode: Literal["live", "replay"] = "live"
    adzuna_default_country: str = "gb"

    # Agent controls & budgets
    agent_mode: Literal["simulated", "live"] = "live"
    approve_plan: bool = True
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
    require_auth: bool = False
    allow_client_keys: bool = False
    supabase_jwt_mode: Literal["jwks", "hs256"] = "jwks"
    supabase_jwt_secret: SecretStr = SecretStr("")
    supabase_jwt_audience: str = "authenticated"
    cors_allow_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    @field_validator("cors_allow_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: object) -> list[str]:
        import json

        default = ["http://localhost:5173", "http://127.0.0.1:5173"]
        if value is None:
            return default
        if isinstance(value, list):
            return [str(v).strip().rstrip("/") for v in value if str(v).strip()] or default
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return default
            if raw.startswith("["):
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    return [str(v).strip().rstrip("/") for v in parsed if str(v).strip()] or default
            return [part.strip().rstrip("/") for part in raw.split(",") if part.strip()] or default
        return default

    max_request_body_bytes: int = Field(default=65_536, ge=1024, le=1_048_576)
    max_concurrent_runs: int = Field(default=10, ge=1, le=100)
    max_user_concurrent_runs: int = Field(default=2, ge=1, le=20)
    run_active_timeout_seconds: int = Field(default=600, ge=30, le=1800)

    # Observability
    log_level: str = "INFO"

    def get_groq_api_keys(self) -> list[SecretStr]:
        """Return deduplicated non-empty Groq API keys from GROQ_API_KEY and GROQ_API_KEYS."""
        seen: set[str] = set()
        keys: list[SecretStr] = []
        for raw_secret in (self.groq_api_key, self.groq_api_keys):
            raw = raw_secret.get_secret_value().strip()
            if not raw:
                continue
            for part in raw.replace("\n", ",").split(","):
                token = part.strip()
                if token and token not in seen:
                    seen.add(token)
                    keys.append(SecretStr(token))
        return keys

    @model_validator(mode="after")
    def _require_server_secrets_unless_byok(self) -> Settings:
        if self.allow_client_keys:
            return self
        if not self.get_groq_api_keys():
            raise ValueError("Required secret groq_api_key must not be empty")
        for field_name in ("adzuna_app_id", "adzuna_app_key"):
            val = getattr(self, field_name).get_secret_value().strip()
            if not val:
                raise ValueError(f"Required secret {field_name} must not be empty")
        return self


def load_settings() -> Settings:
    """Instantiate and validate application settings from environment/.env."""
    return Settings()

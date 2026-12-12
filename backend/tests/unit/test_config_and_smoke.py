"""P1 smoke tests for package import, Settings validation, and structured logging."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

import talent_scout
from talent_scout.config import Settings
from talent_scout.logging import configure_logging, get_logger


def test_package_imports_cleanly() -> None:
    assert hasattr(talent_scout, "Settings")
    assert hasattr(talent_scout, "main")


def test_settings_refuses_missing_required_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "GROQ_API_KEY",
        "ADZUNA_APP_ID",
        "ADZUNA_APP_KEY",
        "app_id",
        "app_key",
    ):
        monkeypatch.delenv(key, raising=False)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_settings_refuses_blank_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "   ")
    monkeypatch.setenv("ADZUNA_APP_ID", "12345678")
    monkeypatch.setenv("ADZUNA_APP_KEY", "secret-key")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_settings_accepts_canonical_and_lowercase_adzuna_aliases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_key")
    monkeypatch.setenv("app_id", "12345678")
    monkeypatch.setenv("app_key", "secret-key")

    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.groq_api_key.get_secret_value() == "gsk_test_key"
    assert settings.adzuna_app_id.get_secret_value() == "12345678"
    assert settings.adzuna_app_key.get_secret_value() == "secret-key"


def test_structured_logging_emits_valid_json(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO")
    logger = get_logger("test")
    logger.info("smoke_event", run_id="run-123")

    captured = capsys.readouterr().out.strip()
    payload = json.loads(captured)
    assert payload["event"] == "smoke_event"
    assert payload["run_id"] == "run-123"
    assert payload["level"] == "info"
    assert "timestamp" in payload


def test_cors_allow_origins_accepts_plain_url_csv_json_and_blank(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for raw, expected in [
        ("https://tmsa.vercel.app/", ["https://tmsa.vercel.app"]),
        (
            "https://a.vercel.app, http://localhost:5173",
            ["https://a.vercel.app", "http://localhost:5173"],
        ),
        ('["https://b.vercel.app"]', ["https://b.vercel.app"]),
        ("", ["http://localhost:5173", "http://127.0.0.1:5173"]),
    ]:
        monkeypatch.setenv("ALLOW_CLIENT_KEYS", "true")
        monkeypatch.setenv("CORS_ALLOW_ORIGINS", raw)
        cfg = Settings(_env_file=None)  # type: ignore[call-arg]
        assert cfg.cors_allow_origins == expected

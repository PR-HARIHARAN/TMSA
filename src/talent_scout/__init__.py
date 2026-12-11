"""Talent Market Scout Agent package."""

from __future__ import annotations

from talent_scout.config import Settings, load_settings
from talent_scout.logging import configure_logging, get_logger

__all__ = ["Settings", "configure_logging", "get_logger", "load_settings", "main"]


def main() -> None:
    """CLI entrypoint: validates configuration and initializes logging."""
    settings = load_settings()
    configure_logging(settings.log_level)
    logger = get_logger("talent_scout")
    logger.info(
        "talent_scout_initialized",
        jobs_api_mode=settings.jobs_api_mode,
        checkpointer_backend=settings.checkpointer_backend,
    )

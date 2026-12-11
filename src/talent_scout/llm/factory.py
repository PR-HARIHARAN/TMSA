"""Provider-agnostic LLM factory configured for Groq models."""

from __future__ import annotations

from typing import Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_groq import ChatGroq

from talent_scout.config import Settings

ModelTier = Literal["fast", "primary", "fallback"]


def build_chat_model(
    tier: ModelTier = "primary",
    *,
    settings: Settings,
    temperature: float = 0.0,
    timeout: float = 30.0,
) -> BaseChatModel:
    """Instantiate a Groq chat model for the requested tier."""
    model_map: dict[ModelTier, str] = {
        "fast": settings.llm_model_fast,
        "primary": settings.llm_model_primary,
        "fallback": settings.llm_model_fallback,
    }
    return ChatGroq(
        model=model_map[tier],
        api_key=settings.groq_api_key,
        temperature=temperature,
        max_retries=2,
        timeout=timeout,
    )

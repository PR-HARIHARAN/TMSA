"""Checkpointer factory for durable human-in-the-loop state persistence."""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver


def build_checkpointer(
    backend: str = "memory",
    *,
    supabase_url: str = "",
    supabase_key: str = "",
) -> BaseCheckpointSaver[Any]:
    """Return the configured LangGraph checkpointer."""
    if backend == "memory":
        return InMemorySaver()

    if backend == "supabase":
        if not supabase_url.strip() or not supabase_key.strip():
            raise ValueError(
                "SUPABASE_URL and SUPABASE_KEY are required when CHECKPOINTER_BACKEND=supabase"
            )
        try:
            from langgraph_checkpoint_supabase import SupabaseSaver  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "langgraph-checkpoint-supabase is not installed; "
                "install it for Supabase persistence"
            ) from exc
        return SupabaseSaver(url=supabase_url, key=supabase_key)  # type: ignore[no-any-return]

    raise ValueError(f"Unsupported checkpointer backend: {backend!r}")

"""Checkpointer factory for durable human-in-the-loop state persistence."""

from __future__ import annotations

import sqlite3
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver

ALLOWED_MSGPACK_MODULES: tuple[tuple[str, str], ...] = (
    ("talent_scout.models.request", "HiringRequest"),
    ("talent_scout.models.request", "RequestAssessment"),
    ("talent_scout.models.request", "ClarificationResponse"),
    ("talent_scout.models.request", "SearchPlan"),
    ("talent_scout.models.posting", "Posting"),
    ("talent_scout.models.posting", "FetchEvent"),
    ("talent_scout.models.analysis", "PostingExtraction"),
    ("talent_scout.models.analysis", "BatchExtractionResult"),
    ("talent_scout.models.analysis", "BatchAnalysis"),
    ("talent_scout.models.analysis", "MarketStats"),
    ("talent_scout.models.brief", "Insight"),
    ("talent_scout.models.brief", "Recommendation"),
    ("talent_scout.models.brief", "EvidenceItem"),
    ("talent_scout.models.brief", "MarketBrief"),
    ("talent_scout.state", "RunMeta"),
)


def build_serde() -> JsonPlusSerializer:
    """Return a JsonPlusSerializer explicitly allowlisting domain Pydantic models."""
    return JsonPlusSerializer(allowed_msgpack_modules=ALLOWED_MSGPACK_MODULES)


def build_checkpointer(
    backend: str = "memory",
    *,
    sqlite_path: str = "talent_scout.sqlite",
    supabase_url: str = "",
    supabase_key: str = "",
) -> BaseCheckpointSaver[Any]:
    """Return the configured LangGraph checkpointer."""
    serde = build_serde()

    if backend == "memory":
        return InMemorySaver(serde=serde)

    if backend == "sqlite":
        conn = sqlite3.connect(sqlite_path, check_same_thread=False)
        saver = SqliteSaver(conn, serde=serde)
        saver.setup()
        return saver

    if backend == "supabase":
        if not supabase_url.strip() or not supabase_key.strip():
            raise ValueError(
                "SUPABASE_URL and SUPABASE_KEY are required when CHECKPOINTER_BACKEND=supabase"
            )
        from langgraph_checkpoint_supabase import (  # type: ignore[import-untyped]
            SupabaseSaver,
        )
        from supabase import create_client

        client = create_client(supabase_url, supabase_key)
        return SupabaseSaver(client, serde=serde)  # type: ignore[no-any-return]

    raise ValueError(f"Unsupported checkpointer backend: {backend!r}")

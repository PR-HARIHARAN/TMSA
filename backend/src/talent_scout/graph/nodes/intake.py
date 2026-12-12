"""Intake node: initializes run metadata and default state counters."""

from __future__ import annotations

import uuid
from typing import Any

from talent_scout.state import AgentState, RunMeta


def intake_request(state: AgentState) -> dict[str, Any]:
    """Normalize initial state and assign a run_id if not already present."""
    existing_meta = state.get("run_meta")
    if existing_meta is None or not existing_meta.run_id:
        run_meta = RunMeta(run_id=str(uuid.uuid4()))
    else:
        run_meta = existing_meta

    return {
        "clarify_rounds": state.get("clarify_rounds", 0),
        "retries_used": state.get("retries_used", 0),
        "insufficient": state.get("insufficient", False),
        "validation_errors": state.get("validation_errors", []),
        "brief_attempts": state.get("brief_attempts", 0),
        "run_meta": run_meta,
    }

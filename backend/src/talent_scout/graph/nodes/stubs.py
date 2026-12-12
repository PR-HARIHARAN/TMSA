"""Stubbed downstream nodes for P2 graph skeleton verification."""

from __future__ import annotations

from typing import Any

from talent_scout.models.analysis import MarketStats
from talent_scout.models.brief import MarketBrief, Recommendation
from talent_scout.state import AgentState


def approve_plan(state: AgentState) -> dict[str, Any]:
    """Pass-through plan approval node (optional pause wired in P3)."""
    return {}


def fetch_postings(state: AgentState) -> dict[str, Any]:
    """P2 stub for Adzuna job fetching."""
    return {"postings": [], "insufficient": False}


def broaden_search(state: AgentState) -> dict[str, Any]:
    """P2 stub for search broadening."""
    return {"retries_used": state.get("retries_used", 0) + 1}


def dispatch_batches(state: AgentState) -> dict[str, Any]:
    """P2 stub for batch dispatch preparation."""
    return {}


def analyse_batch(state: AgentState) -> dict[str, Any]:
    """P2 stub for parallel batch analysis."""
    return {"batch_results": []}


def merge_analysis(state: AgentState) -> dict[str, Any]:
    """P2 stub for merging batch extractions."""
    return {}


def compute_stats(state: AgentState) -> dict[str, Any]:
    """P2 stub for deterministic stats computation."""
    postings = state.get("postings", [])
    return {
        "stats": MarketStats(
            total_fetched=len(postings),
            total_relevant=len(postings),
        )
    }


def write_brief(state: AgentState) -> dict[str, Any]:
    """P2 stub for structured brief generation."""
    req = state["request"]
    brief = MarketBrief(
        summary=(
            f"P2 skeleton run for {req.role} in {req.location}. "
            "Fetching and analysis are stubbed in this phase."
        ),
        insights=[],
        recommendations=[
            Recommendation(
                target_title=req.role,
                salary_band="Pending P4/P5 stats",
                top_skills=[],
            )
        ],
        outlook="Competitive",
        outlook_reason="Stubbed outlook pending P4/P5 market statistics.",
        run_notes=[],
    )
    return {"brief": brief, "brief_attempts": state.get("brief_attempts", 0) + 1}


def validate_brief(state: AgentState) -> dict[str, Any]:
    """P2 stub for brief validation."""
    return {"validation_errors": []}


def finalize(state: AgentState) -> dict[str, Any]:
    """Attach run notes (questions, answers, assumptions) to the final brief."""
    brief = state.get("brief")
    if brief is None:
        return {}

    notes = list(brief.run_notes)
    questions = state.get("questions", [])
    answers = state.get("answers", [])
    assumptions = state.get("assumptions", [])
    if questions:
        notes.append(f"Clarification rounds: {state.get('clarify_rounds', 0)}")
        for q, a in zip(questions, answers, strict=False):
            notes.append(f"Q: {q} | A: {a}")
    for assumption in assumptions:
        notes.append(f"Assumption: {assumption}")

    return {"brief": brief.model_copy(update={"run_notes": notes})}

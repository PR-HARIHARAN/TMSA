"""Conditional edge routers for the Talent Market Scout graph."""

from __future__ import annotations

from typing import Literal

from talent_scout.state import AgentState


def route_after_chat(state: AgentState) -> Literal["intake_request", "__end__"]:
    """Enter the market scout pipeline when requested via tool call, else end chat turn."""
    if state.get("should_run_scout", True):
        return "intake_request"
    return "__end__"


def route_after_assess(state: AgentState) -> Literal["plan_search", "ask_user"]:
    """Route to search planning when clear, otherwise pause for user clarification."""
    assessment = state.get("assessment")
    if assessment is not None and assessment.is_clear:
        return "plan_search"
    return "ask_user"


def route_after_sufficiency(
    state: AgentState,
) -> Literal["dispatch_batches", "broaden_search"]:
    """Route to batch analysis when sufficient or retries exhausted, else broaden."""
    if not state.get("insufficient", False) or state.get("retries_used", 0) >= 2:
        return "dispatch_batches"
    return "broaden_search"


def route_after_validate(state: AgentState) -> Literal["finalize", "write_brief"]:
    """Route to finalize when valid or retry cap (2) reached, else rewrite brief."""
    errors = state.get("validation_errors", [])
    attempts = state.get("brief_attempts", 0)
    if not errors or attempts >= 2:
        return "finalize"
    return "write_brief"

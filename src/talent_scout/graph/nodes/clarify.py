"""Human-in-the-loop clarification node using LangGraph interrupt()."""

from __future__ import annotations

from typing import Any

from langgraph.types import interrupt

from talent_scout.models.request import ClarificationResponse
from talent_scout.state import AgentState


def ask_user(state: AgentState) -> dict[str, Any]:
    """Pause graph execution for user answers and merge them into state.

    Idempotent before interrupt(): no external side effects occur prior to the pause.
    """
    assessment = state.get("assessment")
    questions = assessment.questions if assessment else []
    reason = assessment.reason if assessment else "Additional clarification is required."
    next_round = state.get("clarify_rounds", 0) + 1

    payload = {
        "questions": questions,
        "reason": reason,
        "round": next_round,
    }
    raw_response = interrupt(payload, response_schema=ClarificationResponse)

    if isinstance(raw_response, ClarificationResponse):
        parsed = raw_response
    elif isinstance(raw_response, dict):
        parsed = ClarificationResponse.model_validate(raw_response)
    else:
        parsed = ClarificationResponse(answers=[str(raw_response)])

    updated_request = state["request"].model_copy(
        update={
            field: value
            for field in ("role", "location", "seniority", "remote", "currency")
            if (value := getattr(parsed, field)) is not None
        }
    )

    return {
        "request": updated_request,
        "questions": questions,
        "answers": parsed.answers,
        "clarify_rounds": next_round,
    }

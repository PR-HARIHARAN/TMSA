"""Human-in-the-loop clarification node using LangGraph interrupt()."""

from __future__ import annotations

from typing import Any

from langgraph.types import interrupt

from talent_scout.graph.nodes.assess import AMBIGUOUS_ROLES, BROAD_LOCATIONS
from talent_scout.models.request import ClarificationResponse, HiringRequest
from talent_scout.state import AgentState

_VAGUE_MARKERS: tuple[str, ...] = (
    "not sure",
    "don't know",
    "dont know",
    "no preference",
    "anything",
    "anywhere",
    "statewide",
    "nationwide",
    "whatever",
    "either",
    "still any",
    "flexible",
)


def _is_vague_answer(answer: str) -> bool:
    norm = " ".join(answer.lower().split())
    if not norm or norm in ("any", "n/a", "na", "none"):
        return True
    return any(marker in norm for marker in _VAGUE_MARKERS)


def _infer_updates_from_qa(
    request: HiringRequest,
    questions: list[str],
    answers: list[str],
) -> dict[str, Any]:
    """Extract role/location/seniority/remote from free-text Q&A when overrides are omitted."""
    updates: dict[str, Any] = {}
    for q, a in zip(questions, answers, strict=False):
        ans = a.strip()
        if not ans or _is_vague_answer(ans):
            continue
        ql = q.lower()
        al = " ".join(ans.lower().split())

        if any(
            k in ql
            for k in (
                "role",
                "specialization",
                "discipline",
                "job family",
                "domain",
                "stack",
                "title",
                "position",
            )
        ):
            if al not in AMBIGUOUS_ROLES:
                updates["role"] = ans
            continue

        if any(k in ql for k in ("work mode", "on-site", "onsite", "hybrid", "remote")):
            if "remote" in al and "hybrid" not in al and "site" not in al:
                updates["remote"] = "remote"
            elif "hybrid" in al:
                updates["remote"] = "hybrid"
            elif "on-site" in al or "onsite" in al or "in office" in al:
                updates["remote"] = "onsite"
            if any(k in ql for k in ("city", "location", "where", "focus on")):
                loc_norm = " ".join(request.location.lower().split())
                if "remote" in al and "hybrid" not in al and "site" not in al:
                    if not loc_norm or loc_norm in BROAD_LOCATIONS:
                        updates["location"] = "Remote"
                elif al not in BROAD_LOCATIONS and al not in (
                    "onsite",
                    "on-site",
                    "hybrid",
                    "in office",
                    "in-office",
                ):
                    updates["location"] = ans
            continue

        if any(k in ql for k in ("city", "location", "where", "region")):
            if al not in BROAD_LOCATIONS:
                updates["location"] = ans
            continue

        if any(k in ql for k in ("experience", "years", "seniority", "level")):
            updates["seniority"] = ans[:64]

    return updates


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

    updates = _infer_updates_from_qa(state["request"], questions, parsed.answers)
    for field in ("role", "location", "seniority", "remote", "currency"):
        value = getattr(parsed, field)
        if value is not None:
            updates[field] = value

    updated_request = state["request"].model_copy(update=updates)

    return {
        "request": updated_request,
        "questions": questions,
        "answers": parsed.answers,
        "clarify_rounds": next_round,
    }

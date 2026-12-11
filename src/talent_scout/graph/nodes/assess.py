"""Request clarity assessment node with deterministic ambiguity guards."""

from __future__ import annotations

from typing import Any

from talent_scout.models.request import HiringRequest, RequestAssessment
from talent_scout.state import AgentState

AMBIGUOUS_ROLES: frozenset[str] = frozenset(
    {
        "engineer",
        "developer",
        "programmer",
        "manager",
        "analyst",
        "specialist",
        "consultant",
        "lead",
        "architect",
        "designer",
    }
)

BROAD_LOCATIONS: frozenset[str] = frozenset(
    {
        "texas",
        "california",
        "florida",
        "new york state",
        "india",
        "uk",
        "united kingdom",
        "us",
        "usa",
        "united states",
        "europe",
        "asia",
        "canada",
        "australia",
    }
)


def evaluate_request_clarity(request: HiringRequest) -> RequestAssessment:
    """Apply deterministic clarity checks to a HiringRequest."""
    ambiguous_fields: list[str] = []
    questions: list[str] = []
    reasons: list[str] = []

    role_norm = " ".join(request.role.lower().split())
    loc_norm = " ".join(request.location.lower().split())

    if not role_norm or role_norm in AMBIGUOUS_ROLES:
        ambiguous_fields.append("role")
        questions.append(
            f"What specific {request.role.strip() or 'role'} specialization or domain "
            "(e.g., Backend Software Engineer, Data Engineer, DevOps Engineer) are you hiring for?"
        )
        reasons.append("Role is too broad to target relevant job postings.")

    if not loc_norm or loc_norm in BROAD_LOCATIONS:
        ambiguous_fields.append("location")
        questions.append(
            f"Which city in {request.location.strip() or 'your target region'} should we focus on, "
            "or should we search statewide/remote?"
        )
        reasons.append("Location is a broad state or country rather than a city.")

    return RequestAssessment(
        is_clear=len(ambiguous_fields) == 0,
        ambiguous_fields=ambiguous_fields,
        questions=questions[:3],
        reason=" ".join(reasons),
    )


def assess_request(state: AgentState) -> dict[str, Any]:
    """Assess whether the request is clear or requires human clarification."""
    request = state["request"]
    clarify_rounds = state.get("clarify_rounds", 0)
    assessment = evaluate_request_clarity(request)

    if not assessment.is_clear and clarify_rounds >= 2:
        assumptions = [
            f"Proceeding after {clarify_rounds} clarification rounds with broad "
            f"{field}={getattr(request, field)!r}."
            for field in assessment.ambiguous_fields
        ]
        resolved = RequestAssessment(
            is_clear=True,
            ambiguous_fields=assessment.ambiguous_fields,
            questions=[],
            reason="Clarification round cap (2) reached; proceeding with recorded assumptions.",
        )
        return {"assessment": resolved, "assumptions": assumptions}

    return {"assessment": assessment}

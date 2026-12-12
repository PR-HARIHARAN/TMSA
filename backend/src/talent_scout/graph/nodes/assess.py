"""Request clarity assessment node: deterministic guards layered with optional LLM assessment."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel

from talent_scout.llm.prompts.assess import build_assess_messages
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


def _apply_clarification_cap(
    assessment: RequestAssessment,
    request: HiringRequest,
    clarify_rounds: int,
) -> dict[str, Any]:
    """Resolve ambiguity with explicit recorded assumptions once max rounds (2) are reached."""
    fields = assessment.ambiguous_fields or ["request"]
    assumptions = [
        f"Proceeding after {clarify_rounds} clarification rounds with broad "
        f"{field}={getattr(request, field, request.role)!r}."
        for field in fields
    ]
    resolved = RequestAssessment(
        is_clear=True,
        ambiguous_fields=assessment.ambiguous_fields,
        questions=[],
        reason="Clarification round cap (2) reached; proceeding with recorded assumptions.",
    )
    return {"assessment": resolved, "assumptions": assumptions}


def make_assess_request_node(
    *,
    assess_model: BaseChatModel | None = None,
    fallback_model: BaseChatModel | None = None,
) -> Callable[[AgentState], dict[str, Any]]:
    """Build assess_request using deterministic guards followed by optional LLM assessment."""

    def _run_assess(state: AgentState) -> dict[str, Any]:
        request = state["request"]
        clarify_rounds = state.get("clarify_rounds", 0)

        # Layer 1: fast deterministic floor for known obvious traps (0 tokens)
        assessment = evaluate_request_clarity(request)

        # Layer 2: dynamic LLM assessment when deterministic floor passes
        if assessment.is_clear and assess_model is not None:
            messages = build_assess_messages(
                request=request,
                questions=state.get("questions", []),
                answers=state.get("answers", []),
                clarify_rounds=clarify_rounds,
            )
            for model in (assess_model, fallback_model):
                if model is None:
                    continue
                try:
                    structured = model.with_structured_output(RequestAssessment)
                    raw = structured.invoke(messages)
                    llm_assessment = (
                        raw
                        if isinstance(raw, RequestAssessment)
                        else RequestAssessment.model_validate(raw)
                    )
                    assessment = llm_assessment
                    break
                except Exception:
                    continue

        if not assessment.is_clear and clarify_rounds >= 2:
            return _apply_clarification_cap(assessment, request, clarify_rounds)

        return {"assessment": assessment}

    return _run_assess


assess_request = make_assess_request_node()

"""Request clarity assessment node: deterministic guards layered with optional LLM assessment."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel

from talent_scout.llm.factory import invoke_structured_with_fallback
from talent_scout.llm.prompts.assess import build_assess_messages
from talent_scout.models.request import HiringRequest, RequestAssessment
from talent_scout.state import AgentState

AMBIGUOUS_ROLES: frozenset[str] = frozenset(
    {
        "engineer",
        "senior engineer",
        "junior engineer",
        "lead engineer",
        "staff engineer",
        "principal engineer",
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


_SALARY_QUESTION_TERMS: tuple[str, ...] = (
    "salary",
    "compensation",
    "pay range",
    "budget",
    "ctc",
    "expected pay",
    "hourly rate",
    "currency",
)
_EXPERIENCE_QUESTION = (
    "How many years of experience are you targeting for this role "
    "(e.g., 0-2 years junior, 3-5 years mid-level, 6+ years senior)?"
)


def _sanitize_questions(
    assessment: RequestAssessment,
    request: HiringRequest,
) -> RequestAssessment:
    """Drop salary or redundant location questions and substitute years-of-experience."""
    if assessment.is_clear or not assessment.questions:
        return assessment

    loc_norm = " ".join(request.location.lower().split())
    location_already_clear = (
        bool(loc_norm)
        and loc_norm not in BROAD_LOCATIONS
        and "location" not in assessment.ambiguous_fields
    )

    kept: list[str] = []
    dropped_salary = False
    for q in assessment.questions:
        ql = q.lower()
        if any(term in ql for term in _SALARY_QUESTION_TERMS):
            dropped_salary = True
            continue
        if location_already_clear and any(
            phrase in ql for phrase in ("which city", "what city", "which location", "target city")
        ):
            continue
        kept.append(q)

    has_experience_q = any("experience" in q.lower() or "years" in q.lower() for q in kept)
    if (dropped_salary or not kept) and not request.seniority and not has_experience_q:
        kept.append(_EXPERIENCE_QUESTION)

    if not kept:
        kept.append(_EXPERIENCE_QUESTION)

    return assessment.model_copy(update={"questions": kept[:3]})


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


def _apply_resolved_fields(
    request: HiringRequest,
    assessment: RequestAssessment,
) -> HiringRequest:
    """Merge non-empty resolved_* fields from LLM assessment into HiringRequest."""
    updates: dict[str, Any] = {}
    if assessment.resolved_role and assessment.resolved_role.strip():
        candidate_role = assessment.resolved_role.strip()
        if " ".join(candidate_role.lower().split()) not in AMBIGUOUS_ROLES:
            updates["role"] = candidate_role
    if assessment.resolved_location and assessment.resolved_location.strip():
        candidate_loc = assessment.resolved_location.strip()
        if " ".join(candidate_loc.lower().split()) not in BROAD_LOCATIONS:
            updates["location"] = candidate_loc
    if assessment.resolved_seniority and assessment.resolved_seniority.strip():
        updates["seniority"] = assessment.resolved_seniority.strip()
    if assessment.resolved_remote is not None:
        updates["remote"] = assessment.resolved_remote
    return request.model_copy(update=updates) if updates else request


def make_assess_request_node(
    *,
    assess_model: BaseChatModel | None = None,
    fallback_model: BaseChatModel | None = None,
) -> Callable[[AgentState], dict[str, Any]]:
    """Build assess_request using deterministic guards followed by optional LLM assessment."""

    def _run_assess(state: AgentState) -> dict[str, Any]:
        request = state["request"]
        orig_request = request
        clarify_rounds = state.get("clarify_rounds", 0)

        # Layer 1: fast deterministic floor for known obvious traps (0 tokens)
        det_assessment = evaluate_request_clarity(request)
        assessment = det_assessment

        # Layer 2: dynamic LLM assessment when floor passes, or after user Q&A
        if (det_assessment.is_clear or clarify_rounds > 0) and assess_model is not None:
            messages = build_assess_messages(
                request=request,
                questions=state.get("questions", []),
                answers=state.get("answers", []),
                clarify_rounds=clarify_rounds,
            )
            with contextlib.suppress(Exception):
                llm_assessment = invoke_structured_with_fallback(
                    (assess_model, fallback_model),
                    RequestAssessment,
                    messages,
                )
                request = _apply_resolved_fields(request, llm_assessment)
                recheck = evaluate_request_clarity(request)
                assessment = llm_assessment if recheck.is_clear else recheck
            assessment = _sanitize_questions(assessment, request)

        if not assessment.is_clear and clarify_rounds >= 2:
            cap_out = _apply_clarification_cap(assessment, request, clarify_rounds)
            if request != orig_request:
                cap_out["request"] = request
            return cap_out

        out: dict[str, Any] = {"assessment": assessment}
        if request != orig_request:
            out["request"] = request
        return out

    return _run_assess


assess_request = make_assess_request_node()

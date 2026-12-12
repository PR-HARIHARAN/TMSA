"""Prompt builder for dynamic LLM-based hiring request clarity assessment."""

from __future__ import annotations

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from talent_scout.models.request import HiringRequest

ASSESS_SYSTEM_PROMPT = (
    "You evaluate whether a hiring request is specific enough to search job postings cleanly. "
    "Return a structured RequestAssessment (is_clear, ambiguous_fields, questions, reason). "
    "Mark is_clear=True ONLY when both apply: "
    "(1) role names a concrete discipline or job family (e.g., 'Data Analyst', "
    "'Backend Python Engineer', 'DevOps Engineer'), not a generic title like "
    "'Junior Developer', 'Tech Lead', 'Manager', or 'Staff'; "
    "(2) location specifies a city or explicit 'remote', not a broad region/continent/state "
    "(e.g., 'Bay Area', 'EMEA', 'Texas', 'India') unless remote='remote'. "
    "If prior Q&A already resolves the ambiguity, mark is_clear=True. "
    "When is_clear=False, ask 1 to 3 concise, targeted clarifying questions."
)


def build_assess_messages(
    *,
    request: HiringRequest,
    questions: list[str] | None = None,
    answers: list[str] | None = None,
    clarify_rounds: int = 0,
) -> list[BaseMessage]:
    """Build messages for structured RequestAssessment."""
    qa_lines = []
    if questions and answers:
        for q, a in zip(questions, answers, strict=False):
            qa_lines.append(f"- Q: {q} | A: {a}")
    qa_block = "\n".join(qa_lines) if qa_lines else "None"

    human_body = (
        f"HiringRequest:\n"
        f"- role: {request.role!r}\n"
        f"- location: {request.location!r}\n"
        f"- seniority: {request.seniority!r}\n"
        f"- remote: {request.remote!r}\n"
        f"- currency: {request.currency!r}\n"
        f"- notes: {request.notes!r}\n"
        f"Clarification rounds completed: {clarify_rounds}\n"
        f"Prior Q&A:\n{qa_block}"
    )
    return [
        SystemMessage(content=ASSESS_SYSTEM_PROMPT),
        HumanMessage(content=human_body),
    ]

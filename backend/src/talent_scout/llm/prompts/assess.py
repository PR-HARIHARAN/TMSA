"""Prompt builder for dynamic LLM-based hiring request clarity assessment."""

from __future__ import annotations

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from talent_scout.models.request import HiringRequest

ASSESS_SYSTEM_PROMPT = (
    "You evaluate whether a hiring request is specific enough to search job postings cleanly. "
    "Return a structured RequestAssessment (is_clear, ambiguous_fields, questions, reason, "
    "resolved_role, resolved_location, resolved_seniority, resolved_remote). "
    "Mark is_clear=True ONLY when both apply: "
    "(1) role (or resolved_role from Prior Q&A) names a concrete discipline or job family "
    "(e.g., 'Data Analyst', 'Backend Engineer', 'DevOps Engineer'), not a generic title like "
    "'Senior Engineer', 'Junior Developer', 'Tech Lead', 'Manager', or 'Staff'; "
    "(2) location (or resolved_location from Prior Q&A) specifies a city or explicit 'remote', "
    "not a broad region/continent/state (e.g., 'Bay Area', 'EMEA', 'Texas', 'India') unless "
    "remote='remote'. "
    "CRITICAL RULES: "
    "(a) If location ALREADY specifies a city (e.g., 'Bangalore', 'London', 'Austin'), NEVER ask "
    "about location or city again. "
    "(b) NEVER ask about salary range, expected pay, compensation, budget, or currency — "
    "discovering market compensation is one of our primary outputs. "
    "(c) When Prior Q&A resolves any ambiguity or specifies role, location, years of experience, "
    "or work mode, YOU MUST populate resolved_role, resolved_location, resolved_seniority, "
    "and/or resolved_remote with the concrete values so downstream search uses them. "
    "(d) When is_clear=False, ask 1 to 3 concise questions ONLY about missing/ambiguous role "
    "specialization, city (only if location is broad/missing), work mode, or years of experience."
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

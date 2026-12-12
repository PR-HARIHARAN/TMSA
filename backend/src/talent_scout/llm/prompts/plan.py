"""Prompt and structured schema for dynamic SearchPlan generation."""

from __future__ import annotations

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from talent_scout.models.request import HiringRequest

SUPPORTED_ADZUNA_COUNTRIES: tuple[str, ...] = (
    "gb",
    "us",
    "in",
    "ca",
    "au",
    "de",
    "fr",
    "nl",
    "sg",
    "nz",
    "za",
    "br",
    "mx",
    "pl",
    "at",
    "ch",
    "be",
    "it",
    "es",
)


class SearchPlanDraft(BaseModel):
    """LLM-generated tiered title variants and country resolution."""

    title_variants: list[str] = Field(
        default_factory=list,
        min_length=1,
        max_length=3,
        description="Primary exact/synonym job titles to search first.",
    )
    secondary_variants: list[str] = Field(
        default_factory=list,
        max_length=3,
        description="Adjacent role titles to promote if initial results are thin.",
    )
    broad_variants: list[str] = Field(
        default_factory=list,
        max_length=3,
        description="Broader parent job-family titles as a wider fallback tier.",
    )
    country: str = Field(
        default="gb",
        description=f"2-letter Adzuna country code from {list(SUPPORTED_ADZUNA_COUNTRIES)}.",
    )
    normalized_location: str = Field(
        default="",
        description="Cleaned city/region for Adzuna 'where' param, or empty string if remote.",
    )


PLAN_SYSTEM_PROMPT = (
    "You convert a HiringRequest into a search plan for the Adzuna jobs API. "
    "Generate 1-2 primary title_variants (including obvious acronym expansions like "
    "'ML Engineer' -> 'Machine Learning Engineer'), 1-2 secondary_variants (adjacent roles), "
    "and 1-2 broad_variants (broader job family). "
    f"Pick country strictly from {list(SUPPORTED_ADZUNA_COUNTRIES)} for the location/currency. "
    "Keep normalized_location to the city/region, or empty string if remote-only."
)


def build_plan_messages(request: HiringRequest) -> list[BaseMessage]:
    """Build messages for structured SearchPlanDraft generation."""
    human_body = (
        f"role: {request.role!r}\n"
        f"location: {request.location!r}\n"
        f"seniority: {request.seniority!r}\n"
        f"remote: {request.remote!r}\n"
        f"currency: {request.currency!r}\n"
        f"notes: {request.notes!r}"
    )
    return [
        SystemMessage(content=PLAN_SYSTEM_PROMPT),
        HumanMessage(content=human_body),
    ]

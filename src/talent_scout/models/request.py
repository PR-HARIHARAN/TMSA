"""Request, assessment, clarification, and search plan models."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class HiringRequest(BaseModel):
    """Structured user hiring request entering the graph."""

    role: str = Field(..., min_length=1, max_length=200)
    location: str = Field(..., min_length=1, max_length=200)
    seniority: str | None = Field(default=None, max_length=64)
    remote: Literal["remote", "hybrid", "onsite", "any"] = "any"
    currency: str | None = Field(default=None, max_length=8)
    notes: str | None = Field(default=None, max_length=500)


class RequestAssessment(BaseModel):
    """Result of evaluating whether a hiring request is clear enough to search."""

    is_clear: bool
    ambiguous_fields: list[str] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list, max_length=3)
    reason: str = ""


class ClarificationResponse(BaseModel):
    """Typed resume payload expected from the human-in-the-loop pause."""

    answers: list[str] = Field(default_factory=list, min_length=1, max_length=3)
    role: str | None = None
    location: str | None = None
    seniority: str | None = None
    remote: Literal["remote", "hybrid", "onsite", "any"] | None = None
    currency: str | None = None


class SearchPlan(BaseModel):
    """Normalized search strategy derived from a clear HiringRequest."""

    title_variants: list[str] = Field(default_factory=list)
    country: str = "gb"
    location: str = ""
    max_days_old: int = 30
    target_count: int = 200
    approved: bool = True

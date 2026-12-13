"""Request, assessment, clarification, and search plan models."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")


class HiringRequest(BaseModel):
    """Structured user hiring request entering the graph."""

    role: str = Field(..., min_length=1, max_length=200)
    location: str = Field(..., min_length=1, max_length=200)
    seniority: str | None = Field(default=None, max_length=64)
    remote: Literal["remote", "hybrid", "onsite", "any"] = "any"
    currency: str | None = Field(default=None, max_length=8)
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("role", "location")
    @classmethod
    def _reject_blank_or_control(cls, value: str) -> str:
        cleaned = _CONTROL_CHAR_RE.sub("", value).strip()
        if not cleaned or not any(ch.isalnum() for ch in cleaned):
            raise ValueError(
                "Field must contain alphanumeric text and not be blank or symbols-only"
            )
        return cleaned


class RequestAssessment(BaseModel):
    """Result of evaluating whether a hiring request is clear enough to search."""

    is_clear: bool
    ambiguous_fields: list[str] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list, max_length=3)
    reason: str = ""
    resolved_role: str | None = None
    resolved_location: str | None = None
    resolved_seniority: str | None = None
    resolved_remote: Literal["remote", "hybrid", "onsite", "any"] | None = None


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

    role: str = ""
    seniority: str | None = None
    remote: Literal["remote", "hybrid", "onsite", "any"] = "any"
    title_variants: list[str] = Field(default_factory=list)
    secondary_variants: list[str] = Field(default_factory=list)
    broad_variants: list[str] = Field(default_factory=list)
    country: str = "gb"
    location: str = ""
    max_days_old: int = 30
    target_count: int = 200
    approved: bool = True

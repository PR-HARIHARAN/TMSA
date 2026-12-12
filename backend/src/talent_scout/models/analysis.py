"""Per-posting extraction, batch analysis, and deterministic stats models."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator


class PostingExtraction(BaseModel):
    """Structured LLM extraction for a single posting (no tools, schema-only)."""

    posting_id: str
    relevant: bool
    seniority: str | None = None
    skills: list[str] = Field(default_factory=list)
    irrelevance_reason: str | None = None

    @field_validator("skills", mode="before")
    @classmethod
    def _coerce_null_skills(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            return [value.strip()] if value.strip() else []
        if isinstance(value, list):
            return [str(item).strip() for item in value if item is not None and str(item).strip()]
        return []


class BatchExtractionResult(BaseModel):
    """Structured output wrapper returned by the batch extraction LLM."""

    extractions: list[PostingExtraction] = Field(default_factory=list)


class BatchAnalysis(BaseModel):
    """Result of analysing one batch of postings."""

    batch_index: int
    extractions: list[PostingExtraction] = Field(default_factory=list)
    failed: bool = False
    error: str | None = None


class MarketStats(BaseModel):
    """Deterministically computed statistics from stored postings."""

    total_fetched: int = 0
    total_relevant: int = 0
    disclosed_salary_count: int = 0
    disclosure_share: float = 0.0
    salary_median: float | None = None
    salary_q1: float | None = None
    salary_q3: float | None = None
    currency: str = ""
    top_skills: list[tuple[str, int]] = Field(default_factory=list)
    top_employers: list[tuple[str, int]] = Field(default_factory=list)
    top_titles: list[tuple[str, int]] = Field(default_factory=list)
    median_age_days: float | None = None
    batches_total: int = 0
    batches_succeeded: int = 0
    batches_failed: int = 0
    outliers_trimmed: int = 0
    salary_converted_share: float = 0.0
    salary_assumptions: list[str] = Field(default_factory=list)
    relevant_ids: list[str] = Field(default_factory=list)
    salary_evidence_ids: list[str] = Field(default_factory=list)
    skill_evidence_ids: dict[str, list[str]] = Field(default_factory=dict)

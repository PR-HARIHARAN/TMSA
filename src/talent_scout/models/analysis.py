"""Per-posting extraction, batch analysis, and deterministic stats models."""

from __future__ import annotations

from pydantic import BaseModel, Field


class PostingExtraction(BaseModel):
    """Structured LLM extraction for a single posting (no tools, schema-only)."""

    posting_id: str
    relevant: bool
    seniority: str | None = None
    skills: list[str] = Field(default_factory=list)
    irrelevance_reason: str | None = None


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
    median_age_days: float | None = None

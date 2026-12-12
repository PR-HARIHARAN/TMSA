"""Structured market brief output models."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ConfidenceLevel = Literal["High", "Medium", "Low"]
HiringOutlook = Literal["Favourable", "Competitive", "Hard to fill"]


class Insight(BaseModel):
    """A single evidence-backed market insight."""

    topic: str
    claim: str
    confidence: ConfidenceLevel
    n_postings: int
    evidence_ids: list[str] = Field(default_factory=list)


class Recommendation(BaseModel):
    """Actionable hiring recommendation."""

    target_title: str
    salary_band: str
    top_skills: list[str] = Field(default_factory=list)


class EvidenceItem(BaseModel):
    """Traceability record linking a posting ID to source metadata."""

    id: str
    title: str
    company: str
    location: str
    url: str


class MarketBrief(BaseModel):
    """Final structured deliverable produced by the agent."""

    summary: str
    insights: list[Insight] = Field(default_factory=list)
    recommendations: list[Recommendation] = Field(default_factory=list)
    outlook: HiringOutlook
    outlook_reason: str
    run_notes: list[str] = Field(default_factory=list)
    evidence_index: dict[str, EvidenceItem] = Field(default_factory=dict)
    attribution: str = (
        "Job postings and salary data powered by The Adzuna API (https://www.adzuna.com)."
    )

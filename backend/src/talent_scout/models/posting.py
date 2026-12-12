"""Normalized job posting and fetch telemetry models."""

from __future__ import annotations

from pydantic import BaseModel


class Posting(BaseModel):
    """Normalized job posting stored in graph state (snippet-bounded)."""

    id: str
    title: str
    company: str = ""
    location: str = ""
    country: str = ""
    currency: str = ""
    salary_min: float | None = None
    salary_max: float | None = None
    salary_is_predicted: bool = False
    description_snippet: str = ""
    created: str = ""
    redirect_url: str = ""
    contract_time: str | None = None
    contract_type: str | None = None
    fingerprint: str = ""


class FetchEvent(BaseModel):
    """Audit record of a single jobs API request or cache hit."""

    query: str
    country: str
    page: int
    status: int | None = None
    returned_count: int = 0
    cache_hit: bool = False
    error: str | None = None

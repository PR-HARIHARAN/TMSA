"""Search planning node."""

from __future__ import annotations

from typing import Any

from talent_scout.models.request import SearchPlan
from talent_scout.state import AgentState

_LOCATION_TO_COUNTRY: dict[str, str] = {
    "london": "gb",
    "manchester": "gb",
    "uk": "gb",
    "united kingdom": "gb",
    "bangalore": "in",
    "bengaluru": "in",
    "mumbai": "in",
    "delhi": "in",
    "hyderabad": "in",
    "india": "in",
    "austin": "us",
    "dallas": "us",
    "houston": "us",
    "texas": "us",
    "new york": "us",
    "san francisco": "us",
    "us": "us",
    "usa": "us",
    "united states": "us",
}


def infer_country(location: str, default: str = "gb") -> str:
    """Infer Adzuna country code from a location string."""
    loc_lower = location.lower()
    for token, country in _LOCATION_TO_COUNTRY.items():
        if token in loc_lower:
            return country
    return default


def plan_search(state: AgentState) -> dict[str, Any]:
    """Create the initial SearchPlan from the clarified HiringRequest."""
    req = state["request"]
    title_variants = [req.role.strip()]
    if req.seniority and req.seniority.lower() not in req.role.lower():
        title_variants.append(f"{req.seniority.strip()} {req.role.strip()}")

    plan = SearchPlan(
        title_variants=title_variants,
        country=infer_country(req.location),
        location=req.location.strip(),
        max_days_old=30,
        target_count=200,
    )
    return {"plan": plan}

"""Search planning node: deterministic defaults with optional fast-LLM variant resolution."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel

from talent_scout.llm.prompts.plan import (
    SUPPORTED_ADZUNA_COUNTRIES,
    SearchPlanDraft,
    build_plan_messages,
)
from talent_scout.models.request import HiringRequest, SearchPlan
from talent_scout.state import AgentState

_LOCATION_TO_COUNTRY: dict[str, str] = {
    "london": "gb",
    "manchester": "gb",
    "birmingham": "gb",
    "edinburgh": "gb",
    "uk": "gb",
    "united kingdom": "gb",
    "bangalore": "in",
    "bengaluru": "in",
    "mumbai": "in",
    "delhi": "in",
    "hyderabad": "in",
    "pune": "in",
    "chennai": "in",
    "india": "in",
    "austin": "us",
    "dallas": "us",
    "houston": "us",
    "texas": "us",
    "new york": "us",
    "san francisco": "us",
    "seattle": "us",
    "chicago": "us",
    "boston": "us",
    "us": "us",
    "usa": "us",
    "united states": "us",
    "toronto": "ca",
    "vancouver": "ca",
    "canada": "ca",
    "berlin": "de",
    "munich": "de",
    "germany": "de",
    "paris": "fr",
    "france": "fr",
    "sydney": "au",
    "melbourne": "au",
    "australia": "au",
    "singapore": "sg",
}

_CURRENCY_TO_COUNTRY: dict[str, str] = {
    "GBP": "gb",
    "INR": "in",
    "USD": "us",
    "CAD": "ca",
    "AUD": "au",
    "SGD": "sg",
}


def infer_country(
    location: str,
    *,
    currency: str | None = None,
    default: str = "gb",
) -> str:
    """Infer Adzuna country code from location tokens, then currency, then default."""
    loc_lower = location.lower()
    for token, country in _LOCATION_TO_COUNTRY.items():
        if token in loc_lower:
            return country
    if currency and currency.upper() in _CURRENCY_TO_COUNTRY:
        return _CURRENCY_TO_COUNTRY[currency.upper()]
    return default


def _build_deterministic_plan(req: HiringRequest) -> SearchPlan:
    title_variants = [req.role.strip()]
    if req.seniority and req.seniority.lower() not in req.role.lower():
        title_variants.append(f"{req.seniority.strip()} {req.role.strip()}")
    loc = (
        ""
        if (req.remote == "remote" and req.location.strip().lower() == "remote")
        else req.location.strip()
    )
    return SearchPlan(
        title_variants=title_variants,
        country=infer_country(req.location, currency=req.currency),
        location=loc,
        max_days_old=30,
        target_count=200,
    )


def make_plan_search_node(
    *,
    plan_model: BaseChatModel | None = None,
    fallback_model: BaseChatModel | None = None,
) -> Callable[[AgentState], dict[str, Any]]:
    """Build plan_search using fast LLM for tiered variants with deterministic defaults."""

    def _run_plan(state: AgentState) -> dict[str, Any]:
        req = state["request"]
        det_plan = _build_deterministic_plan(req)

        if plan_model is None:
            return {"plan": det_plan}

        messages = build_plan_messages(req)
        for model in (plan_model, fallback_model):
            if model is None:
                continue
            try:
                structured = model.with_structured_output(SearchPlanDraft)
                raw = structured.invoke(messages)
                draft = (
                    raw if isinstance(raw, SearchPlanDraft) else SearchPlanDraft.model_validate(raw)
                )
                country = (
                    draft.country.lower()
                    if draft.country.lower() in SUPPORTED_ADZUNA_COUNTRIES
                    else det_plan.country
                )
                variants = [
                    v.strip() for v in draft.title_variants if v.strip()
                ] or det_plan.title_variants
                if req.role.strip() not in variants:
                    variants.insert(0, req.role.strip())
                return {
                    "plan": SearchPlan(
                        title_variants=variants[:4],
                        secondary_variants=[
                            v.strip() for v in draft.secondary_variants if v.strip()
                        ],
                        broad_variants=[v.strip() for v in draft.broad_variants if v.strip()],
                        country=country,
                        location=draft.normalized_location.strip() or det_plan.location,
                        max_days_old=det_plan.max_days_old,
                        target_count=det_plan.target_count,
                    )
                }
            except Exception:
                continue

        return {"plan": det_plan}

    return _run_plan


plan_search = make_plan_search_node()

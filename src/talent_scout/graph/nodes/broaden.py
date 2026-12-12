"""Search broadening node implementing the 2-step broaden ladder."""

from __future__ import annotations

from typing import Any

from talent_scout.state import AgentState


def _broaden_titles(variants: list[str], role: str) -> list[str]:
    """Add broader title variants when initial search yields too few postings."""
    expanded = list(variants)
    words = role.strip().split()
    # Drop leading seniority words if present
    if len(words) >= 2 and words[0].lower() in {
        "senior",
        "sr",
        "junior",
        "jr",
        "lead",
        "principal",
        "staff",
    }:
        base = " ".join(words[1:])
        if base not in expanded:
            expanded.append(base)
    # Add generic role root if multi-word
    if len(words) >= 2:
        tail_two = " ".join(words[-2:])
        if tail_two not in expanded:
            expanded.append(tail_two)
    return expanded


def broaden_search(state: AgentState) -> dict[str, Any]:
    """Widen search parameters according to the 2-step broaden ladder."""
    retries_used = state.get("retries_used", 0)
    plan = state.get("plan")
    req = state["request"]

    if plan is None:
        return {"retries_used": retries_used + 1}

    next_retry = retries_used + 1
    if retries_used == 0:
        new_variants = _broaden_titles(plan.title_variants, req.role)
        for tiered in (*plan.secondary_variants, *plan.broad_variants):
            if tiered and tiered not in new_variants:
                new_variants.append(tiered)
        new_days = max(plan.max_days_old, 60)
        new_plan = plan.model_copy(
            update={"title_variants": new_variants, "max_days_old": new_days}
        )
        note = (
            f"Broaden step 1: expanded title_variants={new_variants} and "
            f"widened max_days_old={new_days}."
        )
    else:
        # Step 2: widen geography (city -> region or countrywide) and max_days_old
        loc_parts = [part.strip() for part in plan.location.split(",") if part.strip()]
        wider_location = loc_parts[-1] if len(loc_parts) > 1 else ""
        new_days = max(plan.max_days_old, 90)
        new_plan = plan.model_copy(update={"location": wider_location, "max_days_old": new_days})
        note = (
            f"Broaden step 2: widened location={wider_location or '<countrywide>'!r} "
            f"and max_days_old={new_days}."
        )

    return {
        "plan": new_plan,
        "retries_used": next_retry,
        "assumptions": [note],
    }

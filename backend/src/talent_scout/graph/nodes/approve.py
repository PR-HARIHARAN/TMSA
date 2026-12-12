"""Optional second human-in-the-loop pause for approving or editing SearchPlan."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from langgraph.types import interrupt
from pydantic import BaseModel

from talent_scout.state import AgentState


class PlanApprovalResponse(BaseModel):
    """Typed resume payload for the optional search plan approval pause."""

    approved: bool = True
    title_variants: list[str] | None = None
    location: str | None = None
    max_days_old: int | None = None


def make_approve_plan_node(
    enabled: bool = False,
) -> Callable[[AgentState], dict[str, Any]]:
    """Build the approve_plan node (pass-through when disabled)."""

    def approve_plan(state: AgentState) -> dict[str, Any]:
        if not enabled:
            return {}

        plan = state.get("plan")
        if plan is None:
            return {}

        payload = {
            "plan": plan.model_dump(),
            "message": "Review, edit, or approve the search plan before fetching postings.",
        }
        raw = interrupt(payload, response_schema=PlanApprovalResponse)

        if isinstance(raw, PlanApprovalResponse):
            parsed = raw
        elif isinstance(raw, dict):
            parsed = PlanApprovalResponse.model_validate(raw)
        else:
            parsed = PlanApprovalResponse(approved=bool(raw))

        updated_plan = plan.model_copy(
            update={
                "approved": parsed.approved,
                **(
                    {"title_variants": parsed.title_variants}
                    if parsed.title_variants is not None
                    else {}
                ),
                **({"location": parsed.location} if parsed.location is not None else {}),
                **(
                    {"max_days_old": parsed.max_days_old} if parsed.max_days_old is not None else {}
                ),
            }
        )
        return {"plan": updated_plan}

    return approve_plan

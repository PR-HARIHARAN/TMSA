"""Optional second human-in-the-loop pause for approving or editing SearchPlan."""

from __future__ import annotations

import contextlib
import re
from collections.abc import Callable
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.types import interrupt
from pydantic import BaseModel

from talent_scout.graph.nodes.plan import infer_country
from talent_scout.llm.factory import invoke_structured_with_fallback
from talent_scout.models.request import SearchPlan
from talent_scout.state import AgentState


class PlanApprovalResponse(BaseModel):
    """Typed resume payload for the optional search plan approval pause."""

    approved: bool = True
    role: str | None = None
    seniority: str | None = None
    remote: Literal["remote", "hybrid", "onsite", "any"] | None = None
    title_variants: list[str] | None = None
    location: str | None = None
    country: str | None = None
    max_days_old: int | None = None
    instructions: str | None = None


class _PlanEditDraft(BaseModel):
    role: str | None = None
    seniority: str | None = None
    remote: Literal["remote", "hybrid", "onsite", "any"] | None = None
    title_variants: list[str] | None = None
    location: str | None = None
    max_days_old: int | None = None


def _parse_deterministic_instructions(text: str) -> _PlanEditDraft:
    raw = text.strip()
    if not raw:
        return _PlanEditDraft()

    role: str | None = None
    location: str | None = None
    seniority: str | None = None
    remote: Literal["remote", "hybrid", "onsite", "any"] | None = None
    max_days_old: int | None = None

    role_match = re.search(
        r"(?:role|title|position)\s*(?:to|=|:)\s*"
        r"([A-Za-z0-9 /+.#-]+?)(?:,|;|$|\s+(?:in|with|for|and)\s)",
        raw,
        re.IGNORECASE,
    )
    if role_match:
        role = role_match.group(1).strip()

    loc_match = re.search(
        r"(?:city|location|where)\s*(?:to|=|:)\s*"
        r"([A-Za-z0-9 .,-]+?)(?:,|;|$|\s+(?:for|with|and)\s)",
        raw,
        re.IGNORECASE,
    )
    if loc_match:
        location = loc_match.group(1).strip()

    exp_match = re.search(
        r"(\d+(?:\s*[-\u2013to]+\s*\d+)?\+?\s*(?:years?|yrs?)(?:\s+of\s+experience)?)",
        raw,
        re.IGNORECASE,
    )
    if exp_match:
        seniority = exp_match.group(1).strip()

    days_match = re.search(r"(\d+)\s*days?", raw, re.IGNORECASE)
    if days_match:
        val = int(days_match.group(1))
        if 1 <= val <= 180:
            max_days_old = val

    low = raw.lower()
    if "remote" in low and "hybrid" not in low:
        remote = "remote"
    elif "hybrid" in low:
        remote = "hybrid"
    elif "on-site" in low or "onsite" in low:
        remote = "onsite"

    return _PlanEditDraft(
        role=role,
        seniority=seniority,
        remote=remote,
        location=location,
        max_days_old=max_days_old,
    )


def _apply_instruction_edits(
    instructions: str,
    plan: SearchPlan,
    edit_model: BaseChatModel | None,
    fallback_model: BaseChatModel | None,
) -> _PlanEditDraft:
    if edit_model is not None:
        msgs = [
            SystemMessage(
                content=(
                    "Extract only the fields the user wants to change in the current SearchPlan. "
                    "Leave unchanged fields as null."
                )
            ),
            HumanMessage(
                content=(
                    f"Current plan: {plan.model_dump_json()}\n"
                    f"User edit instructions: {instructions}"
                )
            ),
        ]
        with contextlib.suppress(Exception):
            return invoke_structured_with_fallback(
                (edit_model, fallback_model),
                _PlanEditDraft,
                msgs,
                max_wait_cycles=1,
                max_sleep_seconds=5.0,
            )
    return _parse_deterministic_instructions(instructions)


def make_approve_plan_node(
    enabled: bool = False,
    *,
    edit_model: BaseChatModel | None = None,
    fallback_model: BaseChatModel | None = None,
) -> Callable[[AgentState], dict[str, Any]]:
    """Build the approve_plan node (pass-through when disabled)."""

    def approve_plan(state: AgentState) -> dict[str, Any]:
        if not enabled:
            return {}

        plan = state.get("plan")
        if plan is None:
            return {}

        request = state["request"]
        enriched_plan = plan.model_copy(
            update={
                "role": plan.role or request.role,
                "seniority": plan.seniority if plan.seniority is not None else request.seniority,
                "remote": plan.remote if plan.remote != "any" else request.remote,
            }
        )

        payload = {
            "plan": enriched_plan.model_dump(),
            "message": (
                "Review or edit the target role, years of experience, city, and search variants "
                "before fetching postings."
            ),
        }
        raw = interrupt(payload, response_schema=PlanApprovalResponse)

        if isinstance(raw, PlanApprovalResponse):
            parsed = raw
        elif isinstance(raw, dict):
            parsed = PlanApprovalResponse.model_validate(raw)
        else:
            parsed = PlanApprovalResponse(approved=bool(raw))

        instr = (
            _apply_instruction_edits(parsed.instructions, enriched_plan, edit_model, fallback_model)
            if parsed.instructions and parsed.instructions.strip()
            else _PlanEditDraft()
        )

        raw_role = parsed.role.strip() if parsed.role and parsed.role.strip() else None
        new_role = (
            instr.role.strip()
            if instr.role
            and instr.role.strip()
            and (raw_role is None or raw_role == enriched_plan.role)
            else raw_role
        )
        raw_seniority = (
            parsed.seniority.strip()
            if parsed.seniority is not None and parsed.seniority.strip()
            else None
        )
        new_seniority = (
            instr.seniority.strip()
            if instr.seniority
            and instr.seniority.strip()
            and (raw_seniority is None or raw_seniority == (enriched_plan.seniority or ""))
            else raw_seniority
        )
        new_remote = (
            instr.remote
            if instr.remote is not None
            and (parsed.remote is None or parsed.remote == enriched_plan.remote)
            else parsed.remote
        )
        raw_location = (
            parsed.location.strip()
            if parsed.location is not None and parsed.location.strip()
            else None
        )
        new_location = (
            instr.location.strip()
            if instr.location
            and instr.location.strip()
            and (raw_location is None or raw_location == enriched_plan.location)
            else raw_location
        )
        new_days = (
            instr.max_days_old
            if instr.max_days_old is not None
            and (parsed.max_days_old is None or parsed.max_days_old == enriched_plan.max_days_old)
            else parsed.max_days_old
        )

        new_variants = parsed.title_variants or instr.title_variants
        if new_variants is not None:
            cleaned_variants = [v.strip() for v in new_variants if v.strip()]
        elif new_role and new_role.lower() != enriched_plan.role.lower():
            cleaned_variants = [new_role]
        else:
            cleaned_variants = list(enriched_plan.title_variants)

        if new_role and new_role not in cleaned_variants:
            cleaned_variants.insert(0, new_role)

        new_country = (
            parsed.country.strip().lower()
            if parsed.country and parsed.country.strip()
            else (
                infer_country(new_location, default=enriched_plan.country)
                if new_location
                else enriched_plan.country
            )
        )

        updated_plan = enriched_plan.model_copy(
            update={
                "approved": parsed.approved,
                **({"role": new_role} if new_role is not None else {}),
                **({"seniority": new_seniority} if new_seniority is not None else {}),
                **({"remote": new_remote} if new_remote is not None else {}),
                "title_variants": cleaned_variants,
                **({"location": new_location} if new_location is not None else {}),
                "country": new_country,
                **({"max_days_old": new_days} if new_days is not None else {}),
            }
        )

        req_updates: dict[str, Any] = {}
        if new_role:
            req_updates["role"] = new_role
        if new_location:
            req_updates["location"] = new_location
        if new_seniority is not None:
            req_updates["seniority"] = new_seniority
        if new_remote is not None:
            req_updates["remote"] = new_remote
        updated_request = request.model_copy(update=req_updates) if req_updates else request

        return {"plan": updated_plan, "request": updated_request}

    return approve_plan

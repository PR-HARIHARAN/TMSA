"""Interactive CLI runner supporting human-in-the-loop pause and resume."""

from __future__ import annotations

import argparse
import time
import uuid
from collections.abc import Callable
from typing import Any

import structlog
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command

from talent_scout.config import load_settings
from talent_scout.graph import build_graph
from talent_scout.graph.nodes.approve import PlanApprovalResponse
from talent_scout.llm.factory import build_chat_model
from talent_scout.logging import configure_logging, get_logger
from talent_scout.models.request import ClarificationResponse, HiringRequest
from talent_scout.persistence import build_checkpointer
from talent_scout.state import AgentInput
from talent_scout.tools.adzuna import AdzunaClient
from talent_scout.tools.limiter import CallBudget


def run_interactive(
    request: HiringRequest,
    *,
    thread_id: str | None = None,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
    checkpointer_backend: str = "memory",
    sqlite_path: str = "talent_scout.sqlite",
    supabase_url: str = "",
    supabase_key: str = "",
    adzuna_client: AdzunaClient | None = None,
    assess_model: BaseChatModel | None = None,
    plan_model: BaseChatModel | None = None,
    fetch_model: BaseChatModel | None = None,
    extraction_model: BaseChatModel | None = None,
    brief_model: BaseChatModel | None = None,
    fallback_model: BaseChatModel | None = None,
    approve_plan_enabled: bool = False,
    run_timeout_seconds: float = 120.0,
) -> dict[str, Any]:
    """Run the graph on a single thread_id, streaming node progress and prompting on interrupts."""
    active_thread = thread_id or str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(run_id=run_id, thread_id=active_thread)
    logger = get_logger("talent_scout.cli")

    checkpointer = build_checkpointer(
        checkpointer_backend,
        sqlite_path=sqlite_path,
        supabase_url=supabase_url,
        supabase_key=supabase_key,
    )
    graph = build_graph(
        checkpointer=checkpointer,
        adzuna_client=adzuna_client,
        assess_model=assess_model,
        plan_model=plan_model,
        fetch_model=fetch_model,
        extraction_model=extraction_model,
        brief_model=brief_model,
        fallback_model=fallback_model,
        approve_plan_enabled=approve_plan_enabled,
    )
    config: RunnableConfig = {"configurable": {"thread_id": active_thread}}

    output_fn(
        f"[thread_id={active_thread}] Starting scout for {request.role!r} in {request.location!r}"
    )
    initial_input: AgentInput = {"request": request}
    pending_input: AgentInput | Command[Any] = initial_input
    started = time.monotonic()

    while True:
        interrupted_payload: dict[str, Any] | None = None
        step_start = time.monotonic()
        for update in graph.stream(pending_input, config=config, stream_mode="updates"):
            node_ms = round((time.monotonic() - step_start) * 1000, 1)
            step_start = time.monotonic()

            if time.monotonic() - started > run_timeout_seconds:
                logger.warning("run_timeout_exceeded", elapsed_s=time.monotonic() - started)
                output_fn(f"\n[Warning] Run wall-clock budget ({run_timeout_seconds}s) exceeded.")
                break

            if "__interrupt__" in update:
                interrupts = update["__interrupt__"]
                interrupted_payload = interrupts[0].value if interrupts else {}
                continue
            for node_name, node_data in update.items():
                logger.info("node_completed", node=node_name, duration_ms=node_ms)
                if not isinstance(node_data, dict):
                    output_fn(f"  -> [{node_name}]")
                    continue
                if node_name == "assess_request" and node_data.get("assessment"):
                    assess = node_data["assessment"]
                    output_fn(f"  -> [assess_request] is_clear={assess.is_clear}")
                elif node_name == "plan_search" and node_data.get("plan"):
                    plan = node_data["plan"]
                    output_fn(
                        f"  -> [plan_search] country={plan.country}, "
                        f"location={plan.location!r}, variants={plan.title_variants}"
                    )
                elif node_name == "fetch_postings":
                    events = node_data.get("fetch_log", [])
                    postings = node_data.get("postings", [])
                    output_fn(
                        f"  -> [fetch_postings] calls={len(events)}, "
                        f"fetched={len(postings)}, insufficient={node_data.get('insufficient')}"
                    )
                    for ev in events:
                        output_fn(
                            f"     * search_jobs(what={ev.query!r}, country={ev.country}, "
                            f"page={ev.page}) -> returned={ev.returned_count}, "
                            f"cache_hit={ev.cache_hit}, error={ev.error}"
                        )
                elif node_name == "broaden_search":
                    output_fn(
                        f"  -> [broaden_search] retry={node_data.get('retries_used')} "
                        f"assumptions={node_data.get('assumptions')}"
                    )
                else:
                    output_fn(f"  -> [{node_name}]")

        if interrupted_payload is None:
            break

        if "plan" in interrupted_payload and "questions" not in interrupted_payload:
            output_fn(f"\n[Plan Approval] {interrupted_payload.get('message', '')}")
            output_fn(f"  Plan: {interrupted_payload['plan']}")
            choice = input_fn("  Approve plan? [Y/n]: ").strip().lower()
            approval = PlanApprovalResponse(approved=choice not in {"n", "no"})
            pending_input = Command(resume=approval.model_dump())
            continue

        questions: list[str] = interrupted_payload.get("questions", [])
        reason: str = interrupted_payload.get("reason", "")
        round_num: int = interrupted_payload.get("round", 1)

        output_fn(f"\n[Pause round {round_num}] {reason}")
        answers: list[str] = []
        updated_role: str | None = None
        updated_location: str | None = None

        for idx, question in enumerate(questions, start=1):
            output_fn(f"  Q{idx}: {question}")
            ans = input_fn("  Your answer: ").strip()
            answers.append(ans)
            q_lower = question.lower()
            if ("specialization" in q_lower or "role" in q_lower) and ans:
                updated_role = ans
            elif ("city" in q_lower or "region" in q_lower or "location" in q_lower) and ans:
                updated_location = ans

        resume_payload = ClarificationResponse(
            answers=answers or ["Proceed with defaults"],
            role=updated_role,
            location=updated_location,
        )
        pending_input = Command(resume=resume_payload.model_dump())

    final_state = dict(graph.get_state(config).values)
    brief = final_state.get("brief")
    if brief is not None:
        output_fn(f"\n[Done] Outlook: {brief.outlook}")
        output_fn(f"Summary: {brief.summary}")
        if brief.run_notes:
            output_fn("Run notes:")
            for note in brief.run_notes:
                output_fn(f"  - {note}")

    return final_state


def main(argv: list[str] | None = None) -> None:
    """CLI entrypoint for running the Talent Market Scout Agent."""
    parser = argparse.ArgumentParser(description="Talent Market Scout Agent CLI")
    parser.add_argument("--role", default="Data Analyst", help="Target role title")
    parser.add_argument("--location", default="Bangalore", help="Target city/location")
    parser.add_argument("--seniority", default=None, help="Optional seniority level")
    args = parser.parse_args(argv)

    settings = load_settings()
    configure_logging(settings.log_level)

    client = AdzunaClient(
        app_id=settings.adzuna_app_id.get_secret_value(),
        app_key=settings.adzuna_app_key.get_secret_value(),
        mode=settings.jobs_api_mode,
        budget=CallBudget(max_calls=settings.max_api_calls_per_run),
    )
    strong_model = build_chat_model("primary", settings=settings)
    fast_model = build_chat_model("fast", settings=settings)
    fallback_model = build_chat_model("fallback", settings=settings)
    try:
        req = HiringRequest(role=args.role, location=args.location, seniority=args.seniority)
        run_interactive(
            req,
            checkpointer_backend=settings.checkpointer_backend,
            sqlite_path=settings.sqlite_path,
            supabase_url=settings.supabase_url,
            supabase_key=settings.supabase_key.get_secret_value(),
            adzuna_client=client,
            assess_model=fast_model,
            plan_model=fast_model,
            fetch_model=fast_model,
            extraction_model=fast_model,
            brief_model=strong_model,
            fallback_model=fallback_model,
            approve_plan_enabled=settings.approve_plan,
            run_timeout_seconds=float(settings.run_timeout_seconds),
        )
    finally:
        client.close()

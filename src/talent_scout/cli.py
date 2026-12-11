"""Interactive CLI runner supporting human-in-the-loop pause and resume."""

from __future__ import annotations

import argparse
import uuid
from collections.abc import Callable
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.types import Command

from talent_scout.config import load_settings
from talent_scout.graph import build_graph
from talent_scout.logging import configure_logging
from talent_scout.models.request import ClarificationResponse, HiringRequest
from talent_scout.persistence import build_checkpointer
from talent_scout.state import AgentInput


def run_interactive(
    request: HiringRequest,
    *,
    thread_id: str | None = None,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
    checkpointer_backend: str = "memory",
) -> dict[str, Any]:
    """Run the graph on a single thread_id, prompting on interrupts."""
    active_thread = thread_id or str(uuid.uuid4())
    checkpointer = build_checkpointer(checkpointer_backend)
    graph = build_graph(checkpointer=checkpointer)
    config: RunnableConfig = {"configurable": {"thread_id": active_thread}}

    output_fn(
        f"[thread_id={active_thread}] Starting scout for {request.role!r} in {request.location!r}"
    )
    initial_input: AgentInput = {"request": request}
    result: dict[str, Any] = graph.invoke(initial_input, config=config)

    while "__interrupt__" in result:
        interrupts = result["__interrupt__"]
        payload = interrupts[0].value if interrupts else {}
        questions: list[str] = payload.get("questions", [])
        reason: str = payload.get("reason", "")
        round_num: int = payload.get("round", 1)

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
        result = graph.invoke(Command(resume=resume_payload.model_dump()), config=config)

    brief = result.get("brief")
    if brief is not None:
        output_fn(f"\n[Done] Outlook: {brief.outlook}")
        output_fn(f"Summary: {brief.summary}")
        if brief.run_notes:
            output_fn("Run notes:")
            for note in brief.run_notes:
                output_fn(f"  - {note}")

    return result


def main(argv: list[str] | None = None) -> None:
    """CLI entrypoint for running the Talent Market Scout Agent."""
    parser = argparse.ArgumentParser(description="Talent Market Scout Agent CLI")
    parser.add_argument("--role", default="Data Analyst", help="Target role title")
    parser.add_argument("--location", default="Bangalore", help="Target city/location")
    parser.add_argument("--seniority", default=None, help="Optional seniority level")
    args = parser.parse_args(argv)

    settings = load_settings()
    configure_logging(settings.log_level)

    req = HiringRequest(role=args.role, location=args.location, seniority=args.seniority)
    run_interactive(req, checkpointer_backend=settings.checkpointer_backend)

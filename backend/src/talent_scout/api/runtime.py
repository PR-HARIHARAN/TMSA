"""AgentRuntime protocol and SimulatedRuntime for offline/UI development and testing."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from talent_scout.api.event_bus import EventEmitter
from talent_scout.graph.nodes.assess import evaluate_request_clarity
from talent_scout.models.request import ClarificationResponse, HiringRequest


@dataclass(frozen=True)
class RuntimeSignal:
    """Lifecycle signal yielded by an AgentRuntime execution."""

    kind: Literal["interrupt", "completed", "failed", "cancelled"]
    interrupt_id: str | None = None
    interrupt_kind: Literal["clarify", "approve_plan"] | None = None
    interrupt_payload: dict[str, Any] = field(default_factory=dict)
    response_schema: dict[str, Any] = field(default_factory=dict)
    brief: dict[str, Any] | None = None
    chat_reply: str | None = None
    stats: dict[str, Any] | None = None
    markdown: str | None = None
    postings: list[dict[str, Any]] = field(default_factory=list)
    error: dict[str, Any] | None = None
    usage: dict[str, Any] = field(default_factory=dict)


class AgentRuntime(Protocol):
    """Thin contract decoupling FastAPI RunManager from LangGraph internals."""

    def stream(
        self,
        *,
        run_id: str,
        user_input: HiringRequest | None,
        resume: Any | None,
        emitter: EventEmitter,
        user_message: str | None = None,
        chat_options: dict[str, Any] | None = None,
        user_credentials: dict[str, str] | None = None,
    ) -> AsyncIterator[RuntimeSignal]: ...


class SimulatedRuntime:
    """Deterministic scripted runtime emitting realistic tool retries, batches, and interrupts."""

    def __init__(
        self,
        *,
        step_delay_s: float = 0.02,
        simulate_batch_failure: bool = False,
    ) -> None:
        self.step_delay_s = step_delay_s
        self.simulate_batch_failure = simulate_batch_failure

    @staticmethod
    def _coerce_simulated_request(
        user_message: str, chat_options: dict[str, Any] | None
    ) -> tuple[bool, HiringRequest | None]:
        text = user_message.strip()
        lower = text.lower()
        casual_prefixes = ("hi", "hello", "hey", "help", "what can", "how do", "who are", "thanks")
        if any(lower.startswith(p) for p in casual_prefixes) and " in " not in lower:
            return False, None

        opts = chat_options or {}
        role = text
        location = "London"
        if " in " in lower:
            idx = lower.rfind(" in ")
            role = text[:idx].strip() or "Data Analyst"
            location = text[idx + 4 :].strip() or "London"
        elif "engineer" in lower and "texas" in lower:
            role = "Engineer"
            location = "Texas"
        for prefix in ("scout ", "find ", "search ", "hire ", "hiring ", "check "):
            if role.lower().startswith(prefix):
                role = role[len(prefix) :].strip()
        return True, HiringRequest(
            role=(role or "Data Analyst")[:200],
            location=location[:200],
            seniority=opts.get("seniority"),
            remote=opts.get("remote") or "any",
            currency=opts.get("currency"),
            notes=opts.get("notes"),
        )

    async def stream(
        self,
        *,
        run_id: str,
        user_input: HiringRequest | None,
        resume: Any | None,
        emitter: EventEmitter,
        user_message: str | None = None,
        chat_options: dict[str, Any] | None = None,
        user_credentials: dict[str, str] | None = None,
    ) -> AsyncIterator[RuntimeSignal]:
        _ = user_credentials
        started = time.monotonic()
        req = user_input

        if resume is None and user_message is not None and req is None:
            await emitter.emit("run.status", {"status": "running"})
            await emitter.emit(
                "step.started",
                {"node": "general_chat", "label": "General assistant", "index": 0},
            )
            should_run, coerced = self._coerce_simulated_request(user_message, chat_options)
            if not should_run or coerced is None:
                reply = (
                    "I am Talent Market Scout. Ask me general hiring questions, or name a role "
                    "and market (for example, 'Data Analyst in Bangalore' or 'Engineer in Texas') "
                    "to launch the market research pipeline."
                )
                msg_id = f"msg-{uuid.uuid4().hex[:8]}"
                await emitter.emit(
                    "message.started",
                    {"message_id": msg_id, "channel": "assistant"},
                )
                await emitter.emit(
                    "message.delta",
                    {"message_id": msg_id, "channel": "assistant", "delta": reply},
                )
                await emitter.emit(
                    "message.completed",
                    {"message_id": msg_id, "channel": "assistant", "text": reply},
                )
                await emitter.emit(
                    "step.completed",
                    {
                        "node": "general_chat",
                        "label": "General assistant",
                        "index": 0,
                        "summary": "Replied in general chat",
                        "duration_ms": 10.0,
                    },
                )
                usage = {"tokens_in": 40, "tokens_out": 36, "api_calls": 0}
                await emitter.emit("usage", usage)
                await emitter.emit(
                    "run.completed",
                    {
                        "status": "completed",
                        "duration_ms": round((time.monotonic() - started) * 1000, 1),
                    },
                )
                yield RuntimeSignal(kind="completed", chat_reply=reply, usage=usage)
                return

            req = coerced
            tc_id = f"tc-chat-{uuid.uuid4().hex[:6]}"
            await emitter.emit(
                "tool.call.started",
                {
                    "tool_call_id": tc_id,
                    "name": "start_market_scout",
                    "label": "Start Market Scout Pipeline",
                    "args": req.model_dump(exclude_none=True),
                    "node": "general_chat",
                },
            )
            await emitter.emit(
                "tool.call.completed",
                {
                    "tool_call_id": tc_id,
                    "duration_ms": 14.0,
                    "attempts": 1,
                    "result_summary": {"role": req.role, "location": req.location},
                },
            )
            await emitter.emit(
                "step.completed",
                {
                    "node": "general_chat",
                    "label": "General assistant",
                    "index": 0,
                    "summary": "Launched start_market_scout",
                    "duration_ms": 16.0,
                },
            )

        if req is None:
            req = HiringRequest(role="Data Analyst", location="Bangalore")

        if resume is None:
            if user_message is None:
                await emitter.emit("run.status", {"status": "running"})

            # 1. intake_request
            await emitter.emit(
                "step.started",
                {"node": "intake_request", "label": "Validating request", "index": 1},
            )
            await asyncio.sleep(self.step_delay_s)
            await emitter.emit(
                "step.completed",
                {
                    "node": "intake_request",
                    "label": "Validating request",
                    "index": 1,
                    "summary": f"{req.role} in {req.location}",
                    "duration_ms": 12.0,
                },
            )

            # 2. assess_request
            await emitter.emit(
                "step.started",
                {"node": "assess_request", "label": "Checking request clarity", "index": 2},
            )
            assessment = evaluate_request_clarity(req)
            await asyncio.sleep(self.step_delay_s)
            if not assessment.is_clear:
                await emitter.emit(
                    "step.completed",
                    {
                        "node": "assess_request",
                        "label": "Checking request clarity",
                        "index": 2,
                        "summary": "Clarification needed",
                        "duration_ms": 18.0,
                    },
                )
                interrupt_id = str(uuid.uuid4())
                schema = ClarificationResponse.model_json_schema()
                await emitter.emit(
                    "interrupt.requested",
                    {
                        "interrupt_id": interrupt_id,
                        "kind": "clarify",
                        "questions": assessment.questions,
                        "response_schema": schema,
                    },
                )
                await emitter.emit(
                    "run.status",
                    {"status": "awaiting_input", "reason": assessment.reason},
                )
                yield RuntimeSignal(
                    kind="interrupt",
                    interrupt_id=interrupt_id,
                    interrupt_kind="clarify",
                    interrupt_payload={
                        "questions": assessment.questions,
                        "reason": assessment.reason,
                    },
                    response_schema=schema,
                )
                return

            await emitter.emit(
                "step.completed",
                {
                    "node": "assess_request",
                    "label": "Checking request clarity",
                    "index": 2,
                    "summary": "Request is clear",
                    "duration_ms": 15.0,
                },
            )
        else:
            # Resumed after interrupt
            interrupt_id = str(
                resume.get("interrupt_id", uuid.uuid4())
                if isinstance(resume, dict)
                else uuid.uuid4()
            )
            await emitter.emit("interrupt.resolved", {"interrupt_id": interrupt_id})
            await emitter.emit("run.status", {"status": "running"})
            if isinstance(resume, dict):
                role_upd = resume.get("role") or (
                    resume.get("answers", [None])[0] if resume.get("answers") else None
                )
                loc_upd = resume.get("location") or (
                    resume.get("answers", [None, None])[1]
                    if len(resume.get("answers", [])) > 1
                    else None
                )
                req = req.model_copy(
                    update={
                        **({"role": str(role_upd)} if role_upd else {}),
                        **({"location": str(loc_upd)} if loc_upd else {}),
                    }
                )

        # 3. plan_search
        await emitter.emit(
            "step.started",
            {"node": "plan_search", "label": "Planning search", "index": 3},
        )
        await asyncio.sleep(self.step_delay_s)
        plan_data = {
            "title_variants": [req.role, f"Senior {req.role}"],
            "country": "in" if "bangalore" in req.location.lower() else "us",
            "location": req.location,
            "max_days_old": 30,
            "target_count": 200,
        }
        await emitter.emit(
            "artifact.updated",
            {"artifact": "plan", "version": 1, "data": plan_data},
        )
        await emitter.emit(
            "step.completed",
            {
                "node": "plan_search",
                "label": "Planning search",
                "index": 3,
                "summary": f"Country={plan_data['country']}, 2 variants",
                "duration_ms": 24.0,
            },
        )

        # 4. fetch_postings with simulated tool retries & rate-limit wait
        await emitter.emit(
            "step.started",
            {"node": "fetch_postings", "label": "Fetching job postings", "index": 4},
        )
        tc_id = f"tc-{uuid.uuid4().hex[:8]}"
        await emitter.emit(
            "tool.call.started",
            {
                "tool_call_id": tc_id,
                "name": "search_jobs",
                "label": "Adzuna Job Search",
                "args": {
                    "what": req.role,
                    "where": req.location,
                    "country": plan_data["country"],
                    "page": 1,
                },
                "node": "fetch_postings",
            },
        )
        await emitter.emit(
            "status.text",
            {
                "text": f"Searching '{req.role}' in {req.location}, page 1 of 3",
                "node": "fetch_postings",
            },
        )
        await asyncio.sleep(self.step_delay_s)
        await emitter.emit(
            "tool.call.progress",
            {
                "tool_call_id": tc_id,
                "kind": "page_fetched",
                "detail": {"page": 1, "returned": 50},
            },
        )
        await emitter.emit(
            "tool.call.progress",
            {
                "tool_call_id": tc_id,
                "kind": "rate_limit_wait",
                "detail": {"wait_seconds": 0.4, "reason": "token_bucket"},
            },
        )
        await asyncio.sleep(self.step_delay_s)
        await emitter.emit(
            "tool.call.progress",
            {
                "tool_call_id": tc_id,
                "kind": "retry",
                "detail": {"page": 2, "attempt": 2, "status": 429},
            },
        )
        await emitter.emit(
            "tool.call.progress",
            {
                "tool_call_id": tc_id,
                "kind": "page_fetched",
                "detail": {"page": 2, "returned": 50},
            },
        )
        await emitter.emit(
            "tool.call.completed",
            {
                "tool_call_id": tc_id,
                "duration_ms": 480.0,
                "attempts": 2,
                "result_summary": {
                    "returned": 100,
                    "total_count": 215,
                    "samples": [req.role, f"Senior {req.role}", f"Lead {req.role}"],
                },
                "artifact_ref": f"/api/runs/{run_id}/postings",
            },
        )
        await emitter.emit(
            "step.completed",
            {
                "node": "fetch_postings",
                "label": "Fetching job postings",
                "index": 4,
                "summary": "Fetched 100 unique postings",
                "duration_ms": 510.0,
            },
        )

        # 5. Parallel batch analysis (3 batches, optional 1 simulated batch failure)
        await emitter.emit(
            "step.started",
            {"node": "analyse_batch", "label": "Analysing batches", "index": 5},
        )
        fail_flag = self.simulate_batch_failure or bool(
            req.notes and "fail_batch" in req.notes.lower()
        )
        failed_count = 0
        for b_idx in range(1, 4):
            await asyncio.sleep(self.step_delay_s)
            if fail_flag and b_idx == 2:
                failed_count += 1
                await emitter.emit(
                    "warning",
                    {
                        "code": "batch_partial_failure",
                        "message": "Batch 2 of 3 failed; fell back to deterministic extraction.",
                        "node": "analyse_batch",
                    },
                )
            await emitter.emit(
                "batch.progress",
                {
                    "stage": "analyse_batch",
                    "done": b_idx,
                    "total": 3,
                    "failed": failed_count,
                    "item_label": f"Batch {b_idx} of 3",
                },
            )
        await emitter.emit(
            "step.completed",
            {
                "node": "analyse_batch",
                "label": "Analysing batches",
                "index": 5,
                "summary": f"{3 - failed_count} of 3 batches analysed",
                "duration_ms": 140.0,
            },
        )

        # 6. compute_stats
        await emitter.emit(
            "step.started",
            {"node": "compute_stats", "label": "Computing deterministic stats", "index": 6},
        )
        stats_data = {
            "total_fetched": 100,
            "total_relevant": 82,
            "disclosed_salary_count": 34,
            "disclosure_share": 0.4146,
            "salary_median": 125000.0,
            "salary_q1": 95000.0,
            "salary_q3": 155000.0,
            "currency": "INR" if plan_data["country"] == "in" else "USD",
            "top_skills": [["SQL", 64], ["Python", 52], ["Power BI", 31]],
            "top_employers": [["Acme Analytics", 9], ["Beta Tech", 6]],
        }
        await emitter.emit(
            "artifact.updated",
            {"artifact": "stats", "version": 1, "data": stats_data},
        )
        await emitter.emit(
            "step.completed",
            {
                "node": "compute_stats",
                "label": "Computing deterministic stats",
                "index": 6,
                "summary": "82 relevant, 34 disclosed salaries",
                "duration_ms": 15.0,
            },
        )

        # 7. write_brief (streamed user-visible summary prose)
        await emitter.emit(
            "step.started",
            {"node": "write_brief", "label": "Synthesizing market brief", "index": 7},
        )
        msg_id = f"msg-{uuid.uuid4().hex[:8]}"
        await emitter.emit("message.started", {"message_id": msg_id, "channel": "assistant"})
        summary_text = (
            f"Analysed 100 postings for {req.role} in {req.location}, identifying 82 relevant "
            f"openings across active employers. Advertised compensation shows a 41% disclosure "
            f"rate with a median of {stats_data['currency']} 125,000."
        )
        for idx in range(0, len(summary_text), 36):
            chunk = summary_text[idx : idx + 36]
            await emitter.emit(
                "message.delta",
                {"message_id": msg_id, "channel": "assistant", "delta": chunk},
            )
            await asyncio.sleep(self.step_delay_s / 2)
        await emitter.emit(
            "message.completed",
            {"message_id": msg_id, "channel": "assistant", "text": summary_text},
        )

        sim_postings: list[dict[str, Any]] = [
            {
                "posting_id": "sim-1",
                "title": req.role,
                "company": "Acme Analytics",
                "location": req.location,
                "salary_min": 95000.0,
                "salary_max": 155000.0,
                "currency": stats_data["currency"],
                "salary_is_predicted": False,
                "posted_at": "2026-12-10T10:00:00Z",
                "url": "https://www.adzuna.com",
                "snippet": f"Seeking {req.role} experienced with SQL, Python, and Power BI.",
                "fingerprint": "sim-fp-1",
                "relevant": True,
                "relevance_score": 1.0,
                "extraction": {"skills": ["SQL", "Python", "Power BI"]},
            },
            {
                "posting_id": "sim-2",
                "title": f"Senior {req.role}",
                "company": "Beta Tech",
                "location": req.location,
                "salary_min": None,
                "salary_max": None,
                "currency": stats_data["currency"],
                "salary_is_predicted": False,
                "posted_at": "2026-12-09T12:00:00Z",
                "url": "https://www.adzuna.com",
                "snippet": f"{req.role} role building reporting pipelines and dashboards.",
                "fingerprint": "sim-fp-2",
                "relevant": True,
                "relevance_score": 0.95,
                "extraction": {"skills": ["SQL", "Python"]},
            },
        ]

        brief_data: dict[str, Any] = {
            "summary": summary_text,
            "outlook": "Favourable",
            "outlook_reason": (
                "Strong posting volume across diverse employers with steady pay transparency."
            ),
            "insights": [
                {
                    "topic": "Demand & Volume",
                    "claim": "82 relevant postings identified out of 100 fetched.",
                    "confidence": "Medium" if failed_count else "High",
                    "n_postings": 82,
                    "evidence_ids": ["sim-1", "sim-2"],
                },
                {
                    "topic": "Compensation",
                    "claim": (
                        f"Median pay is {stats_data['currency']} 125,000 (Q1 95,000 - Q3 155,000)."
                    ),
                    "confidence": "Medium" if failed_count else "High",
                    "n_postings": 34,
                    "evidence_ids": ["sim-1"],
                },
            ],
            "recommendations": [
                {
                    "target_title": req.role,
                    "salary_band": f"{stats_data['currency']} 95,000 - 155,000 (median 125,000)",
                    "top_skills": ["SQL", "Python", "Power BI"],
                }
            ],
            "run_notes": [
                "Simulated runtime execution",
                "Postings: fetched=100, relevant=82, disclosed=34 (41%)",
                "Source attribution: The Adzuna API (https://www.adzuna.com).",
            ],
            "evidence_index": {
                "sim-1": {
                    "id": "sim-1",
                    "title": req.role,
                    "company": "Acme Analytics",
                    "location": req.location,
                    "url": "https://www.adzuna.com",
                },
                "sim-2": {
                    "id": "sim-2",
                    "title": f"Senior {req.role}",
                    "company": "Beta Tech",
                    "location": req.location,
                    "url": "https://www.adzuna.com",
                },
            },
            "attribution": (
                "Job postings and salary data powered by The Adzuna API (https://www.adzuna.com)."
            ),
        }
        await emitter.emit(
            "artifact.updated",
            {"artifact": "brief", "version": 1, "data": brief_data},
        )
        await emitter.emit(
            "step.completed",
            {
                "node": "write_brief",
                "label": "Synthesizing market brief",
                "index": 7,
                "summary": "Outlook: Favourable",
                "duration_ms": 95.0,
            },
        )

        usage_data = {"tokens_in": 1100, "tokens_out": 380, "api_calls": 2}
        # Yield before brief.ready / run.completed so RunManager saves the brief to Postgres first
        yield RuntimeSignal(
            kind="completed",
            brief=brief_data,
            stats=stats_data,
            markdown=f"# Talent Market Brief\n\n{summary_text}\n",
            postings=sim_postings,
            usage=usage_data,
        )

        await emitter.emit(
            "brief.ready",
            {
                "brief_url": f"/api/runs/{run_id}/brief?format=json",
                "summary": summary_text,
            },
        )
        await emitter.emit("usage", usage_data)
        elapsed_ms = round((time.monotonic() - started) * 1000, 1)
        await emitter.emit(
            "run.completed",
            {"status": "completed", "duration_ms": elapsed_ms},
        )

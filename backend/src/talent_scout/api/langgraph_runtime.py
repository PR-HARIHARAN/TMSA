"""LangGraphRuntime bridging compiled StateGraph to the Stage B2/B3 EventEmitter contract."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command
from pydantic import SecretStr

from talent_scout.api.event_bus import EventEmitter
from talent_scout.api.globals import (
    NODE_METADATA,
    SharedResources,
    redact_secrets,
    redact_url,
    sanitize_untrusted_text,
)
from talent_scout.api.runtime import RuntimeSignal
from talent_scout.config import Settings
from talent_scout.graph import build_graph
from talent_scout.graph.nodes.approve import PlanApprovalResponse
from talent_scout.llm.factory import build_chat_model
from talent_scout.models.analysis import BatchAnalysis, MarketStats
from talent_scout.models.brief import MarketBrief
from talent_scout.models.posting import FetchEvent, Posting
from talent_scout.models.request import ClarificationResponse, HiringRequest
from talent_scout.persistence import build_checkpointer
from talent_scout.render import render_brief_markdown
from talent_scout.state import AgentInput
from talent_scout.tools.adzuna import AdzunaClient
from talent_scout.tools.limiter import CallBudget

_NODE_META_MAP: dict[str, dict[str, Any]] = {m["node"]: m for m in NODE_METADATA}
_USER_VISIBLE_NODES: frozenset[str] = frozenset(
    m["node"] for m in NODE_METADATA if m.get("user_visible")
)


def _sanitized_posting_record(p: Posting, *, relevant: bool) -> dict[str, Any]:
    return {
        "posting_id": p.id,
        "title": sanitize_untrusted_text(p.title, max_len=200),
        "company": sanitize_untrusted_text(p.company, max_len=150),
        "location": sanitize_untrusted_text(p.location, max_len=150),
        "salary_min": p.salary_min,
        "salary_max": p.salary_max,
        "currency": p.currency,
        "salary_is_predicted": p.salary_is_predicted,
        "posted_at": p.created or None,
        "url": redact_url(p.redirect_url),
        "snippet": sanitize_untrusted_text(p.description_snippet, max_len=500),
        "fingerprint": p.fingerprint,
        "relevant": relevant,
        "relevance_score": 1.0 if relevant else 0.0,
        "extraction": None,
    }


class LangGraphRuntime:
    """Real LangGraph AgentRuntime compiled once at startup and sharing checkpointer/limiters."""

    def __init__(
        self,
        *,
        settings: Settings,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
        shared: SharedResources | None = None,
        adzuna_client: AdzunaClient | None = None,
        assess_model: BaseChatModel | None = None,
        plan_model: BaseChatModel | None = None,
        fetch_model: BaseChatModel | None = None,
        extraction_model: BaseChatModel | None = None,
        brief_model: BaseChatModel | None = None,
        fallback_model: BaseChatModel | None = None,
        min_relevant: int = 15,
    ) -> None:
        self.settings = settings
        self.shared = shared or SharedResources()
        self.min_relevant = min_relevant
        self._injected_adzuna = adzuna_client
        self._assess_model = assess_model
        self._plan_model = plan_model
        self._fetch_model = fetch_model
        self._extraction_model = extraction_model
        self._brief_model = brief_model
        self._fallback_model = fallback_model
        self.checkpointer = (
            checkpointer if checkpointer is not None else build_checkpointer("memory")
        )

        self.adzuna_client = adzuna_client or self._build_adzuna_client(settings)
        self.graph: Any = None
        if (
            settings.agent_mode != "live"
            or settings.get_groq_api_keys()
            or any(
                m is not None
                for m in (
                    assess_model,
                    plan_model,
                    fetch_model,
                    extraction_model,
                    brief_model,
                    fallback_model,
                )
            )
        ):
            self.graph = self._compile_for_settings(settings, self.adzuna_client)

    def _build_adzuna_client(
        self,
        settings: Settings,
        *,
        force_live: bool = False,
    ) -> AdzunaClient:
        mode = "live" if force_live else settings.jobs_api_mode
        return AdzunaClient(
            app_id=settings.adzuna_app_id.get_secret_value(),
            app_key=settings.adzuna_app_key.get_secret_value(),
            mode=mode,
            limiter=self.shared.adzuna_limiter,
            circuit_breaker=self.shared.adzuna_breaker,
            budget=CallBudget(max_calls=settings.max_api_calls_per_run),
        )

    def _compile_for_settings(
        self,
        settings: Settings,
        adzuna_client: AdzunaClient,
    ) -> Any:
        groq_keys = settings.get_groq_api_keys()
        has_key = bool(groq_keys)
        fast = (
            self._assess_model
            or self._plan_model
            or self._fetch_model
            or self._extraction_model
            or (
                build_chat_model("fast", settings=settings)
                if settings.agent_mode == "live" and has_key
                else None
            )
        )
        strong = self._brief_model or (
            build_chat_model("primary", settings=settings)
            if settings.agent_mode == "live" and has_key
            else None
        )
        fb = self._fallback_model or (
            build_chat_model("fallback", settings=settings)
            if settings.agent_mode == "live" and has_key
            else None
        )
        return build_graph(
            checkpointer=self.checkpointer,
            adzuna_client=adzuna_client,
            assess_model=self._assess_model or fast,
            plan_model=self._plan_model or fast,
            fetch_model=self._fetch_model or fast,
            extraction_model=self._extraction_model or fast,
            brief_model=strong,
            fallback_model=fb,
            groq_api_keys=groq_keys,
            approve_plan_enabled=settings.approve_plan,
            min_relevant=self.min_relevant,
            max_postings_analysed=settings.max_postings_analysed,
        )

    def _resolve_graph(self, user_credentials: dict[str, str] | None) -> Any:
        creds = user_credentials or {}
        groq_key = creds.get("groq_api_key", "").strip()
        groq_keys = creds.get("groq_api_keys", "").strip()
        app_id = creds.get("adzuna_app_id", "").strip()
        app_key = creds.get("adzuna_app_key", "").strip()

        if not (groq_key or groq_keys or (app_id and app_key)):
            if self.graph is not None:
                return self.graph
            return self._compile_for_settings(self.settings, self.adzuna_client)

        updates: dict[str, Any] = {}
        if groq_key:
            updates["groq_api_key"] = SecretStr(groq_key)
        if groq_keys:
            updates["groq_api_keys"] = SecretStr(groq_keys)
        if app_id:
            updates["adzuna_app_id"] = SecretStr(app_id)
        if app_key:
            updates["adzuna_app_key"] = SecretStr(app_key)
        eff_settings = self.settings.model_copy(update=updates)
        eff_client = self._injected_adzuna or self._build_adzuna_client(
            eff_settings,
            force_live=bool(app_id and app_key),
        )
        return self._compile_for_settings(eff_settings, eff_client)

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
        started = time.monotonic()
        config: RunnableConfig = {
            "configurable": {"thread_id": run_id},
            "recursion_limit": 40,
        }

        is_chat_entry = bool(user_message and user_message.strip())

        if resume is not None:
            int_id = str(
                resume.get("interrupt_id", uuid.uuid4())
                if isinstance(resume, dict)
                else uuid.uuid4()
            )
            await emitter.emit("interrupt.resolved", {"interrupt_id": int_id})
            await emitter.emit("run.status", {"status": "running"})
            # Strip backend-only interrupt_id before passing to graph Command(resume=...)
            clean_resume = (
                {k: v for k, v in resume.items() if k != "interrupt_id"}
                if isinstance(resume, dict)
                else resume
            )
            graph_input: AgentInput | Command[Any] = Command(resume=clean_resume)
        else:
            await emitter.emit("run.status", {"status": "running"})
            if is_chat_entry and user_input is None:
                graph_input = {
                    "message": str(user_message).strip(),
                    "chat_options": dict(chat_options or {}),
                }
            else:
                req = user_input or HiringRequest(role="Data Analyst", location="London")
                graph_input = {"request": req}

        batch_done = 0
        batch_failed = 0
        node_start = time.monotonic()
        interrupted_signal: RuntimeSignal | None = None
        streamed_msg_id: str | None = None

        active_graph = self._resolve_graph(user_credentials)
        async for mode, chunk in active_graph.astream(
            graph_input,
            config=config,
            stream_mode=["updates", "messages", "custom"],
        ):
            if mode == "custom" and isinstance(chunk, dict):
                ev_type = str(chunk.get("type", "status.text"))
                ev_data = redact_secrets(chunk.get("data", {}))
                await emitter.emit(ev_type, ev_data)
                continue

            if mode == "messages":
                # Only forward prose deltas from user-visible nodes, never raw structured JSON
                if isinstance(chunk, tuple) and len(chunk) == 2:
                    msg_chunk, metadata = chunk
                    node_tag = str((metadata or {}).get("langgraph_node", ""))
                    if node_tag in _USER_VISIBLE_NODES:
                        delta = str(getattr(msg_chunk, "content", "") or "")
                        if delta and not delta.lstrip().startswith("{"):
                            if streamed_msg_id is None:
                                streamed_msg_id = f"msg-{uuid.uuid4().hex[:8]}"
                                await emitter.emit(
                                    "message.started",
                                    {"message_id": streamed_msg_id, "channel": "assistant"},
                                )
                            await emitter.emit(
                                "message.delta",
                                {
                                    "message_id": streamed_msg_id,
                                    "channel": "assistant",
                                    "delta": delta,
                                },
                            )
                continue

            if mode != "updates" or not isinstance(chunk, dict):
                continue

            if "__interrupt__" in chunk:
                interrupts = chunk["__interrupt__"]
                payload = dict(interrupts[0].value) if interrupts else {}
                kind: Any = (
                    "approve_plan"
                    if "plan" in payload and "questions" not in payload
                    else "clarify"
                )
                int_id = str(uuid.uuid4())
                schema = (
                    PlanApprovalResponse.model_json_schema()
                    if kind == "approve_plan"
                    else ClarificationResponse.model_json_schema()
                )
                await emitter.emit(
                    "interrupt.requested",
                    {
                        "interrupt_id": int_id,
                        "kind": kind,
                        "questions": payload.get("questions", []),
                        "plan": payload.get("plan"),
                        "response_schema": schema,
                    },
                )
                await emitter.emit(
                    "run.status",
                    {"status": "awaiting_input", "reason": str(payload.get("reason", ""))},
                )
                interrupted_signal = RuntimeSignal(
                    kind="interrupt",
                    interrupt_id=int_id,
                    interrupt_kind=kind,
                    interrupt_payload=redact_secrets(payload),
                    response_schema=schema,
                )
                break

            for node_name, node_data in chunk.items():
                data_dict = node_data if isinstance(node_data, dict) else {}
                if node_name == "general_chat" and not is_chat_entry:
                    continue

                meta = _NODE_META_MAP.get(
                    node_name, {"label": node_name.replace("_", " ").title(), "index": 0}
                )
                await emitter.emit(
                    "step.started",
                    {"node": node_name, "label": meta["label"], "index": meta["index"]},
                )

                summary_str: str | None = None

                if node_name == "general_chat":
                    chat_tc = data_dict.get("chat_tool_call")
                    chat_reply_txt = data_dict.get("chat_reply")
                    if isinstance(chat_tc, dict):
                        tc_id = str(chat_tc.get("tool_call_id") or f"tc-chat-{run_id[:8]}")
                        safe_tc_args = redact_secrets(dict(chat_tc.get("args") or {}))
                        await emitter.emit(
                            "tool.call.started",
                            {
                                "tool_call_id": tc_id,
                                "name": "start_market_scout",
                                "label": "Start Market Scout Pipeline",
                                "args": safe_tc_args,
                                "node": "general_chat",
                            },
                        )
                        await emitter.emit(
                            "tool.call.completed",
                            {
                                "tool_call_id": tc_id,
                                "duration_ms": 15.0,
                                "attempts": 1,
                                "result_summary": safe_tc_args,
                            },
                        )
                        summary_str = "Launched start_market_scout"
                    elif isinstance(chat_reply_txt, str) and chat_reply_txt:
                        if streamed_msg_id is None:
                            streamed_msg_id = f"msg-{uuid.uuid4().hex[:8]}"
                            await emitter.emit(
                                "message.started",
                                {"message_id": streamed_msg_id, "channel": "assistant"},
                            )
                            await emitter.emit(
                                "message.delta",
                                {
                                    "message_id": streamed_msg_id,
                                    "channel": "assistant",
                                    "delta": chat_reply_txt,
                                },
                            )
                        await emitter.emit(
                            "message.completed",
                            {
                                "message_id": streamed_msg_id,
                                "channel": "assistant",
                                "text": chat_reply_txt,
                            },
                        )
                        summary_str = "Replied in general chat"

                elif node_name == "plan_search" and data_dict.get("plan") is not None:
                    plan_obj = data_dict["plan"]
                    plan_dump = (
                        plan_obj.model_dump() if hasattr(plan_obj, "model_dump") else dict(plan_obj)
                    )
                    await emitter.emit(
                        "artifact.updated",
                        {"artifact": "plan", "version": 1, "data": plan_dump},
                    )
                    n_vars = len(plan_dump.get("title_variants", []))
                    summary_str = f"Country={plan_dump.get('country')}, {n_vars} variants"

                elif node_name == "fetch_postings":
                    events: list[FetchEvent] = data_dict.get("fetch_log", [])
                    postings_batch: list[Posting] = data_dict.get("postings", [])
                    for idx_ev, ev in enumerate(events, start=1):
                        tc_id = f"tc-{run_id[:8]}-{idx_ev}"
                        safe_args = redact_secrets(
                            {
                                "what": ev.query,
                                "country": ev.country,
                                "page": ev.page,
                            }
                        )
                        await emitter.emit(
                            "tool.call.started",
                            {
                                "tool_call_id": tc_id,
                                "name": "search_jobs",
                                "label": "Adzuna Job Search",
                                "args": safe_args,
                                "node": "fetch_postings",
                            },
                        )
                        if ev.error:
                            await emitter.emit(
                                "tool.call.failed",
                                {
                                    "tool_call_id": tc_id,
                                    "error_code": "adzuna_fetch_error",
                                    "message": redact_secrets(ev.error),
                                    "retryable": True,
                                    "attempts": 1,
                                },
                            )
                        else:
                            if ev.cache_hit:
                                await emitter.emit(
                                    "tool.call.progress",
                                    {
                                        "tool_call_id": tc_id,
                                        "kind": "cache_hit",
                                        "detail": {"page": ev.page},
                                    },
                                )
                            else:
                                await emitter.emit(
                                    "tool.call.progress",
                                    {
                                        "tool_call_id": tc_id,
                                        "kind": "page_fetched",
                                        "detail": {"page": ev.page, "returned": ev.returned_count},
                                    },
                                )
                            await emitter.emit(
                                "tool.call.completed",
                                {
                                    "tool_call_id": tc_id,
                                    "duration_ms": 25.0,
                                    "attempts": 1,
                                    "result_summary": {"returned": ev.returned_count},
                                    "artifact_ref": f"/api/runs/{run_id}/postings",
                                },
                            )
                    summary_str = f"Fetched {len(postings_batch)} postings"

                elif node_name == "broaden_search":
                    retry_num = int(data_dict.get("retries_used", 1))
                    assumptions = data_dict.get("assumptions", [])
                    await emitter.emit(
                        "search.broadened",
                        {
                            "retry_number": retry_num,
                            "change": str(assumptions[-1]) if assumptions else "Broadened search",
                        },
                    )

                elif node_name == "analyse_batch":
                    batches: list[BatchAnalysis] = data_dict.get("batch_results", [])
                    for b in batches:
                        batch_done += 1
                        if b.failed:
                            batch_failed += 1
                            await emitter.emit(
                                "warning",
                                {
                                    "code": "batch_partial_failure",
                                    "message": (
                                        f"Batch {b.batch_index} failed: {b.error or 'unknown'}"
                                    ),
                                    "node": "analyse_batch",
                                },
                            )
                        await emitter.emit(
                            "batch.progress",
                            {
                                "stage": "analyse_batch",
                                "done": batch_done,
                                "total": max(batch_done, 1),
                                "failed": batch_failed,
                                "item_label": f"Batch {b.batch_index + 1}",
                            },
                        )

                elif node_name == "compute_stats" and data_dict.get("stats") is not None:
                    stats_obj: MarketStats = data_dict["stats"]
                    stats_dump = stats_obj.model_dump()
                    await emitter.emit(
                        "artifact.updated",
                        {"artifact": "stats", "version": 1, "data": stats_dump},
                    )
                    summary_str = (
                        f"{stats_obj.total_relevant} relevant, "
                        f"{stats_obj.disclosed_salary_count} disclosed salaries"
                    )

                for w in data_dict.get("warnings", []):
                    await emitter.emit(
                        "warning",
                        {
                            "code": "node_warning",
                            "message": redact_secrets(str(w)),
                            "node": node_name,
                        },
                    )

                duration_ms = round((time.monotonic() - node_start) * 1000, 1)
                node_start = time.monotonic()
                await emitter.emit(
                    "step.completed",
                    {
                        "node": node_name,
                        "label": meta["label"],
                        "index": meta["index"],
                        "summary": summary_str,
                        "duration_ms": duration_ms,
                    },
                )

        if interrupted_signal is not None:
            yield interrupted_signal
            return

        # Fetch final checkpoint state to emit brief, usage, and sanitized postings
        try:
            snap = await active_graph.aget_state(config)
        except Exception:
            snap = await asyncio.to_thread(active_graph.get_state, config)

        final_vals = dict(snap.values) if snap and snap.values else {}
        brief_obj: MarketBrief | None = final_vals.get("brief")
        chat_reply_final: str | None = final_vals.get("chat_reply")
        stats_final: MarketStats | None = final_vals.get("stats")
        all_postings: list[Posting] = final_vals.get("postings", [])
        relevant_set = set(stats_final.relevant_ids) if stats_final else set()
        sanitized_postings = [
            _sanitized_posting_record(p, relevant=(p.id in relevant_set)) for p in all_postings
        ]

        brief_dump: dict[str, Any] | None = None
        markdown = ""
        if brief_obj is not None:
            brief_dump = redact_secrets(brief_obj.model_dump())
            markdown = render_brief_markdown(brief_obj)
            summary_txt = brief_obj.summary
            if streamed_msg_id is None:
                streamed_msg_id = f"msg-{uuid.uuid4().hex[:8]}"
                await emitter.emit(
                    "message.started",
                    {"message_id": streamed_msg_id, "channel": "assistant"},
                )
                await emitter.emit(
                    "message.delta",
                    {
                        "message_id": streamed_msg_id,
                        "channel": "assistant",
                        "delta": summary_txt,
                    },
                )
            await emitter.emit(
                "message.completed",
                {
                    "message_id": streamed_msg_id,
                    "channel": "assistant",
                    "text": summary_txt,
                },
            )
            await emitter.emit(
                "artifact.updated",
                {"artifact": "brief", "version": 1, "data": brief_dump},
            )

        run_meta = final_vals.get("run_meta")
        usage_data = {
            "tokens_in": 0,
            "tokens_out": getattr(run_meta, "tokens_used", 0) if run_meta else 0,
            "api_calls": getattr(run_meta, "api_calls", 0) if run_meta else 0,
        }

        # Yield first so RunManager saves postings/brief BEFORE brief.ready hits SSE
        yield RuntimeSignal(
            kind="completed",
            brief=brief_dump,
            chat_reply=chat_reply_final if brief_dump is None else None,
            stats=stats_final.model_dump() if stats_final else {},
            markdown=markdown,
            postings=sanitized_postings,
            usage=usage_data,
        )

        if brief_obj is not None:
            await emitter.emit(
                "brief.ready",
                {
                    "brief_url": f"/api/runs/{run_id}/brief?format=json",
                    "summary": brief_obj.summary,
                },
            )
        await emitter.emit("usage", usage_data)
        elapsed_ms = round((time.monotonic() - started) * 1000, 1)
        await emitter.emit("run.completed", {"status": "completed", "duration_ms": elapsed_ms})

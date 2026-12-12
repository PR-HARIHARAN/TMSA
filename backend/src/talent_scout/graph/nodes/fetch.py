"""Job fetching node using a bounded LangChain tool loop over Adzuna search_jobs."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool

from talent_scout.analysis.relevance import filter_relevant_postings
from talent_scout.llm.factory import invoke_with_model_fallback
from talent_scout.models.posting import FetchEvent, Posting
from talent_scout.models.request import SearchPlan
from talent_scout.state import AgentState, merge_postings
from talent_scout.tools.adzuna import AdzunaAuthError, AdzunaClient, make_search_jobs_tool


def _run_tool_loop(
    *,
    search_tool: BaseTool,
    chat_model: BaseChatModel,
    plan: SearchPlan,
    max_calls: int,
) -> tuple[list[Posting], list[FetchEvent], list[str]]:
    """Run a bounded tool-calling loop where the model invokes search_jobs."""
    messages: list[BaseMessage] = [
        SystemMessage(
            content=(
                "You are a job-search coordinator. Call the search_jobs tool to gather "
                "postings matching the SearchPlan. Paginate (page=1, 2, ...) up to "
                f"{max_calls} tool calls until target_count={plan.target_count} is approached "
                "or no more results exist. Stop calling tools once done."
            )
        ),
        HumanMessage(
            content=(
                f"SearchPlan: title_variants={plan.title_variants}, "
                f"country={plan.country}, location={plan.location!r}, "
                f"max_days_old={plan.max_days_old}, target_count={plan.target_count}"
            )
        ),
    ]

    collected: list[Posting] = []
    events: list[FetchEvent] = []
    warnings: list[str] = []
    calls_made = 0

    loop_failed = False
    try:
        while calls_made < max_calls:
            ai_msg = invoke_with_model_fallback(
                (chat_model,),
                lambda m: m.bind_tools([search_tool]).invoke(messages),
            )
            messages.append(ai_msg)
            tool_calls = getattr(ai_msg, "tool_calls", None) or []
            if not tool_calls:
                break

            for tc in tool_calls:
                if calls_made >= max_calls:
                    warnings.append(f"Reached max tool calls per fetch round ({max_calls}).")
                    break
                calls_made += 1
                args = tc.get("args", {})
                try:
                    tool_msg = search_tool.invoke(tc)
                except AdzunaAuthError:
                    raise
                except Exception as exc:
                    warnings.append(f"search_jobs tool call failed: {exc}")
                    messages.append(
                        ToolMessage(
                            content=f"Tool call error: {exc}. Use valid arguments.",
                            tool_call_id=tc.get("id", f"call-{calls_made}"),
                        )
                    )
                    continue

                if isinstance(tool_msg, ToolMessage):
                    messages.append(tool_msg)
                    artifact = tool_msg.artifact
                    if isinstance(artifact, dict):
                        collected.extend(artifact.get("postings", []))
                        event = artifact.get("event")
                        if isinstance(event, FetchEvent):
                            events.append(event)
                else:
                    # Fallback if tool returned raw tuple
                    messages.append(
                        ToolMessage(
                            content=str(tool_msg),
                            tool_call_id=tc.get("id", f"call-{calls_made}"),
                        )
                    )
                _ = args  # explicit local
    except AdzunaAuthError:
        raise
    except Exception as exc:
        loop_failed = True
        warnings.append(f"LLM fetch loop degraded ({exc}); falling back to deterministic search.")

    if (loop_failed or calls_made == 0) and len(collected) < plan.target_count:
        remaining = max(1, max_calls - calls_made)
        det_postings, det_events, det_warnings = _run_deterministic_fetch(
            search_tool=search_tool,
            plan=plan,
            max_calls=remaining,
        )
        collected.extend(det_postings)
        events.extend(det_events)
        warnings.extend(det_warnings)

    return collected, events, warnings


def _run_deterministic_fetch(
    *,
    search_tool: BaseTool,
    plan: SearchPlan,
    max_calls: int,
) -> tuple[list[Posting], list[FetchEvent], list[str]]:
    """Fallback deterministic pagination when no chat model is supplied."""
    collected: list[Posting] = []
    events: list[FetchEvent] = []
    warnings: list[str] = []
    calls_made = 0

    for variant in plan.title_variants:
        page = 1
        while calls_made < max_calls and len(collected) < plan.target_count:
            calls_made += 1
            tool_msg = search_tool.invoke(
                {
                    "name": "search_jobs",
                    "args": {
                        "what": variant,
                        "where": plan.location,
                        "country": plan.country,
                        "page": page,
                        "max_days_old": plan.max_days_old,
                        "results_per_page": 50,
                    },
                    "id": f"det-{calls_made}",
                    "type": "tool_call",
                }
            )
            artifact = tool_msg.artifact if isinstance(tool_msg, ToolMessage) else {}
            if not isinstance(artifact, dict):
                break
            batch: list[Posting] = artifact.get("postings", [])
            event: FetchEvent | None = artifact.get("event")
            if event is not None:
                events.append(event)
            collected.extend(batch)
            total_count = int(artifact.get("total_count", 0))
            if not batch or page * 50 >= total_count:
                break
            page += 1

    return collected, events, warnings


def make_fetch_postings_node(
    client: AdzunaClient,
    *,
    chat_model: BaseChatModel | None = None,
    min_relevant: int = 15,
    max_tool_calls_per_round: int = 6,
) -> Callable[[AgentState], dict[str, Any]]:
    """Build the fetch_postings node wired to AdzunaClient and optional LLM."""
    search_tool = make_search_jobs_tool(client)

    def fetch_postings(state: AgentState) -> dict[str, Any]:
        plan = state.get("plan")
        if plan is None:
            return {"insufficient": True, "warnings": ["Missing SearchPlan in fetch_postings."]}

        try:
            if chat_model is not None:
                new_postings, events, warnings = _run_tool_loop(
                    search_tool=search_tool,
                    chat_model=chat_model,
                    plan=plan,
                    max_calls=max_tool_calls_per_round,
                )
            else:
                new_postings, events, warnings = _run_deterministic_fetch(
                    search_tool=search_tool,
                    plan=plan,
                    max_calls=max_tool_calls_per_round,
                )
        except AdzunaAuthError:
            raise
        except Exception as exc:
            new_postings, events, warnings = (
                [],
                [],
                [f"Fetch degraded due to error: {exc}"],
            )

        all_postings = merge_postings(state.get("postings", []), new_postings)
        relevant = filter_relevant_postings(all_postings, plan.title_variants)
        retries_used = state.get("retries_used", 0)
        insufficient = len(relevant) < min_relevant

        if insufficient and retries_used >= 2:
            warnings.append(
                f"Proceeding with thin data ({len(relevant)} relevant postings) "
                "after 2 broaden attempts."
            )

        run_meta = state["run_meta"].model_copy(
            update={"api_calls": state["run_meta"].api_calls + len(events)}
        )

        return {
            "postings": new_postings,
            "fetch_log": events,
            "insufficient": insufficient,
            "warnings": warnings,
            "run_meta": run_meta,
        }

    return fetch_postings

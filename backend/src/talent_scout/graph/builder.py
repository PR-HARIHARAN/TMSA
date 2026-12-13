"""LangGraph StateGraph construction and compilation."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from pydantic import SecretStr

from talent_scout.graph.nodes import (
    BatchTaskInput,
    ask_user,
    broaden_search,
    compute_stats,
    finalize,
    intake_request,
    make_analyse_batch_node,
    make_approve_plan_node,
    make_assess_request_node,
    make_dispatch_batches_node,
    make_fetch_postings_node,
    make_general_chat_node,
    make_plan_search_node,
    make_route_to_batches,
    make_write_brief_node,
    merge_analysis,
    validate_brief,
)
from talent_scout.graph.routing import (
    route_after_assess,
    route_after_chat,
    route_after_sufficiency,
    route_after_validate,
)
from talent_scout.persistence import build_checkpointer
from talent_scout.state import AgentInput, AgentOutput, AgentState
from talent_scout.tools.adzuna import AdzunaClient


def build_graph(
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    *,
    adzuna_client: AdzunaClient | None = None,
    chat_model: BaseChatModel | None = None,
    assess_model: BaseChatModel | None = None,
    plan_model: BaseChatModel | None = None,
    fetch_model: BaseChatModel | None = None,
    extraction_model: BaseChatModel | None = None,
    brief_model: BaseChatModel | None = None,
    fallback_model: BaseChatModel | None = None,
    groq_api_keys: Sequence[SecretStr] = (),
    approve_plan_enabled: bool = False,
    min_relevant: int = 15,
    max_postings_analysed: int = 400,
) -> CompiledStateGraph[AgentState, None, AgentInput, AgentOutput]:

    builder: StateGraph[AgentState, None, AgentInput, AgentOutput] = StateGraph(
        AgentState,
        input_schema=AgentInput,
        output_schema=AgentOutput,
    )

    client = adzuna_client if adzuna_client is not None else AdzunaClient(mode="replay")
    chat_node = make_general_chat_node(
        chat_model=chat_model or assess_model,
        fallback_model=fallback_model,
    )
    assess_node = make_assess_request_node(
        assess_model=assess_model,
        fallback_model=fallback_model,
    )
    plan_node = make_plan_search_node(
        plan_model=plan_model,
        fallback_model=fallback_model,
    )
    approve_node = make_approve_plan_node(
        enabled=approve_plan_enabled,
        edit_model=chat_model or assess_model,
        fallback_model=fallback_model,
    )
    fetch_node = make_fetch_postings_node(
        client,
        chat_model=fetch_model,
        min_relevant=min_relevant,
    )
    dispatch_node = make_dispatch_batches_node(max_postings=max_postings_analysed)
    route_to_batches = make_route_to_batches(max_postings=max_postings_analysed)
    analyse_node = make_analyse_batch_node(
        extraction_model=extraction_model,
        fallback_model=fallback_model,
        groq_api_keys=groq_api_keys,
    )
    write_brief_node = make_write_brief_node(
        primary_model=brief_model,
        fallback_model=fallback_model,
    )

    def _general_chat(state: AgentState) -> dict[str, Any]:
        return chat_node(state)

    def _assess_request(state: AgentState) -> dict[str, Any]:
        return assess_node(state)

    def _plan_search(state: AgentState) -> dict[str, Any]:
        return plan_node(state)

    def _approve_plan(state: AgentState) -> dict[str, Any]:
        return approve_node(state)

    def _fetch_postings(state: AgentState) -> dict[str, Any]:
        return fetch_node(state)

    def _dispatch_batches(state: AgentState) -> dict[str, Any]:
        return dispatch_node(state)

    def _analyse_batch(state: BatchTaskInput) -> dict[str, Any]:
        return analyse_node(state)

    def _write_brief(state: AgentState) -> dict[str, Any]:
        return write_brief_node(state)

    builder.add_node("general_chat", _general_chat)
    builder.add_node("intake_request", intake_request)
    builder.add_node("assess_request", _assess_request)
    builder.add_node("ask_user", ask_user)
    builder.add_node("plan_search", _plan_search)
    builder.add_node("approve_plan", _approve_plan)
    builder.add_node("fetch_postings", _fetch_postings)
    builder.add_node("broaden_search", broaden_search)
    builder.add_node("dispatch_batches", _dispatch_batches)
    builder.add_node("analyse_batch", _analyse_batch)
    builder.add_node("merge_analysis", merge_analysis)
    builder.add_node("compute_stats", compute_stats)
    builder.add_node("write_brief", _write_brief)
    builder.add_node("validate_brief", validate_brief)
    builder.add_node("finalize", finalize)

    builder.add_edge(START, "general_chat")
    builder.add_conditional_edges(
        "general_chat",
        route_after_chat,
        {"intake_request": "intake_request", "__end__": END},
    )
    builder.add_edge("intake_request", "assess_request")
    builder.add_conditional_edges(
        "assess_request",
        route_after_assess,
        {"plan_search": "plan_search", "ask_user": "ask_user"},
    )
    builder.add_edge("ask_user", "assess_request")
    builder.add_edge("plan_search", "approve_plan")
    builder.add_edge("approve_plan", "fetch_postings")
    builder.add_conditional_edges(
        "fetch_postings",
        route_after_sufficiency,
        {"dispatch_batches": "dispatch_batches", "broaden_search": "broaden_search"},
    )
    builder.add_edge("broaden_search", "fetch_postings")
    builder.add_conditional_edges("dispatch_batches", route_to_batches, ["analyse_batch"])
    builder.add_edge("analyse_batch", "merge_analysis")
    builder.add_edge("merge_analysis", "compute_stats")
    builder.add_edge("compute_stats", "write_brief")
    builder.add_edge("write_brief", "validate_brief")
    builder.add_conditional_edges(
        "validate_brief",
        route_after_validate,
        {"finalize": "finalize", "write_brief": "write_brief"},
    )
    builder.add_edge("finalize", END)

    active_checkpointer = checkpointer if checkpointer is not None else build_checkpointer("memory")
    return builder.compile(checkpointer=active_checkpointer)

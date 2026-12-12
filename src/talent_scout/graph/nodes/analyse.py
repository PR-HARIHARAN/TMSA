"""Parallel Send-based batch analysis, merge, and deterministic stats nodes."""

from __future__ import annotations

import math
import threading
from collections.abc import Callable
from typing import Any, TypedDict

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.types import Send

from talent_scout.analysis.relevance import score_title_relevance
from talent_scout.analysis.skills import extract_skills_deterministic
from talent_scout.analysis.stats import compute_market_stats
from talent_scout.llm.prompts.extraction import build_extraction_messages
from talent_scout.models.analysis import (
    BatchAnalysis,
    BatchExtractionResult,
    PostingExtraction,
)
from talent_scout.models.posting import Posting
from talent_scout.state import AgentState


class BatchTaskInput(TypedDict):
    """Payload sent to each parallel analyse_batch worker via LangGraph Send."""

    batch_index: int
    postings: list[Posting]
    target_role: str
    title_variants: list[str]


def make_batches(
    postings: list[Posting],
    *,
    max_postings: int = 400,
    single_pass_limit: int = 200,
    batch_size: int = 100,
) -> tuple[list[list[Posting]], bool]:
    """Slice postings into one pass (<=200) or ceil(n/100) batches (>200).

    Returns (batches, was_capped).
    """
    was_capped = len(postings) > max_postings
    bounded = postings[:max_postings]
    if not bounded:
        return [[]], was_capped
    if len(bounded) <= single_pass_limit:
        return [bounded], was_capped

    num_batches = math.ceil(len(bounded) / batch_size)
    batches = [bounded[i * batch_size : (i + 1) * batch_size] for i in range(num_batches)]
    return batches, was_capped


def make_dispatch_batches_node(
    *,
    max_postings: int = 400,
) -> Callable[[AgentState], dict[str, Any]]:
    """Record a warning if postings exceed the per-run analysis cap."""

    def dispatch_batches(state: AgentState) -> dict[str, Any]:
        postings = state.get("postings", [])
        if len(postings) > max_postings:
            return {
                "warnings": [
                    f"Capped analysed postings at {max_postings} (fetched {len(postings)})."
                ]
            }
        return {}

    return dispatch_batches


def make_route_to_batches(
    *,
    max_postings: int = 400,
) -> Callable[[AgentState], list[Send]]:
    """Fan out batches via LangGraph Send."""

    def route_to_batches(state: AgentState) -> list[Send]:
        postings = state.get("postings", [])
        plan = state.get("plan")
        target_role = state["request"].role
        title_variants = plan.title_variants if plan else [target_role]

        batches, _ = make_batches(postings, max_postings=max_postings)
        return [
            Send(
                "analyse_batch",
                BatchTaskInput(
                    batch_index=idx,
                    postings=batch,
                    target_role=target_role,
                    title_variants=title_variants,
                ),
            )
            for idx, batch in enumerate(batches)
        ]

    return route_to_batches


def _deterministic_extract_batch(
    postings: list[Posting],
    title_variants: list[str],
) -> list[PostingExtraction]:
    extractions: list[PostingExtraction] = []
    for p in postings:
        rel = score_title_relevance(p.title, title_variants) >= 0.55
        skills = extract_skills_deterministic(f"{p.title} {p.description_snippet}") if rel else []
        extractions.append(
            PostingExtraction(
                posting_id=p.id,
                relevant=rel,
                skills=skills,
                irrelevance_reason=None if rel else "Title below deterministic match threshold.",
            )
        )
    return extractions


_LLM_SUBCHUNK_SIZE = 25


def _invoke_chunk(
    chunk: list[Posting],
    *,
    target_role: str,
    title_variants: list[str],
    extraction_model: BaseChatModel,
    fallback_model: BaseChatModel | None,
) -> list[PostingExtraction]:
    messages = build_extraction_messages(
        target_role=target_role,
        title_variants=title_variants,
        postings=chunk,
    )
    last_error: Exception | None = None
    for model in (extraction_model, extraction_model, fallback_model):
        if model is None:
            continue
        try:
            structured = model.with_structured_output(BatchExtractionResult)
            raw_result = structured.invoke(messages)
            parsed = (
                raw_result
                if isinstance(raw_result, BatchExtractionResult)
                else BatchExtractionResult.model_validate(raw_result)
            )
            return parsed.extractions
        except Exception as exc:
            last_error = exc
    raise RuntimeError(str(last_error) if last_error else "Batch extraction failed")


def make_analyse_batch_node(
    *,
    extraction_model: BaseChatModel | None = None,
    fallback_model: BaseChatModel | None = None,
    max_concurrency: int = 4,
    subchunk_size: int = _LLM_SUBCHUNK_SIZE,
) -> Callable[[BatchTaskInput], dict[str, Any]]:
    """Build the parallel analyse_batch worker with bounded concurrency and failure isolation."""
    semaphore = threading.Semaphore(max_concurrency)

    def analyse_batch(task: BatchTaskInput) -> dict[str, Any]:
        idx = task["batch_index"]
        postings = task["postings"]
        if not postings:
            return {"batch_results": [BatchAnalysis(batch_index=idx, extractions=[])]}

        if extraction_model is None:
            extractions = _deterministic_extract_batch(postings, task["title_variants"])
            return {"batch_results": [BatchAnalysis(batch_index=idx, extractions=extractions)]}

        all_extractions: list[PostingExtraction] = []
        with semaphore:
            try:
                for start in range(0, len(postings), subchunk_size):
                    chunk = postings[start : start + subchunk_size]
                    all_extractions.extend(
                        _invoke_chunk(
                            chunk,
                            target_role=task["target_role"],
                            title_variants=task["title_variants"],
                            extraction_model=extraction_model,
                            fallback_model=fallback_model,
                        )
                    )
                return {
                    "batch_results": [BatchAnalysis(batch_index=idx, extractions=all_extractions)]
                }
            except Exception as exc:
                return {
                    "batch_results": [
                        BatchAnalysis(
                            batch_index=idx,
                            extractions=[],
                            failed=True,
                            error=str(exc),
                        )
                    ]
                }

    return analyse_batch


def merge_analysis(state: AgentState) -> dict[str, Any]:
    """Validate merged batch results and warn if any batch failed."""
    batches = state.get("batch_results", [])
    failed = [b for b in batches if b.failed]
    if not failed:
        return {}
    ok = len(batches) - len(failed)
    return {
        "warnings": [
            f"{ok} of {len(batches)} batches analysed via LLM; "
            f"{len(failed)} failed batch(es) fell back to deterministic extraction."
        ]
    }


def compute_stats(state: AgentState) -> dict[str, Any]:
    """Compute deterministic MarketStats from stored postings and batch extractions."""
    postings = state.get("postings", [])
    batch_results = state.get("batch_results", [])
    plan = state.get("plan")
    title_variants = plan.title_variants if plan else [state["request"].role]

    stats = compute_market_stats(
        postings=postings,
        batch_results=batch_results,
        title_variants=title_variants,
    )
    return {"stats": stats}

"""Parallel Send-based batch analysis, merge, and deterministic stats nodes."""

from __future__ import annotations

import math
import queue
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from typing import Any, TypedDict

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.types import Send
from pydantic import SecretStr

from talent_scout.analysis.relevance import filter_relevant_postings, score_title_relevance
from talent_scout.analysis.skills import extract_skills_deterministic
from talent_scout.analysis.stats import compute_market_stats
from talent_scout.llm.factory import (
    _emit_rate_limit_recovered_to_ui,
    _emit_rate_limit_to_ui,
    invoke_structured_with_fallback,
)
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
    """Filter fetched postings to relevant roles and warn if exceeding the analysis cap."""

    def dispatch_batches(state: AgentState) -> dict[str, Any]:
        postings = state.get("postings", [])
        plan = state.get("plan")
        target_role = state["request"].role
        title_variants = plan.title_variants if plan else [target_role]
        relevant = filter_relevant_postings(postings, title_variants)
        excluded = len(postings) - len(relevant)

        try:
            from langgraph.config import get_stream_writer

            writer = get_stream_writer()
            writer(
                {
                    "type": "status.text",
                    "data": {
                        "text": (
                            f"Filtered {len(relevant)} relevant roles from {len(postings)} "
                            f"fetched postings ({excluded} off-role excluded)"
                        ),
                        "node": "dispatch_batches",
                    },
                }
            )
        except Exception:
            pass

        if len(relevant) > max_postings:
            return {
                "warnings": [
                    f"Capped analysed postings at {max_postings} "
                    f"(filtered {len(relevant)} relevant)."
                ]
            }
        return {}

    return dispatch_batches


def make_route_to_batches(
    *,
    max_postings: int = 400,
) -> Callable[[AgentState], list[Send]]:
    """Filter to relevant postings and fan out batches via LangGraph Send."""

    def route_to_batches(state: AgentState) -> list[Send]:
        postings = state.get("postings", [])
        plan = state.get("plan")
        target_role = state["request"].role
        title_variants = plan.title_variants if plan else [target_role]

        relevant_postings = filter_relevant_postings(postings, title_variants)
        batches, _ = make_batches(relevant_postings, max_postings=max_postings)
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


_LLM_SUBCHUNK_SIZE = 10


def _rotated_keys(keys: Sequence[SecretStr], offset: int) -> list[SecretStr]:
    if not keys:
        return []
    shift = offset % len(keys)
    return [*keys[shift:], *keys[:shift]]


def _invoke_chunk(
    chunk: list[Posting],
    *,
    target_role: str,
    title_variants: list[str],
    extraction_model: BaseChatModel,
    fallback_model: BaseChatModel | None,
    extra_api_keys: Sequence[SecretStr] = (),
    on_wait: Callable[[dict[str, Any]], None] | None = None,
    on_recovered: Callable[[dict[str, Any]], None] | None = None,
) -> list[PostingExtraction]:
    messages = build_extraction_messages(
        target_role=target_role,
        title_variants=title_variants,
        postings=chunk,
    )

    return invoke_structured_with_fallback(
        (extraction_model, fallback_model),
        BatchExtractionResult,
        messages,
        extra_api_keys=extra_api_keys,
        max_wait_cycles=4,
        max_sleep_seconds=30.0,
        on_wait=on_wait,
        on_recovered=on_recovered,
        node_name="analyse_batch",
    ).extractions


def _drain_queues(
    wait_queue: queue.SimpleQueue[dict[str, Any]],
    recover_queue: queue.SimpleQueue[dict[str, Any]],
) -> None:
    while not wait_queue.empty():
        try:
            notice = wait_queue.get_nowait()
        except queue.Empty:
            break
        _emit_rate_limit_to_ui(
            wait_seconds=float(notice.get("wait_seconds", 0.0)),
            cycle=int(notice.get("cycle", 0)),
            max_cycles=int(notice.get("max_cycles", 4)),
            error_text=str(notice.get("error", "rate limit exceeded")),
            node_name=str(notice.get("node", "analyse_batch")),
        )
    while not recover_queue.empty():
        try:
            rec = recover_queue.get_nowait()
        except queue.Empty:
            break
        _emit_rate_limit_recovered_to_ui(
            attempts=int(rec.get("attempts", 1)),
            max_cycles=int(rec.get("max_cycles", 4)),
            model_name=str(rec.get("model_name", "Groq")),
            node_name=str(rec.get("node", "analyse_batch")),
        )


def _emit_chunk_status(batch_index: int, done_postings: int, total_postings: int) -> None:
    try:
        from langgraph.config import get_stream_writer

        writer = get_stream_writer()
        writer(
            {
                "type": "status.text",
                "data": {
                    "text": (
                        f"Analysing batch {batch_index + 1}: "
                        f"{done_postings}/{total_postings} postings"
                    ),
                    "node": "analyse_batch",
                },
            }
        )
    except Exception:
        pass


def make_analyse_batch_node(
    *,
    extraction_model: BaseChatModel | None = None,
    fallback_model: BaseChatModel | None = None,
    groq_api_keys: Sequence[SecretStr] = (),
    max_concurrency: int = 4,
    subchunk_size: int = _LLM_SUBCHUNK_SIZE,
    chunk_workers: int | None = None,
    batch_timeout_seconds: float = 420.0,
) -> Callable[[BatchTaskInput], dict[str, Any]]:
    """Build the parallel analyse_batch worker with bounded concurrency and failure isolation."""
    semaphore = threading.Semaphore(max_concurrency)
    key_list = list(groq_api_keys)
    effective_workers = (
        chunk_workers
        if chunk_workers is not None
        else min(4, max(2, len(key_list) * 2 if key_list else 2))
    )

    def analyse_batch(task: BatchTaskInput) -> dict[str, Any]:
        idx = task["batch_index"]
        postings = task["postings"]
        if not postings:
            return {"batch_results": [BatchAnalysis(batch_index=idx, extractions=[])]}

        if extraction_model is None:
            extractions = _deterministic_extract_batch(postings, task["title_variants"])
            return {"batch_results": [BatchAnalysis(batch_index=idx, extractions=extractions)]}

        chunks = [
            postings[start : start + subchunk_size]
            for start in range(0, len(postings), subchunk_size)
        ]
        all_extractions: list[PostingExtraction] = []
        total_postings = len(postings)
        done_postings = 0
        deadline = time.monotonic() + batch_timeout_seconds

        with semaphore:
            if len(chunks) == 1:
                try:
                    all_extractions.extend(
                        _invoke_chunk(
                            chunks[0],
                            target_role=task["target_role"],
                            title_variants=task["title_variants"],
                            extraction_model=extraction_model,
                            fallback_model=fallback_model,
                            extra_api_keys=_rotated_keys(key_list, idx),
                        )
                    )
                    return {
                        "batch_results": [
                            BatchAnalysis(batch_index=idx, extractions=all_extractions)
                        ]
                    }
                except Exception as exc:
                    return {
                        "batch_results": [
                            BatchAnalysis(
                                batch_index=idx,
                                extractions=all_extractions,
                                failed=True,
                                error=str(exc),
                            )
                        ]
                    }

            workers = max(1, min(effective_workers, len(chunks)))
            executor = ThreadPoolExecutor(max_workers=workers)
            chunk_iter = iter(enumerate(chunks))
            pending: dict[Future[list[PostingExtraction]], int] = {}
            wait_queue: queue.SimpleQueue[dict[str, Any]] = queue.SimpleQueue()
            recover_queue: queue.SimpleQueue[dict[str, Any]] = queue.SimpleQueue()
            timed_out = False
            failed_exc: Exception | None = None

            try:
                for _ in range(workers):
                    nxt_pair = next(chunk_iter, None)
                    if nxt_pair is None:
                        break
                    c_idx, nxt = nxt_pair
                    fut = executor.submit(
                        _invoke_chunk,
                        nxt,
                        target_role=task["target_role"],
                        title_variants=task["title_variants"],
                        extraction_model=extraction_model,
                        fallback_model=fallback_model,
                        extra_api_keys=_rotated_keys(key_list, idx + c_idx),
                        on_wait=wait_queue.put,
                        on_recovered=recover_queue.put,
                    )
                    pending[fut] = len(nxt)

                while pending:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        timed_out = True
                        break

                    done_set, _ = wait(
                        pending.keys(),
                        timeout=min(0.25, remaining),
                        return_when=FIRST_COMPLETED,
                    )
                    _drain_queues(wait_queue, recover_queue)
                    if not done_set:
                        if time.monotonic() >= deadline:
                            timed_out = True
                            break
                        continue

                    for fut in done_set:
                        chunk_len = pending.pop(fut)
                        try:
                            all_extractions.extend(fut.result())
                            done_postings += chunk_len
                            _emit_chunk_status(idx, done_postings, total_postings)
                        except Exception as exc:
                            failed_exc = exc
                            break

                        if time.monotonic() >= deadline:
                            timed_out = True
                            break

                        nxt_pair = next(chunk_iter, None)
                        if nxt_pair is not None:
                            c_idx, nxt = nxt_pair
                            new_fut = executor.submit(
                                _invoke_chunk,
                                nxt,
                                target_role=task["target_role"],
                                title_variants=task["title_variants"],
                                extraction_model=extraction_model,
                                fallback_model=fallback_model,
                                extra_api_keys=_rotated_keys(key_list, idx + c_idx),
                                on_wait=wait_queue.put,
                                on_recovered=recover_queue.put,
                            )
                            pending[new_fut] = len(nxt)

                    if failed_exc is not None or timed_out:
                        break
            finally:
                _drain_queues(wait_queue, recover_queue)
                for f in pending:
                    f.cancel()
                executor.shutdown(wait=False, cancel_futures=True)

            if failed_exc is not None:
                return {
                    "batch_results": [
                        BatchAnalysis(
                            batch_index=idx,
                            extractions=all_extractions,
                            failed=True,
                            error=str(failed_exc),
                        )
                    ]
                }

            if timed_out:
                return {
                    "batch_results": [
                        BatchAnalysis(
                            batch_index=idx,
                            extractions=all_extractions,
                            failed=True,
                            error=(
                                f"Batch {idx} LLM extraction budget ({batch_timeout_seconds:.0f}s) "
                                "reached; remaining postings analysed deterministically."
                            ),
                        )
                    ]
                }

            return {"batch_results": [BatchAnalysis(batch_index=idx, extractions=all_extractions)]}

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

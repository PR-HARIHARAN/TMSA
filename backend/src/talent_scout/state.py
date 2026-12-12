"""Typed LangGraph state schema, I/O schemas, and reducers."""

from __future__ import annotations

import operator
from typing import Annotated, Any, NotRequired, TypedDict

from pydantic import BaseModel, Field

from talent_scout.models.analysis import BatchAnalysis, MarketStats
from talent_scout.models.brief import MarketBrief
from talent_scout.models.posting import FetchEvent, Posting
from talent_scout.models.request import HiringRequest, RequestAssessment, SearchPlan


def merge_postings(
    existing: list[Posting] | None,
    incoming: list[Posting] | None,
) -> list[Posting]:
    """Merge postings while deduplicating by Adzuna ID and content fingerprint."""
    merged: list[Posting] = []
    seen_ids: set[str] = set()
    seen_fingerprints: set[str] = set()

    for posting in [*(existing or []), *(incoming or [])]:
        if posting.id in seen_ids:
            continue
        if posting.fingerprint and posting.fingerprint in seen_fingerprints:
            continue
        seen_ids.add(posting.id)
        if posting.fingerprint:
            seen_fingerprints.add(posting.fingerprint)
        merged.append(posting)

    return merged


class RunMeta(BaseModel):
    """Per-run operational telemetry."""

    run_id: str = ""
    thread_id: str = ""
    node_timings_ms: dict[str, float] = Field(default_factory=dict)
    api_calls: int = 0
    tokens_used: int = 0


class AgentInput(TypedDict, total=False):
    """Public graph input schema."""

    request: HiringRequest
    message: str
    chat_options: dict[str, Any]


class AgentOutput(TypedDict):
    """Public graph output schema."""

    brief: MarketBrief | None
    chat_reply: NotRequired[str | None]
    warnings: list[str]
    run_meta: RunMeta


class AgentState(TypedDict):
    """Full internal state carried across LangGraph super-steps."""

    request: HiringRequest
    message: NotRequired[str | None]
    chat_options: NotRequired[dict[str, Any] | None]
    chat_reply: NotRequired[str | None]
    chat_tool_call: NotRequired[dict[str, Any] | None]
    should_run_scout: NotRequired[bool]
    assessment: RequestAssessment | None
    questions: Annotated[list[str], operator.add]
    answers: Annotated[list[str], operator.add]
    clarify_rounds: int
    assumptions: Annotated[list[str], operator.add]
    plan: SearchPlan | None
    postings: Annotated[list[Posting], merge_postings]
    retries_used: int
    fetch_log: Annotated[list[FetchEvent], operator.add]
    insufficient: bool
    batch_results: Annotated[list[BatchAnalysis], operator.add]
    stats: MarketStats | None
    brief: MarketBrief | None
    validation_errors: list[str]
    brief_attempts: int
    warnings: Annotated[list[str], operator.add]
    run_meta: RunMeta

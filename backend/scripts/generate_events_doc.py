"""Generate docs/EVENTS.md from the StreamEvent Pydantic discriminated union."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from talent_scout.api.events import (
    ArtifactUpdatedData,
    ArtifactUpdatedEvent,
    BatchProgressData,
    BatchProgressEvent,
    BriefReadyData,
    BriefReadyEvent,
    ErrorData,
    ErrorEvent,
    InterruptRequestedData,
    InterruptRequestedEvent,
    InterruptResolvedData,
    InterruptResolvedEvent,
    MessageCompletedData,
    MessageCompletedEvent,
    MessageDeltaData,
    MessageDeltaEvent,
    MessageStartedData,
    MessageStartedEvent,
    RunCompletedData,
    RunCompletedEvent,
    RunStatusData,
    RunStatusEvent,
    SearchBroadenedData,
    SearchBroadenedEvent,
    StatusTextData,
    StatusTextEvent,
    StepCompletedData,
    StepCompletedEvent,
    StepStartedData,
    StepStartedEvent,
    ToolCallCompletedData,
    ToolCallCompletedEvent,
    ToolCallFailedData,
    ToolCallFailedEvent,
    ToolCallProgressData,
    ToolCallProgressEvent,
    ToolCallStartedData,
    ToolCallStartedEvent,
    UsageData,
    UsageEvent,
    WarningData,
    WarningEvent,
    export_events_json_schema,
)

_TS = datetime(2026, 12, 12, 10, 15, 3, 412000, tzinfo=UTC)
_RUN = "11111111-1111-1111-1111-111111111111"


def _examples() -> list[Any]:
    return [
        RunStatusEvent(seq=1, run_id=_RUN, ts=_TS, data=RunStatusData(status="running")),
        StepStartedEvent(
            seq=2,
            run_id=_RUN,
            ts=_TS,
            data=StepStartedData(node="plan_search", label="Planning search", index=3),
        ),
        StepCompletedEvent(
            seq=3,
            run_id=_RUN,
            ts=_TS,
            data=StepCompletedData(
                node="plan_search",
                label="Planning search",
                index=3,
                summary="Country=in, 2 title variants",
                duration_ms=42.5,
            ),
        ),
        StatusTextEvent(
            seq=4,
            run_id=_RUN,
            ts=_TS,
            data=StatusTextData(
                text="Searching 'Data Analyst' in Bangalore, page 1 of 4",
                node="fetch_postings",
            ),
        ),
        MessageStartedEvent(
            seq=5,
            run_id=_RUN,
            ts=_TS,
            data=MessageStartedData(message_id="msg-1", channel="assistant"),
        ),
        MessageDeltaEvent(
            seq=6,
            run_id=_RUN,
            ts=_TS,
            data=MessageDeltaData(message_id="msg-1", channel="assistant", delta="Analysed 99 "),
        ),
        MessageCompletedEvent(
            seq=7,
            run_id=_RUN,
            ts=_TS,
            data=MessageCompletedData(
                message_id="msg-1",
                channel="assistant",
                text="Analysed 99 postings for Data Analyst in Bangalore.",
            ),
        ),
        ToolCallStartedEvent(
            seq=8,
            run_id=_RUN,
            ts=_TS,
            data=ToolCallStartedData(
                tool_call_id="tc-1",
                name="search_jobs",
                label="Adzuna Job Search",
                args={"what": "Data Analyst", "where": "Bangalore", "country": "in", "page": 1},
                node="fetch_postings",
            ),
        ),
        ToolCallProgressEvent(
            seq=9,
            run_id=_RUN,
            ts=_TS,
            data=ToolCallProgressData(
                tool_call_id="tc-1",
                kind="rate_limit_wait",
                detail={"wait_seconds": 0.8},
            ),
        ),
        ToolCallCompletedEvent(
            seq=10,
            run_id=_RUN,
            ts=_TS,
            data=ToolCallCompletedData(
                tool_call_id="tc-1",
                duration_ms=640.2,
                attempts=2,
                result_summary={"returned": 50, "total_count": 310},
                artifact_ref="/api/runs/11111111-1111-1111-1111-111111111111/postings",
            ),
        ),
        ToolCallFailedEvent(
            seq=11,
            run_id=_RUN,
            ts=_TS,
            data=ToolCallFailedData(
                tool_call_id="tc-2",
                error_code="adzuna_timeout",
                message="Upstream request timed out after retries.",
                retryable=True,
                attempts=3,
            ),
        ),
        BatchProgressEvent(
            seq=12,
            run_id=_RUN,
            ts=_TS,
            data=BatchProgressData(
                stage="analyse_batch",
                done=2,
                total=3,
                failed=0,
                item_label="Batch 2 of 3",
            ),
        ),
        SearchBroadenedEvent(
            seq=13,
            run_id=_RUN,
            ts=_TS,
            data=SearchBroadenedData(
                retry_number=1,
                change="Added broader title variants and widened max_days_old to 60.",
            ),
        ),
        InterruptRequestedEvent(
            seq=14,
            run_id=_RUN,
            ts=_TS,
            data=InterruptRequestedData(
                interrupt_id="int-1",
                kind="clarify",
                questions=["Which city in Texas should we target?"],
                response_schema={"type": "object", "properties": {"answers": {"type": "array"}}},
            ),
        ),
        InterruptResolvedEvent(
            seq=15,
            run_id=_RUN,
            ts=_TS,
            data=InterruptResolvedData(interrupt_id="int-1"),
        ),
        ArtifactUpdatedEvent(
            seq=16,
            run_id=_RUN,
            ts=_TS,
            data=ArtifactUpdatedData(
                artifact="stats",
                version=1,
                data={"total_fetched": 99, "total_relevant": 73},
            ),
        ),
        BriefReadyEvent(
            seq=17,
            run_id=_RUN,
            ts=_TS,
            data=BriefReadyData(
                brief_url="/api/runs/11111111-1111-1111-1111-111111111111/brief?format=json",
                summary="Strong demand in Bangalore with 73 relevant openings.",
            ),
        ),
        WarningEvent(
            seq=18,
            run_id=_RUN,
            ts=_TS,
            data=WarningData(
                code="batch_partial_failure",
                message="1 of 3 batches failed; fell back to deterministic extraction.",
                node="merge_analysis",
            ),
        ),
        ErrorEvent(
            seq=19,
            run_id=_RUN,
            ts=_TS,
            data=ErrorData(
                code="upstream_unavailable",
                user_message="Job search API temporarily unavailable.",
                retryable=True,
            ),
        ),
        UsageEvent(
            seq=20,
            run_id=_RUN,
            ts=_TS,
            data=UsageData(tokens_in=1250, tokens_out=420, api_calls=3),
        ),
        RunCompletedEvent(
            seq=21,
            run_id=_RUN,
            ts=_TS,
            data=RunCompletedData(status="completed", duration_ms=4120.5),
        ),
    ]


_DEFAULT_EVENTS_DOC = Path(__file__).resolve().parents[2] / "docs" / "EVENTS.md"


def generate_events_markdown(out_path: Path = _DEFAULT_EVENTS_DOC) -> Path:
    """Write docs/EVENTS.md from the StreamEvent Pydantic schema and examples."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    schema = export_events_json_schema()

    lines: list[str] = [
        "# SSE Event Contract (`StreamEvent`)",
        "",
        "Generated from `talent_scout.api.events.StreamEvent`.",
        "",
        "## Transport",
        "- `Content-Type: text/event-stream` "
        "(`Cache-Control: no-cache`, `X-Accel-Buffering: no`, `retry: 3000`)",
        "- SSE framing: `id: <seq>`, `event: <type>`, `data: <json>`",
        "- Reconnect via `Last-Event-ID` header or `?after_seq=<seq>`",
        "- Max `data` size: `16384` bytes (larger payloads truncated with summary reference)",
        "",
        "## Event Examples",
        "",
    ]
    for ev in _examples():
        payload = ev.model_dump(mode="json")
        lines.extend(
            [
                f"### `{ev.type}`",
                "```json",
                json.dumps(payload, indent=2),
                "```",
                "",
            ]
        )

    lines.extend(
        [
            "## JSON Schema (`StreamEvent`)",
            "```json",
            json.dumps(schema, indent=2),
            "```",
            "",
        ]
    )
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


if __name__ == "__main__":
    p = generate_events_markdown()
    print(f"Generated {p}")

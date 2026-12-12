"""Pydantic discriminated-union event contract for live SSE streaming and replay."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, TypeAdapter

MAX_EVENT_DATA_BYTES = 16_384

# --- Payload models ---


class RunStatusData(BaseModel):
    status: Literal[
        "queued",
        "running",
        "awaiting_input",
        "completed",
        "failed",
        "cancelled",
        "interrupted",
    ]
    reason: str | None = None


class StepStartedData(BaseModel):
    node: str
    label: str
    index: int


class StepCompletedData(BaseModel):
    node: str
    label: str
    index: int
    summary: str | None = None
    duration_ms: float | None = None


class StatusTextData(BaseModel):
    text: str
    node: str


class MessageStartedData(BaseModel):
    message_id: str
    channel: str = "assistant"


class MessageDeltaData(BaseModel):
    message_id: str
    channel: str = "assistant"
    delta: str


class MessageCompletedData(BaseModel):
    message_id: str
    channel: str = "assistant"
    text: str


class ToolCallStartedData(BaseModel):
    tool_call_id: str
    name: str
    label: str
    args: dict[str, Any] = Field(default_factory=dict)
    node: str


class ToolCallProgressData(BaseModel):
    tool_call_id: str
    kind: Literal["page_fetched", "retry", "rate_limit_wait", "cache_hit", "circuit_open"]
    detail: dict[str, Any] = Field(default_factory=dict)


class ToolCallCompletedData(BaseModel):
    tool_call_id: str
    duration_ms: float
    attempts: int
    result_summary: dict[str, Any] = Field(default_factory=dict)
    artifact_ref: str | None = None


class ToolCallFailedData(BaseModel):
    tool_call_id: str
    error_code: str
    message: str
    retryable: bool
    attempts: int


class BatchProgressData(BaseModel):
    stage: str
    done: int
    total: int
    failed: int = 0
    item_label: str | None = None


class SearchBroadenedData(BaseModel):
    retry_number: int
    change: str


class InterruptRequestedData(BaseModel):
    interrupt_id: str
    kind: Literal["clarify", "approve_plan"]
    questions: list[str] = Field(default_factory=list)
    plan: dict[str, Any] | None = None
    response_schema: dict[str, Any] = Field(default_factory=dict)


class InterruptResolvedData(BaseModel):
    interrupt_id: str


class ArtifactUpdatedData(BaseModel):
    artifact: Literal["stats", "brief", "plan"]
    version: int = 1
    data: dict[str, Any] = Field(default_factory=dict)


class BriefReadyData(BaseModel):
    brief_url: str
    summary: str


class WarningData(BaseModel):
    code: str
    message: str
    node: str


class ErrorData(BaseModel):
    code: str
    user_message: str
    retryable: bool = False


class UsageData(BaseModel):
    tokens_in: int = 0
    tokens_out: int = 0
    api_calls: int = 0
    cost_estimate: float | None = None


class RunCompletedData(BaseModel):
    status: Literal["completed", "failed", "cancelled"]
    duration_ms: float


# --- Event Envelope Discriminated Union ---


class _BaseEvent(BaseModel):
    seq: int
    run_id: str
    ts: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RunStatusEvent(_BaseEvent):
    type: Literal["run.status"] = "run.status"
    data: RunStatusData


class StepStartedEvent(_BaseEvent):
    type: Literal["step.started"] = "step.started"
    data: StepStartedData


class StepCompletedEvent(_BaseEvent):
    type: Literal["step.completed"] = "step.completed"
    data: StepCompletedData


class StatusTextEvent(_BaseEvent):
    type: Literal["status.text"] = "status.text"
    data: StatusTextData


class MessageStartedEvent(_BaseEvent):
    type: Literal["message.started"] = "message.started"
    data: MessageStartedData


class MessageDeltaEvent(_BaseEvent):
    type: Literal["message.delta"] = "message.delta"
    data: MessageDeltaData


class MessageCompletedEvent(_BaseEvent):
    type: Literal["message.completed"] = "message.completed"
    data: MessageCompletedData


class ToolCallStartedEvent(_BaseEvent):
    type: Literal["tool.call.started"] = "tool.call.started"
    data: ToolCallStartedData


class ToolCallProgressEvent(_BaseEvent):
    type: Literal["tool.call.progress"] = "tool.call.progress"
    data: ToolCallProgressData


class ToolCallCompletedEvent(_BaseEvent):
    type: Literal["tool.call.completed"] = "tool.call.completed"
    data: ToolCallCompletedData


class ToolCallFailedEvent(_BaseEvent):
    type: Literal["tool.call.failed"] = "tool.call.failed"
    data: ToolCallFailedData


class BatchProgressEvent(_BaseEvent):
    type: Literal["batch.progress"] = "batch.progress"
    data: BatchProgressData


class SearchBroadenedEvent(_BaseEvent):
    type: Literal["search.broadened"] = "search.broadened"
    data: SearchBroadenedData


class InterruptRequestedEvent(_BaseEvent):
    type: Literal["interrupt.requested"] = "interrupt.requested"
    data: InterruptRequestedData


class InterruptResolvedEvent(_BaseEvent):
    type: Literal["interrupt.resolved"] = "interrupt.resolved"
    data: InterruptResolvedData


class ArtifactUpdatedEvent(_BaseEvent):
    type: Literal["artifact.updated"] = "artifact.updated"
    data: ArtifactUpdatedData


class BriefReadyEvent(_BaseEvent):
    type: Literal["brief.ready"] = "brief.ready"
    data: BriefReadyData


class WarningEvent(_BaseEvent):
    type: Literal["warning"] = "warning"
    data: WarningData


class ErrorEvent(_BaseEvent):
    type: Literal["error"] = "error"
    data: ErrorData


class UsageEvent(_BaseEvent):
    type: Literal["usage"] = "usage"
    data: UsageData


class RunCompletedEvent(_BaseEvent):
    type: Literal["run.completed"] = "run.completed"
    data: RunCompletedData


StreamEvent = Annotated[
    RunStatusEvent
    | StepStartedEvent
    | StepCompletedEvent
    | StatusTextEvent
    | MessageStartedEvent
    | MessageDeltaEvent
    | MessageCompletedEvent
    | ToolCallStartedEvent
    | ToolCallProgressEvent
    | ToolCallCompletedEvent
    | ToolCallFailedEvent
    | BatchProgressEvent
    | SearchBroadenedEvent
    | InterruptRequestedEvent
    | InterruptResolvedEvent
    | ArtifactUpdatedEvent
    | BriefReadyEvent
    | WarningEvent
    | ErrorEvent
    | UsageEvent
    | RunCompletedEvent,
    Field(discriminator="type"),
]

STREAM_EVENT_ADAPTER: TypeAdapter[StreamEvent] = TypeAdapter(StreamEvent)

NON_ESSENTIAL_EVENT_TYPES: frozenset[str] = frozenset(
    {"status.text", "tool.call.progress", "batch.progress"}
)
IMMEDIATE_FLUSH_EVENT_TYPES: frozenset[str] = frozenset({"interrupt.requested", "run.completed"})
TERMINAL_EVENT_TYPES: frozenset[str] = frozenset({"run.completed"})


def cap_event_data(
    data: dict[str, Any], *, max_bytes: int = MAX_EVENT_DATA_BYTES
) -> dict[str, Any]:
    """Ensure serialized event `data` stays within the 16 KB cap."""
    encoded = json.dumps(data, default=str).encode("utf-8")
    if len(encoded) <= max_bytes:
        return data

    # Truncate largest string/list fields gracefully while preserving structure
    capped: dict[str, Any] = {}
    for k, v in data.items():
        if isinstance(v, str) and len(v) > 512:
            capped[k] = v[:512] + f"... [truncated {len(v) - 512} chars]"
        elif isinstance(v, list) and len(v) > 5:
            capped[k] = [*v[:5], f"... ({len(v) - 5} more items)"]
        elif isinstance(v, dict) and len(json.dumps(v, default=str)) > 2048:
            capped[k] = {"_truncated": True, "original_keys": list(v.keys())[:20]}
        else:
            capped[k] = v
    capped["_truncated_bytes"] = len(encoded)
    return capped


def export_events_json_schema() -> dict[str, Any]:
    """Return the JSON Schema for the StreamEvent discriminated union."""
    return STREAM_EVENT_ADAPTER.json_schema()

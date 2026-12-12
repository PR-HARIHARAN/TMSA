"""SSE live-streaming and replay route helpers."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import Request
from fastapi.responses import StreamingResponse

from talent_scout.api.event_bus import EventBusProtocol, PostgresEventStore
from talent_scout.api.events import StreamEvent


def format_sse_frame(
    *,
    seq: int,
    run_id: str,
    event_type: str,
    data: dict[str, Any],
    ts: datetime | None = None,
) -> str:
    """Format a single SSE frame with id, event, and JSON envelope data."""
    envelope = {
        "seq": seq,
        "run_id": run_id,
        "ts": (ts or datetime.now(UTC)).isoformat(),
        "type": event_type,
        "data": data,
    }
    return f"id: {seq}\nevent: {event_type}\ndata: {json.dumps(envelope, default=str)}\n\n"


def _is_stream_closing_event(event_type: str, data: dict[str, Any]) -> bool:
    if event_type == "run.completed":
        return True
    return event_type == "run.status" and data.get("status") in {
        "awaiting_input",
        "completed",
        "failed",
        "cancelled",
        "interrupted",
    }


def resolve_after_seq(request: Request, after_seq: int | None) -> int:
    """Resolve starting sequence from ?after_seq= or Last-Event-ID header."""
    if after_seq is not None and after_seq >= 0:
        return after_seq
    last_id = request.headers.get("Last-Event-ID", "").strip()
    if last_id.isdigit():
        return int(last_id)
    return 0


def build_sse_response(
    *,
    request: Request,
    run_id: UUID,
    user_id: UUID,
    run_status: str,
    after_seq: int,
    bus: EventBusProtocol,
    event_store: PostgresEventStore,
    heartbeat_interval_s: float = 15.0,
) -> StreamingResponse:
    """Create a gap-free, duplicate-free SSE StreamingResponse (subscribe -> replay -> tail)."""
    run_id_str = str(run_id)

    async def _stream_generator() -> AsyncIterator[str]:
        queue: asyncio.Queue[StreamEvent] = bus.subscribe(run_id_str)
        last_sent_seq = after_seq
        closed_by_replay = False
        try:
            yield "retry: 3000\n\n"

            # Replay persisted events first (paginated in batches of 500)
            while True:
                replayed = await event_store.fetch_events(
                    run_id=run_id,
                    user_id=user_id,
                    after_seq=last_sent_seq,
                    limit=500,
                )
                if not replayed:
                    break
                for row in replayed:
                    seq = int(row["seq"])
                    if seq <= last_sent_seq:
                        continue
                    last_sent_seq = seq
                    ev_type = str(row["type"])
                    ev_data = dict(row["data"]) if isinstance(row["data"], dict) else {}
                    yield format_sse_frame(
                        seq=seq,
                        run_id=run_id_str,
                        event_type=ev_type,
                        data=ev_data,
                        ts=row.get("created_at"),
                    )
                    if _is_stream_closing_event(ev_type, ev_data):
                        closed_by_replay = True
                if len(replayed) < 500:
                    break

            if closed_by_replay or run_status in {
                "awaiting_input",
                "completed",
                "failed",
                "cancelled",
                "interrupted",
            }:
                return

            # Tail live events from subscriber queue, skipping any already replayed
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=heartbeat_interval_s)
                except TimeoutError:
                    if await request.is_disconnected():
                        break
                    yield ": heartbeat\n\n"
                    continue

                if ev.seq <= last_sent_seq:
                    continue
                last_sent_seq = ev.seq
                ev_data = ev.data.model_dump(mode="json")
                yield format_sse_frame(
                    seq=ev.seq,
                    run_id=run_id_str,
                    event_type=ev.type,
                    data=ev_data,
                    ts=ev.ts,
                )
                if _is_stream_closing_event(ev.type, ev_data):
                    break
        finally:
            bus.unsubscribe(run_id_str, queue)

    return StreamingResponse(
        _stream_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Content-Encoding": "identity",
            "Connection": "keep-alive",
        },
    )

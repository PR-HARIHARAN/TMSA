"""Async event bus, batched DB persistence buffer, and contextvar-bound EventEmitter."""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import json
from collections import defaultdict
from collections.abc import Callable
from typing import Any, Protocol
from uuid import UUID

from talent_scout.api.events import (
    IMMEDIATE_FLUSH_EVENT_TYPES,
    NON_ESSENTIAL_EVENT_TYPES,
    STREAM_EVENT_ADAPTER,
    StreamEvent,
    cap_event_data,
)
from talent_scout.logging import get_logger

_CURRENT_EMITTER: contextvars.ContextVar[EventEmitter | None] = contextvars.ContextVar(
    "current_run_emitter", default=None
)


def get_current_emitter() -> EventEmitter | None:
    """Return the EventEmitter bound to the current async execution context."""
    return _CURRENT_EMITTER.get()


def bind_emitter(emitter: EventEmitter | None) -> contextvars.Token[EventEmitter | None]:
    """Bind an EventEmitter into the current contextvar."""
    return _CURRENT_EMITTER.set(emitter)


class EventBusProtocol(Protocol):
    """Interface for live event fan-out (in-process now; LISTEN/NOTIFY or Redis later)."""

    def subscribe(self, run_id: str) -> asyncio.Queue[StreamEvent]: ...
    def unsubscribe(self, run_id: str, queue: asyncio.Queue[StreamEvent]) -> None: ...
    def publish(self, event: StreamEvent) -> None: ...


class InProcessEventBus:
    """In-process pub/sub broadcaster with bounded per-subscriber queues and backpressure."""

    def __init__(self, *, max_queue_size: int = 128) -> None:
        self.max_queue_size = max_queue_size
        self._subscribers: dict[str, set[asyncio.Queue[StreamEvent]]] = defaultdict(set)
        self.dropped_non_essential = 0

    def subscribe(self, run_id: str) -> asyncio.Queue[StreamEvent]:
        queue: asyncio.Queue[StreamEvent] = asyncio.Queue(maxsize=self.max_queue_size)
        self._subscribers[run_id].add(queue)
        return queue

    def unsubscribe(self, run_id: str, queue: asyncio.Queue[StreamEvent]) -> None:
        subs = self._subscribers.get(run_id)
        if subs is not None:
            subs.discard(queue)
            if not subs:
                self._subscribers.pop(run_id, None)

    def publish(self, event: StreamEvent) -> None:
        subs = list(self._subscribers.get(event.run_id, ()))
        for queue in subs:
            self._enqueue_with_backpressure(queue, event)

    def _enqueue_with_backpressure(
        self,
        queue: asyncio.Queue[StreamEvent],
        event: StreamEvent,
    ) -> None:
        if not queue.full():
            queue.put_nowait(event)
            return

        # Slow subscriber handling:
        # 1. Drop non-essential progress events immediately
        if event.type in NON_ESSENTIAL_EVENT_TYPES:
            self.dropped_non_essential += 1
            return

        # 2. Coalesce consecutive message.delta or evict oldest non-essential/delta item
        internal = getattr(queue, "_queue", None)
        if internal is not None:
            if event.type == "message.delta":
                for idx in range(len(internal) - 1, -1, -1):
                    queued_ev = internal[idx]
                    if (
                        queued_ev.type == "message.delta"
                        and queued_ev.data.message_id == event.data.message_id
                        and queued_ev.data.channel == event.data.channel
                    ):
                        merged_delta = queued_ev.data.delta + event.data.delta
                        internal[idx] = event.model_copy(
                            update={"data": event.data.model_copy(update={"delta": merged_delta})}
                        )
                        return

            # Evict oldest non-essential or delta event so state-changing events never drop
            for idx, queued_ev in enumerate(internal):
                if queued_ev.type in NON_ESSENTIAL_EVENT_TYPES or queued_ev.type == "message.delta":
                    del internal[idx]
                    self.dropped_non_essential += 1
                    queue.put_nowait(event)
                    return

            # Last resort: drop oldest item to guarantee latest state-changing event arrives
            internal.popleft()
            queue.put_nowait(event)


class EventStoreProtocol(Protocol):
    """Persistence sink used by EventWriteBuffer."""

    async def insert_events_batch(self, rows: list[tuple[UUID, UUID, int, str, str]]) -> None: ...


class PostgresEventStore:
    """Batched executemany persistence into run_events."""

    def __init__(self, pool: Any) -> None:
        self._pool = pool

    async def insert_events_batch(self, rows: list[tuple[UUID, UUID, int, str, str]]) -> None:
        if not rows:
            return
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.executemany(
                """
                    INSERT INTO run_events (run_id, user_id, seq, type, data)
                    VALUES (%s, %s, %s, %s, %s::jsonb)
                    ON CONFLICT (run_id, seq) DO NOTHING
                    """,
                rows,
            )

    async def get_max_seq(self, run_id: UUID) -> int:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT COALESCE(MAX(seq), 0)::bigint AS max_seq FROM run_events WHERE run_id = %s",
                (run_id,),
            )
            row = await cur.fetchone()
            return int(row["max_seq"]) if row else 0

    async def fetch_events(
        self,
        *,
        run_id: UUID,
        user_id: UUID,
        after_seq: int = 0,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        bounded = min(max(limit, 1), 1000)
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT seq, run_id, type, data, created_at
                FROM run_events
                WHERE run_id = %s AND user_id = %s AND seq > %s
                ORDER BY seq ASC
                LIMIT %s
                """,
                (run_id, user_id, after_seq, bounded),
            )
            rows = await cur.fetchall()
            return [dict(r) for r in rows]


def _coalesce_events_for_db(events: list[StreamEvent]) -> list[StreamEvent]:
    """Coalesce adjacent message.delta events so individual token rows are never stored."""
    coalesced: list[StreamEvent] = []
    for ev in events:
        if (
            ev.type == "message.delta"
            and coalesced
            and coalesced[-1].type == "message.delta"
            and coalesced[-1].data.message_id == ev.data.message_id
            and coalesced[-1].data.channel == ev.data.channel
        ):
            prev = coalesced[-1]
            combined = prev.data.delta + ev.data.delta
            coalesced[-1] = ev.model_copy(
                update={"data": ev.data.model_copy(update={"delta": combined})}
            )
        else:
            coalesced.append(ev)
    return coalesced


class EventWriteBuffer:
    """Buffers events and flushes via executemany every ~200 ms or 50 events."""

    def __init__(
        self,
        *,
        user_id: UUID,
        store: EventStoreProtocol,
        flush_interval_s: float = 0.2,
        max_batch_size: int = 50,
        max_retries: int = 3,
    ) -> None:
        self._user_id = user_id
        self._store = store
        self._flush_interval_s = flush_interval_s
        self._max_batch_size = max_batch_size
        self._max_retries = max_retries
        self._buffer: list[StreamEvent] = []
        self._lock = asyncio.Lock()
        self._timer_task: asyncio.Task[None] | None = None
        self._closed = False
        self._logger = get_logger("talent_scout.api.event_buffer")

    def start(self) -> None:
        if self._timer_task is None:
            self._timer_task = asyncio.create_task(self._periodic_flush())

    async def _periodic_flush(self) -> None:
        while not self._closed:
            await asyncio.sleep(self._flush_interval_s)
            await self.flush()

    async def add(self, event: StreamEvent) -> None:
        should_flush = False
        async with self._lock:
            self._buffer.append(event)
            if (
                len(self._buffer) >= self._max_batch_size
                or event.type in IMMEDIATE_FLUSH_EVENT_TYPES
                or (
                    event.type == "run.status"
                    and event.data.status
                    in {"awaiting_input", "completed", "failed", "cancelled", "interrupted"}
                )
            ):
                should_flush = True
        if should_flush:
            await self.flush()

    async def flush(self) -> None:
        async with self._lock:
            if not self._buffer:
                return
            pending = self._buffer
            self._buffer = []

        coalesced = _coalesce_events_for_db(pending)
        rows = [
            (
                UUID(ev.run_id),
                self._user_id,
                ev.seq,
                str(ev.type),
                json.dumps(ev.data.model_dump(mode="json")),
            )
            for ev in coalesced
        ]

        last_exc: Exception | None = None
        for attempt in range(1, self._max_retries + 1):
            try:
                await self._store.insert_events_batch(rows)
                return
            except Exception as exc:
                last_exc = exc
                self._logger.warning(
                    "event_flush_retry",
                    attempt=attempt,
                    batch_size=len(rows),
                    error=str(exc),
                )
                if attempt < self._max_retries:
                    await asyncio.sleep(0.05 * attempt)

        self._logger.error(
            "event_flush_failed",
            batch_size=len(rows),
            error=str(last_exc) if last_exc else "unknown",
        )

    async def close(self) -> None:
        self._closed = True
        if self._timer_task is not None:
            self._timer_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._timer_task
            self._timer_task = None
        await self.flush()


class EventEmitter:
    """Sequenced per-run event emitter pushing to EventBus and EventWriteBuffer."""

    def __init__(
        self,
        *,
        run_id: str,
        bus: EventBusProtocol,
        write_buffer: EventWriteBuffer | None = None,
        initial_seq: int = 0,
        on_emit: Callable[[StreamEvent], None] | None = None,
    ) -> None:
        self.run_id = run_id
        self._bus = bus
        self._write_buffer = write_buffer
        self._seq = initial_seq
        self._seq_lock = asyncio.Lock()
        self._on_emit = on_emit

    async def emit(self, event_type: str, data: dict[str, Any]) -> StreamEvent:
        """Assign monotonic seq, validate against StreamEvent union, publish, and buffer."""
        capped_data = cap_event_data(data)
        async with self._seq_lock:
            self._seq += 1
            seq = self._seq
            event: StreamEvent = STREAM_EVENT_ADAPTER.validate_python(
                {
                    "seq": seq,
                    "run_id": self.run_id,
                    "type": event_type,
                    "data": capped_data,
                }
            )
        self._bus.publish(event)
        if self._on_emit is not None:
            self._on_emit(event)
        if self._write_buffer is not None:
            await self._write_buffer.add(event)
        return event

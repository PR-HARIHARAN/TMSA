"""B2 tests: event contract, 16 KB cap, bounded bus backpressure, write buffer, and SSE replay."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import jwt
import pytest

from talent_scout.api.event_bus import (
    EventEmitter,
    EventWriteBuffer,
    InProcessEventBus,
)
from talent_scout.api.events import (
    MAX_EVENT_DATA_BYTES,
    STREAM_EVENT_ADAPTER,
    cap_event_data,
    export_events_json_schema,
)
from talent_scout.api.main import create_app
from talent_scout.api.runtime import SimulatedRuntime
from talent_scout.config import Settings
from talent_scout.models.request import HiringRequest


def _settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        groq_api_key="gsk_test",  # type: ignore[arg-type]
        adzuna_app_id="id",  # type: ignore[arg-type]
        adzuna_app_key="key",  # type: ignore[arg-type]
        agent_mode="simulated",
        jobs_api_mode="replay",
        supabase_jwt_mode="hs256",
        supabase_jwt_secret="test-secret-key-at-least-32-bytes-long",  # type: ignore[arg-type]
    )


def _token(user_id: str) -> str:
    now = int(time.time())
    return jwt.encode(
        {
            "sub": user_id,
            "aud": "authenticated",
            "role": "authenticated",
            "iat": now,
            "exp": now + 3600,
        },
        "test-secret-key-at-least-32-bytes-long",
        algorithm="HS256",
    )


class _MemoryEventStore:
    def __init__(self, *, fail_times: int = 0) -> None:
        self.fail_times = fail_times
        self.attempts = 0
        self.rows: list[tuple[uuid.UUID, uuid.UUID, int, str, str]] = []

    async def insert_events_batch(
        self, rows: list[tuple[uuid.UUID, uuid.UUID, int, str, str]]
    ) -> None:
        self.attempts += 1
        if self.attempts <= self.fail_times:
            raise RuntimeError("Transient DB blip")
        existing = {(r[0], r[2]) for r in self.rows}
        for row in rows:
            if (row[0], row[2]) not in existing:
                self.rows.append(row)
                existing.add((row[0], row[2]))


class _FakeStreamDB:
    def __init__(self, run_id: uuid.UUID, user_id: uuid.UUID, status: str = "running") -> None:
        self.run_id = run_id
        self.user_id = user_id
        self.status = status
        self.persisted: list[dict[str, Any]] = []
        self.pool: Any = _FakePool(self)

    async def ping(self) -> bool:
        return True

    async def close(self) -> None:
        return None


class _FakeCursor:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    async def fetchone(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    async def fetchall(self) -> list[dict[str, Any]]:
        return self._rows


class _FakeConn:
    def __init__(self, db: _FakeStreamDB) -> None:
        self._db = db

    async def __aenter__(self) -> _FakeConn:
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    async def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _FakeCursor:
        sql_low = sql.lower()
        if "from runs where id =" in sql_low:
            rid, uid = params
            if rid == self._db.run_id and uid == self._db.user_id:
                return _FakeCursor([{"id": rid, "user_id": uid, "status": self._db.status}])
            return _FakeCursor([])
        if "from run_events" in sql_low:
            rid, uid, after_seq, limit = params
            if rid != self._db.run_id or uid != self._db.user_id:
                return _FakeCursor([])
            matched = [r for r in self._db.persisted if int(r["seq"]) > int(after_seq)]
            return _FakeCursor(matched[: int(limit)])
        return _FakeCursor([])


class _FakePool:
    def __init__(self, db: _FakeStreamDB) -> None:
        self._db = db

    def connection(self) -> _FakeConn:
        return _FakeConn(self._db)


def test_event_payload_16kb_cap_and_schema_export() -> None:
    schema = export_events_json_schema()
    assert "$defs" in schema or "oneOf" in schema
    big = {"text": "x" * 25_000, "node": "write_brief"}
    capped = cap_event_data(big, max_bytes=MAX_EVENT_DATA_BYTES)
    assert len(json.dumps(capped)) < MAX_EVENT_DATA_BYTES
    assert capped["_truncated_bytes"] > MAX_EVENT_DATA_BYTES


@pytest.mark.asyncio
async def test_slow_subscriber_isolation_drops_non_essential_but_keeps_critical() -> None:
    bus = InProcessEventBus(max_queue_size=4)
    run_id = str(uuid.uuid4())
    fast_q = bus.subscribe(run_id)
    slow_q = bus.subscribe(run_id)
    emitter = EventEmitter(run_id=run_id, bus=bus)

    # Flood 10 non-essential events + 4 deltas + 1 critical run.completed
    for i in range(10):
        await emitter.emit("status.text", {"text": f"step {i}", "node": "fetch_postings"})
    for c in ["a", "b", "c", "d"]:
        await emitter.emit(
            "message.delta", {"message_id": "m1", "channel": "assistant", "delta": c}
        )
    await emitter.emit("run.completed", {"status": "completed", "duration_ms": 100.0})

    # Fast/slow subscribers must receive the critical terminal event without blocking
    slow_types = []
    while not slow_q.empty():
        slow_types.append(slow_q.get_nowait().type)
    assert "run.completed" in slow_types
    assert bus.dropped_non_essential > 0
    bus.unsubscribe(run_id, fast_q)
    bus.unsubscribe(run_id, slow_q)


@pytest.mark.asyncio
async def test_write_buffer_coalesces_deltas_flushes_immediately_and_retries() -> None:
    uid = uuid.uuid4()
    run_id = str(uuid.uuid4())
    store = _MemoryEventStore(fail_times=1)
    buf = EventWriteBuffer(
        user_id=uid,
        store=store,
        flush_interval_s=5.0,
        max_batch_size=50,
        max_retries=3,
    )
    bus = InProcessEventBus()
    emitter = EventEmitter(run_id=run_id, bus=bus, write_buffer=buf)

    await emitter.emit(
        "message.delta", {"message_id": "m1", "channel": "assistant", "delta": "Hello "}
    )
    await emitter.emit(
        "message.delta", {"message_id": "m1", "channel": "assistant", "delta": "world"}
    )
    # Immediate flush triggered by interrupt.requested
    await emitter.emit(
        "interrupt.requested",
        {
            "interrupt_id": "int-1",
            "kind": "clarify",
            "questions": ["Which city?"],
            "response_schema": {},
        },
    )
    await buf.close()

    # Retried once after transient failure and succeeded; 2 deltas coalesced into 1 row
    assert store.attempts == 2
    assert len(store.rows) == 2
    assert json.loads(store.rows[0][4])["delta"] == "Hello world"
    assert store.rows[1][3] == "interrupt.requested"


@pytest.mark.asyncio
async def test_simulated_runtime_emits_valid_clear_interrupt_and_failure_sequences() -> None:
    bus = InProcessEventBus()
    run_id = str(uuid.uuid4())
    emitter = EventEmitter(run_id=run_id, bus=bus)
    runtime = SimulatedRuntime(step_delay_s=0.0, simulate_batch_failure=True)
    q = bus.subscribe(run_id)

    signals = []
    async for sig in runtime.stream(
        run_id=run_id,
        user_input=HiringRequest(role="Engineer", location="Texas"),
        resume=None,
        emitter=emitter,
    ):
        signals.append(sig)
    assert signals[0].kind == "interrupt"

    async for sig in runtime.stream(
        run_id=run_id,
        user_input=HiringRequest(role="Engineer", location="Texas"),
        resume={
            "interrupt_id": signals[0].interrupt_id,
            "role": "Data Analyst",
            "location": "Austin",
        },
        emitter=emitter,
    ):
        signals.append(sig)
    assert signals[-1].kind == "completed"

    seqs = []
    types = []
    while not q.empty():
        ev = q.get_nowait()
        seqs.append(ev.seq)
        types.append(ev.type)
    assert seqs == list(range(1, len(seqs) + 1))
    assert "interrupt.requested" in types
    assert "interrupt.resolved" in types
    assert "warning" in types
    assert "tool.call.completed" in types
    assert types[-1] == "run.completed"


@pytest.mark.asyncio
async def test_sse_stream_replays_without_gaps_or_duplicates_on_reconnect() -> None:
    uid = uuid.uuid4()
    rid = uuid.uuid4()
    db = _FakeStreamDB(rid, uid, status="running")
    # Pre-persisted events 1..3
    now = datetime.now(UTC)
    db.persisted = [
        {
            "seq": 1,
            "run_id": rid,
            "type": "run.status",
            "data": {"status": "running"},
            "created_at": now,
        },
        {
            "seq": 2,
            "run_id": rid,
            "type": "step.started",
            "data": {"node": "intake_request", "label": "Validating", "index": 1},
            "created_at": now,
        },
        {
            "seq": 3,
            "run_id": rid,
            "type": "step.completed",
            "data": {"node": "intake_request", "label": "Validating", "index": 1},
            "created_at": now,
        },
    ]

    bus = InProcessEventBus()
    emitter = EventEmitter(run_id=str(rid), bus=bus, initial_seq=2)
    app = create_app(
        _settings(),
        db_resources=db,  # type: ignore[arg-type]
        event_bus=bus,
        heartbeat_interval_s=0.1,
        connect_db=False,
    )
    tok = _token(str(uid))

    async def _publish_overlapping_and_finish() -> None:
        await asyncio.sleep(0.05)
        # Emit seq=3 again on bus (overlaps replay) + seq=4 + terminal seq=5
        await emitter.emit(
            "step.completed", {"node": "intake_request", "label": "Validating", "index": 1}
        )
        await emitter.emit("usage", {"tokens_in": 10, "tokens_out": 5, "api_calls": 1})
        await emitter.emit("run.completed", {"status": "completed", "duration_ms": 50.0})

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Reconnect with Last-Event-ID: 1 -> should receive seq 2, 3, 4, 5 (no seq 1, no dup 3!)
        pub_task = asyncio.create_task(_publish_overlapping_and_finish())
        frames: list[dict[str, Any]] = []
        async with client.stream(
            "GET",
            f"/api/runs/{rid}/stream",
            headers={"Authorization": f"Bearer {tok}", "Last-Event-ID": "1"},
        ) as resp:
            assert resp.status_code == 200
            assert resp.headers["x-accel-buffering"] == "no"
            assert resp.headers["cache-control"] == "no-cache"
            async for line in resp.aiter_lines():
                if line.startswith("data: "):
                    obj = json.loads(line[6:])
                    STREAM_EVENT_ADAPTER.validate_python(obj)
                    frames.append(obj)
        await pub_task

    assert [f["seq"] for f in frames] == [2, 3, 4, 5]
    assert frames[-1]["type"] == "run.completed"

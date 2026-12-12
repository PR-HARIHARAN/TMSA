"""Load test spawning N concurrent simulated SSE streams and measuring p50/p95 TTFE and memory."""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
import tracemalloc
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import jwt
from pydantic import SecretStr

from talent_scout.api.event_bus import InProcessEventBus
from talent_scout.api.main import create_app
from talent_scout.api.runtime import SimulatedRuntime
from talent_scout.config import Settings


class _LoadCursor:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    async def __aenter__(self) -> _LoadCursor:
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    async def fetchone(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    async def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)


class _LoadCursorAdapter(_LoadCursor):
    def __init__(self, pool: _LoadPool) -> None:
        super().__init__([])
        self._pool = pool

    async def executemany(self, sql: str, param_seq: list[tuple[Any, ...]]) -> None:
        for params in param_seq:
            self._pool.execute_sync(sql, params)


class _LoadConn:
    def __init__(self, pool: _LoadPool) -> None:
        self._pool = pool

    async def __aenter__(self) -> _LoadConn:
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    def cursor(self) -> _LoadCursorAdapter:
        return _LoadCursorAdapter(self._pool)

    async def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _LoadCursor:
        return self._pool.execute_sync(sql, params)


class _LoadPool:
    def __init__(self) -> None:
        self.conversations: dict[str, dict[str, Any]] = {}
        self.runs: dict[str, dict[str, Any]] = {}
        self.events: dict[str, list[dict[str, Any]]] = {}
        self.briefs: dict[str, dict[str, Any]] = {}

    def connection(self) -> _LoadConn:
        return _LoadConn(self)

    def execute_sync(self, sql: str, params: tuple[Any, ...]) -> _LoadCursor:
        s = " ".join(sql.lower().split())
        now = datetime.now(UTC)
        if s.startswith("insert into conversations"):
            cid = uuid.uuid4()
            conv = {
                "id": cid,
                "user_id": params[0],
                "title": params[1],
                "archived": False,
                "created_at": now,
                "updated_at": now,
            }
            self.conversations[str(cid)] = conv
            return _LoadCursor([conv])
        if (
            s.startswith("select id, user_id, title, archived")
            and "where id = %s and user_id = %s" in s
        ):
            conv_hit = self.conversations.get(str(params[0]))
            return _LoadCursor([conv_hit] if conv_hit and conv_hit["user_id"] == params[1] else [])
        if "from runs where user_id = %s and created_at >=" in s:
            return _LoadCursor([{"cnt": 0}])
        if "from runs where user_id = %s and status in ('queued', 'running')" in s:
            return _LoadCursor([{"cnt": 0}])
        if s.startswith("insert into runs"):
            conv_id, uid, req_j, idem, parent_id = params
            rid = uuid.uuid4()
            run_row = {
                "id": rid,
                "conversation_id": conv_id,
                "user_id": uid,
                "status": "queued",
                "request": json.loads(req_j),
                "idempotency_key": idem,
                "error": None,
                "usage": {},
                "worker_id": None,
                "heartbeat_at": None,
                "parent_run_id": parent_id,
                "created_at": now,
                "started_at": None,
                "finished_at": None,
            }
            self.runs[str(rid)] = run_row
            return _LoadCursor([run_row])
        if "select * from runs where id = %s and user_id = %s" in s:
            run_hit = self.runs.get(str(params[0]))
            return _LoadCursor([run_hit] if run_hit and run_hit["user_id"] == params[1] else [])
        if s.startswith("update runs set status = %s, worker_id"):
            new_st, _, _, _, _, _err_j, _use_j, rid, uid, expected = params
            run_upd = self.runs.get(str(rid))
            if run_upd and run_upd["user_id"] == uid and run_upd["status"] in expected:
                run_upd["status"] = new_st
                return _LoadCursor([run_upd])
            return _LoadCursor([])
        if s.startswith("insert into messages"):
            return _LoadCursor([{"id": uuid.uuid4()}])
        if s.startswith("insert into briefs"):
            return _LoadCursor([])
        if s.startswith("insert into run_events"):
            rid, uid, seq, ev_type, data_j = params
            bucket = self.events.setdefault(str(rid), [])
            bucket.append(
                {
                    "run_id": rid,
                    "user_id": uid,
                    "seq": seq,
                    "type": ev_type,
                    "data": json.loads(data_j),
                    "created_at": now,
                }
            )
            return _LoadCursor([])
        if "from run_events where run_id = %s and user_id = %s" in s:
            rid, uid, after_seq, limit = params
            matched = [e for e in self.events.get(str(rid), []) if int(e["seq"]) > int(after_seq)]
            return _LoadCursor(matched[: int(limit)])
        return _LoadCursor([])


class _LoadDB:
    def __init__(self, pool: _LoadPool) -> None:
        self.pool: Any = pool
        self.checkpointer: Any = None

    async def ping(self) -> bool:
        return True

    async def close(self) -> None:
        return None


async def run_load_test(concurrency: int = 50) -> dict[str, Any]:
    """Run N concurrent SSE streams and measure TTFE p50/p95 and peak memory."""
    tracemalloc.start()
    secret = "load-test-secret-key-at-least-32-bytes"
    cfg = Settings(
        _env_file=None,  # type: ignore[call-arg]
        groq_api_key=SecretStr("gsk_load"),
        adzuna_app_id=SecretStr("load_id"),
        adzuna_app_key=SecretStr("load_key"),
        supabase_jwt_mode="hs256",
        supabase_jwt_secret=SecretStr(secret),
        max_concurrent_runs=concurrency,
        max_user_concurrent_runs=2,
    )
    pool = _LoadPool()
    db = _LoadDB(pool)
    app = create_app(
        cfg,
        db_resources=db,  # type: ignore[arg-type]
        event_bus=InProcessEventBus(),
        runtime=SimulatedRuntime(step_delay_s=0.002),
        connect_db=False,
    )
    app.state.ip_limiter.max_requests = concurrency * 10
    app.state.user_limiter.max_requests = concurrency * 10

    async def _single_stream(idx: int, client: httpx.AsyncClient) -> tuple[float, int]:
        uid = str(uuid.uuid4())
        now = int(time.time())
        tok = jwt.encode(
            {
                "sub": uid,
                "aud": "authenticated",
                "role": "authenticated",
                "iat": now,
                "exp": now + 3600,
            },
            secret,
            algorithm="HS256",
        )
        headers = {"Authorization": f"Bearer {tok}"}
        conv = (
            await client.post(
                "/api/conversations",
                json={"role": "Data Analyst", "location": "London"},
                headers=headers,
            )
        ).json()
        t0 = time.perf_counter()
        run = (
            await client.post(
                f"/api/conversations/{conv['id']}/runs",
                json={
                    "request": {"role": "Data Analyst", "location": "London"},
                    "idempotency_key": f"load-{idx}",
                },
                headers=headers,
            )
        ).json()
        ttfe_ms: float | None = None
        ev_count = 0
        async with client.stream("GET", run["stream_url"], headers=headers) as resp:
            async for line in resp.aiter_lines():
                if line.startswith("data: "):
                    if ttfe_ms is None:
                        ttfe_ms = (time.perf_counter() - t0) * 1000.0
                    ev_count += 1
        return ttfe_ms or 0.0, ev_count

    wall_start = time.perf_counter()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://load"
    ) as client:
        results = await asyncio.gather(*[_single_stream(i, client) for i in range(concurrency)])
    total_s = time.perf_counter() - wall_start
    await app.state.run_manager.shutdown(grace_seconds=2.0)

    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    ttfes = sorted(r[0] for r in results)
    p50 = round(statistics.median(ttfes), 2)
    p95_idx = min(len(ttfes) - 1, int(0.95 * len(ttfes)))
    p95 = round(ttfes[p95_idx], 2)
    return {
        "concurrency": concurrency,
        "completed_streams": len(results),
        "min_events_per_stream": min(r[1] for r in results),
        "p50_ttfe_ms": p50,
        "p95_ttfe_ms": p95,
        "total_wall_seconds": round(total_s, 3),
        "peak_memory_mb": round(peak_bytes / (1024 * 1024), 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Concurrent SSE load test")
    parser.add_argument("--concurrency", type=int, default=50)
    args = parser.parse_args()
    report = asyncio.run(run_load_test(args.concurrency), loop_factory=asyncio.SelectorEventLoop)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()

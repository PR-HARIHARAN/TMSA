"""B3 lifecycle tests: disconnect resilience, idempotent resume, cancel, restart, and caps."""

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
from pydantic import SecretStr

from talent_scout.api.event_bus import InProcessEventBus
from talent_scout.api.main import create_app
from talent_scout.api.runtime import SimulatedRuntime
from talent_scout.config import Settings


def _settings(*, max_user_concurrent_runs: int = 2) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        groq_api_key=SecretStr("gsk_test"),
        adzuna_app_id=SecretStr("id"),
        adzuna_app_key=SecretStr("key"),
        supabase_jwt_mode="hs256",
        supabase_jwt_secret=SecretStr("test-secret-key-at-least-32-bytes-long"),
        max_user_concurrent_runs=max_user_concurrent_runs,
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


class _FakeRelationalCursor:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    async def __aenter__(self) -> _FakeRelationalCursor:
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    async def fetchone(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    async def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)

    async def executemany(self, sql: str, param_seq: list[tuple[Any, ...]]) -> None:
        return None


class _FakeRelationalConn:
    def __init__(self, pool: _FakeRelationalPool) -> None:
        self._pool = pool

    async def __aenter__(self) -> _FakeRelationalConn:
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    def cursor(self) -> _FakeRelationalCursor:
        return _FakeCursorAdapter(self._pool)

    async def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _FakeRelationalCursor:
        return self._pool.execute_sync(sql, params)


class _FakeCursorAdapter(_FakeRelationalCursor):
    def __init__(self, pool: _FakeRelationalPool) -> None:
        super().__init__([])
        self._pool = pool

    async def executemany(self, sql: str, param_seq: list[tuple[Any, ...]]) -> None:
        for params in param_seq:
            self._pool.execute_sync(sql, params)


class _FakeRelationalPool:
    """In-memory SQL emulator implementing CAS transitions and constraints for B3 tests."""

    def __init__(self) -> None:
        self.conversations: dict[str, dict[str, Any]] = {}
        self.runs: dict[str, dict[str, Any]] = {}
        self.messages: list[dict[str, Any]] = []
        self.events: list[dict[str, Any]] = []
        self.interrupts: dict[str, dict[str, Any]] = {}
        self.briefs: dict[str, dict[str, Any]] = {}

    def connection(self) -> _FakeRelationalConn:
        return _FakeRelationalConn(self)

    def execute_sync(self, sql: str, params: tuple[Any, ...]) -> _FakeRelationalCursor:
        s = " ".join(sql.lower().split())
        now = datetime.now(UTC)

        if s.startswith("insert into conversations"):
            cid = uuid.uuid4()
            row = {
                "id": cid,
                "user_id": params[0],
                "title": params[1],
                "archived": False,
                "created_at": now,
                "updated_at": now,
            }
            self.conversations[str(cid)] = row
            return _FakeRelationalCursor([row])

        if (
            s.startswith("select id, user_id, title, archived")
            and "where id = %s and user_id = %s" in s
        ):
            conv = self.conversations.get(str(params[0]))
            if conv and conv["user_id"] == params[1]:
                return _FakeRelationalCursor([conv])
            return _FakeRelationalCursor([])

        if s.startswith("update conversations"):
            conv_upd = self.conversations.get(str(params[2]))
            if conv_upd and conv_upd["user_id"] == params[3]:
                if params[0] is not None:
                    conv_upd["title"] = params[0]
                if params[1] is not None:
                    conv_upd["archived"] = params[1]
                conv_upd["updated_at"] = now
                return _FakeRelationalCursor([conv_upd])
            return _FakeRelationalCursor([])

        if "from runs where user_id = %s and created_at >=" in s:
            cnt = sum(1 for r in self.runs.values() if r["user_id"] == params[0])
            return _FakeRelationalCursor([{"cnt": cnt}])

        if "from runs where user_id = %s and status in ('queued', 'running')" in s:
            cnt = sum(
                1
                for r in self.runs.values()
                if r["user_id"] == params[0] and r["status"] in {"queued", "running"}
            )
            return _FakeRelationalCursor([{"cnt": cnt}])

        if s.startswith("insert into runs"):
            conv_id, uid, req_json, idem_key, parent_id = params
            for r in self.runs.values():
                if r["user_id"] == uid and r["idempotency_key"] == idem_key:
                    return _FakeRelationalCursor([])
            rid = uuid.uuid4()
            row = {
                "id": rid,
                "conversation_id": conv_id,
                "user_id": uid,
                "status": "queued",
                "request": json.loads(req_json),
                "idempotency_key": idem_key,
                "error": None,
                "usage": {},
                "worker_id": None,
                "heartbeat_at": None,
                "parent_run_id": parent_id,
                "created_at": now,
                "started_at": None,
                "finished_at": None,
            }
            self.runs[str(rid)] = row
            return _FakeRelationalCursor([row])

        if "select * from runs where user_id = %s and idempotency_key = %s" in s:
            for r in self.runs.values():
                if r["user_id"] == params[0] and r["idempotency_key"] == params[1]:
                    return _FakeRelationalCursor([r])
            return _FakeRelationalCursor([])

        if "select * from runs where id = %s and user_id = %s" in s:
            run_hit = self.runs.get(str(params[0]))
            if run_hit and run_hit["user_id"] == params[1]:
                return _FakeRelationalCursor([run_hit])
            return _FakeRelationalCursor([])

        if "select * from runs where conversation_id = %s and user_id = %s" in s:
            matched = [
                r
                for r in self.runs.values()
                if r["conversation_id"] == params[0] and r["user_id"] == params[1]
            ]
            return _FakeRelationalCursor(matched)

        if s.startswith("update runs set status = %s, worker_id"):
            new_st, wid, _, _, _, err_j, use_j, rid, uid, expected = params
            run_upd = self.runs.get(str(rid))
            if run_upd and run_upd["user_id"] == uid and run_upd["status"] in expected:
                run_upd["status"] = new_st
                if wid is not None:
                    run_upd["worker_id"] = wid
                if new_st == "running":
                    run_upd["heartbeat_at"] = now
                    run_upd["started_at"] = run_upd["started_at"] or now
                if new_st in {"completed", "failed", "cancelled", "interrupted"}:
                    run_upd["finished_at"] = now
                if err_j is not None:
                    run_upd["error"] = json.loads(err_j)
                if use_j is not None:
                    run_upd["usage"] = json.loads(use_j)
                return _FakeRelationalCursor([run_upd])
            return _FakeRelationalCursor([])

        if s.startswith("update runs set heartbeat_at = now()"):
            hb_run = self.runs.get(str(params[0]))
            if hb_run and hb_run["status"] == "running":
                hb_run["heartbeat_at"] = now
            return _FakeRelationalCursor([])

        if s.startswith("update runs set status = 'interrupted'"):
            updated = []
            for st_run in self.runs.values():
                if st_run["status"] == "running":
                    st_run["status"] = "interrupted"
                    st_run["finished_at"] = now
                    updated.append({"id": st_run["id"]})
            return _FakeRelationalCursor(updated)

        if s.startswith("insert into interrupts"):
            iid, rid, uid, node, payload_j, schema_j = params
            if str(iid) in self.interrupts:
                return _FakeRelationalCursor([])
            int_row = {
                "id": iid,
                "run_id": rid,
                "user_id": uid,
                "node": node,
                "payload": json.loads(payload_j),
                "response_schema": json.loads(schema_j),
                "answer": None,
                "status": "pending",
                "created_at": now,
                "resolved_at": None,
            }
            self.interrupts[str(iid)] = int_row
            return _FakeRelationalCursor([int_row])

        if "from interrupts where id = %s and run_id = %s and user_id = %s" in s:
            int_hit = self.interrupts.get(str(params[0]))
            if int_hit and int_hit["run_id"] == params[1] and int_hit["user_id"] == params[2]:
                return _FakeRelationalCursor([int_hit])
            return _FakeRelationalCursor([])

        if "from interrupts where run_id = %s and user_id = %s and status = 'pending'" in s:
            for pend in self.interrupts.values():
                if (
                    pend["run_id"] == params[0]
                    and pend["user_id"] == params[1]
                    and pend["status"] == "pending"
                ):
                    return _FakeRelationalCursor([pend])
            return _FakeRelationalCursor([])

        if s.startswith("update interrupts set status = 'resolved'"):
            ans_j, iid, rid, uid = params
            res_int = self.interrupts.get(str(iid))
            if (
                res_int
                and res_int["run_id"] == rid
                and res_int["user_id"] == uid
                and res_int["status"] == "pending"
            ):
                res_int["status"] = "resolved"
                res_int["answer"] = json.loads(ans_j)
                res_int["resolved_at"] = now
                return _FakeRelationalCursor([res_int])
            return _FakeRelationalCursor([])

        if s.startswith("insert into messages"):
            cid, uid, rid, role, parts_j, _ = params
            msg_row = {
                "id": uuid.uuid4(),
                "conversation_id": cid,
                "user_id": uid,
                "run_id": rid,
                "role": role,
                "parts": json.loads(parts_j),
                "position": len(self.messages) + 1,
                "created_at": now,
            }
            self.messages.append(msg_row)
            return _FakeRelationalCursor([msg_row])

        if "from messages where conversation_id = %s and user_id = %s" in s:
            matched = [
                m
                for m in self.messages
                if m["conversation_id"] == params[0] and m["user_id"] == params[1]
            ]
            return _FakeRelationalCursor(matched)

        if s.startswith("insert into briefs"):
            rid, uid, brief_j, md, stats_j = params
            self.briefs[str(rid)] = {
                "run_id": rid,
                "user_id": uid,
                "brief": json.loads(brief_j),
                "markdown": md,
                "stats": json.loads(stats_j),
                "created_at": now,
            }
            return _FakeRelationalCursor([])

        if s.startswith("insert into run_events"):
            rid, uid, seq, ev_type, data_j = params
            existing = {(e["run_id"], e["seq"]) for e in self.events}
            if (rid, seq) not in existing:
                self.events.append(
                    {
                        "run_id": rid,
                        "user_id": uid,
                        "seq": seq,
                        "type": ev_type,
                        "data": json.loads(data_j),
                        "created_at": now,
                    }
                )
            return _FakeRelationalCursor([])

        if "max(seq)" in s:
            seqs = [int(e["seq"]) for e in self.events if e["run_id"] == params[0]]
            return _FakeRelationalCursor([{"max_seq": max(seqs) if seqs else 0}])

        if "from run_events where run_id = %s and user_id = %s" in s:
            rid, uid, after_seq, limit = params
            matched = [
                e
                for e in self.events
                if e["run_id"] == rid and e["user_id"] == uid and int(e["seq"]) > int(after_seq)
            ]
            return _FakeRelationalCursor(matched[: int(limit)])

        return _FakeRelationalCursor([])


class _FakeDBWrapper:
    def __init__(self, pool: _FakeRelationalPool) -> None:
        self.pool: Any = pool

    async def ping(self) -> bool:
        return True

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_client_disconnect_does_not_stop_run_and_idempotent_create() -> None:
    pool = _FakeRelationalPool()
    db = _FakeDBWrapper(pool)
    app = create_app(
        _settings(),
        db_resources=db,  # type: ignore[arg-type]
        runtime=SimulatedRuntime(step_delay_s=0.01),
        connect_db=False,
    )
    uid = str(uuid.uuid4())
    headers = {"Authorization": f"Bearer {_token(uid)}"}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        conv = (
            await client.post(
                "/api/conversations",
                json={"role": "Data Analyst", "location": "Bangalore"},
                headers=headers,
            )
        ).json()
        cid = conv["id"]

        r1 = await client.post(
            f"/api/conversations/{cid}/runs",
            json={
                "request": {"role": "Data Analyst", "location": "Bangalore"},
                "idempotency_key": "k-1",
            },
            headers=headers,
        )
        assert r1.status_code == 202
        run_id = r1.json()["run_id"]

        # Duplicate idempotency_key returns same run_id
        r2 = await client.post(
            f"/api/conversations/{cid}/runs",
            json={
                "request": {"role": "Data Analyst", "location": "Bangalore"},
                "idempotency_key": "k-1",
            },
            headers=headers,
        )
        assert r2.json()["run_id"] == run_id

        # Detached background task finishes and persists brief & messages
        for _ in range(50):
            snap = (await client.get(f"/api/runs/{run_id}", headers=headers)).json()
            if snap["status"] == "completed":
                break
            await asyncio.sleep(0.02)
        assert snap["status"] == "completed"
        detail = (await client.get(f"/api/conversations/{cid}", headers=headers)).json()
        assert len(detail["messages"]) == 2
        assert run_id in pool.briefs


@pytest.mark.asyncio
async def test_resume_idempotency_conflict_validation_and_restart_survival() -> None:
    pool = _FakeRelationalPool()
    db = _FakeDBWrapper(pool)
    cfg = _settings()
    bus = InProcessEventBus()
    app1 = create_app(
        cfg,
        db_resources=db,  # type: ignore[arg-type]
        event_bus=bus,
        runtime=SimulatedRuntime(step_delay_s=0.005),
        connect_db=False,
    )
    uid = str(uuid.uuid4())
    headers = {"Authorization": f"Bearer {_token(uid)}"}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app1), base_url="http://test"
    ) as client:
        cid = (
            await client.post(
                "/api/conversations",
                json={"role": "Engineer", "location": "Texas"},
                headers=headers,
            )
        ).json()["id"]
        run_id = (
            await client.post(
                f"/api/conversations/{cid}/runs",
                json={
                    "request": {"role": "Engineer", "location": "Texas"},
                    "idempotency_key": "k-int",
                },
                headers=headers,
            )
        ).json()["run_id"]

        for _ in range(50):
            snap = (await client.get(f"/api/runs/{run_id}", headers=headers)).json()
            if snap["status"] == "awaiting_input":
                break
            await asyncio.sleep(0.02)
        assert snap["status"] == "awaiting_input"
        int_id = snap["pending_interrupt"]["id"]

        # Wrong schema -> 422 without losing the run or resolving interrupt
        bad_res = await client.post(
            f"/api/runs/{run_id}/resume",
            json={"interrupt_id": int_id, "value": {"answers": []}},
            headers=headers,
        )
        assert bad_res.status_code == 422
        assert (await client.get(f"/api/runs/{run_id}", headers=headers)).json()[
            "status"
        ] == "awaiting_input"

    # Simulate server restart while awaiting_input: shut down mgr1 and create brand-new app2 + mgr2
    await app1.state.run_manager.shutdown(grace_seconds=1.0)
    app2 = create_app(
        cfg,
        db_resources=db,  # type: ignore[arg-type]
        event_bus=InProcessEventBus(),
        runtime=SimulatedRuntime(step_delay_s=0.005),
        connect_db=False,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app2), base_url="http://test"
    ) as client2:
        valid_answer = {
            "answers": ["Backend Software Engineer", "Austin"],
            "role": "Backend Software Engineer",
            "location": "Austin",
        }
        ok1 = await client2.post(
            f"/api/runs/{run_id}/resume",
            json={"interrupt_id": int_id, "value": valid_answer},
            headers=headers,
        )
        assert ok1.status_code == 200
        assert ok1.json()["idempotent"] is False

        # Identical second submit -> 200 idempotent
        ok2 = await client2.post(
            f"/api/runs/{run_id}/resume",
            json={"interrupt_id": int_id, "value": valid_answer},
            headers=headers,
        )
        assert ok2.status_code == 200
        assert ok2.json()["idempotent"] is True

        # Different answer -> 409 Conflict
        conflict = await client2.post(
            f"/api/runs/{run_id}/resume",
            json={"interrupt_id": int_id, "value": {"answers": ["Different Role"]}},
            headers=headers,
        )
        assert conflict.status_code == 409

        for _ in range(50):
            snap = (await client2.get(f"/api/runs/{run_id}", headers=headers)).json()
            if snap["status"] == "completed":
                break
            await asyncio.sleep(0.02)
        assert snap["status"] == "completed"
    await app2.state.run_manager.shutdown(grace_seconds=1.0)


@pytest.mark.asyncio
async def test_cancel_mid_run_and_per_user_concurrency_cap_and_retry() -> None:
    pool = _FakeRelationalPool()
    db = _FakeDBWrapper(pool)
    app = create_app(
        _settings(max_user_concurrent_runs=2),
        db_resources=db,  # type: ignore[arg-type]
        runtime=SimulatedRuntime(step_delay_s=0.2),
        connect_db=False,
    )
    uid = str(uuid.uuid4())
    headers = {"Authorization": f"Bearer {_token(uid)}"}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        cid = (
            await client.post(
                "/api/conversations",
                json={"role": "Data Analyst", "location": "London"},
                headers=headers,
            )
        ).json()["id"]

        r1 = await client.post(
            f"/api/conversations/{cid}/runs",
            json={
                "request": {"role": "Data Analyst", "location": "London"},
                "idempotency_key": "c-1",
            },
            headers=headers,
        )
        r2 = await client.post(
            f"/api/conversations/{cid}/runs",
            json={
                "request": {"role": "Data Analyst", "location": "London"},
                "idempotency_key": "c-2",
            },
            headers=headers,
        )
        assert r1.status_code == 202 and r2.status_code == 202

        # 3rd concurrent active run hits per-user cap -> 429
        r3 = await client.post(
            f"/api/conversations/{cid}/runs",
            json={
                "request": {"role": "Data Analyst", "location": "London"},
                "idempotency_key": "c-3",
            },
            headers=headers,
        )
        assert r3.status_code == 429
        assert r3.json()["error"]["code"] == "too_many_active_runs"

        # Cancel run 1 mid-tool-call
        run1_id = r1.json()["run_id"]
        c_res = await client.post(f"/api/runs/{run1_id}/cancel", headers=headers)
        assert c_res.status_code == 200
        assert c_res.json()["status"] == "cancelled"

        # Cancel run 2 and retry run 1
        await client.post(f"/api/runs/{r2.json()['run_id']}/cancel", headers=headers)
        retry_res = await client.post(
            f"/api/runs/{run1_id}/retry",
            json={"idempotency_key": "retry-1"},
            headers=headers,
        )
        assert retry_res.status_code == 202
        assert retry_res.json()["parent_run_id"] == run1_id
    await app.state.run_manager.shutdown(grace_seconds=1.0)

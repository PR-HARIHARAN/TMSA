"""B5 hardening tests: failure injection (Adzuna/LLM/DB), retention pruning, and OpenAPI."""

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
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from pydantic import SecretStr

from talent_scout.api.event_bus import EventEmitter, InProcessEventBus
from talent_scout.api.langgraph_runtime import LangGraphRuntime
from talent_scout.api.main import create_app
from talent_scout.api.retention import prune_old_run_events
from talent_scout.config import Settings
from talent_scout.models.request import HiringRequest
from talent_scout.tools.adzuna import AdzunaClient
from talent_scout.tools.limiter import CircuitBreaker


def _settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        groq_api_key=SecretStr("gsk_secret_b5"),
        adzuna_app_id=SecretStr("adzuna_id_b5"),
        adzuna_app_key=SecretStr("adzuna_key_b5"),
        agent_mode="simulated",
        approve_plan=False,
        jobs_api_mode="replay",
        supabase_jwt_mode="hs256",
        supabase_jwt_secret=SecretStr("test-secret-key-at-least-32-bytes-long"),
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


class _B5Cursor:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    async def __aenter__(self) -> _B5Cursor:
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    async def fetchone(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    async def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)


class _B5CursorAdapter(_B5Cursor):
    def __init__(self, pool: _B5Pool) -> None:
        super().__init__([])
        self._pool = pool

    async def executemany(self, sql: str, param_seq: list[tuple[Any, ...]]) -> None:
        for params in param_seq:
            self._pool.execute_sync(sql, params)


class _B5Conn:
    def __init__(self, pool: _B5Pool) -> None:
        self._pool = pool

    async def __aenter__(self) -> _B5Conn:
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    def cursor(self) -> _B5CursorAdapter:
        return _B5CursorAdapter(self._pool)

    async def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _B5Cursor:
        return self._pool.execute_sync(sql, params)


class _B5Pool:
    def __init__(self) -> None:
        self.conversations: dict[str, dict[str, Any]] = {}
        self.runs: dict[str, dict[str, Any]] = {}
        self.events: list[dict[str, Any]] = []
        self.briefs: dict[str, dict[str, Any]] = {}
        self.pruned_calls = 0

    def connection(self) -> _B5Conn:
        return _B5Conn(self)

    def execute_sync(self, sql: str, params: tuple[Any, ...]) -> _B5Cursor:
        s = " ".join(sql.lower().split())
        now = datetime.now(UTC)
        if "delete from run_events" in s:
            self.pruned_calls += 1
            if self.pruned_calls == 1:
                return _B5Cursor([{"seq": i} for i in range(int(params[1]))])
            return _B5Cursor([{"seq": 1}, {"seq": 2}])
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
            return _B5Cursor([conv])
        if (
            s.startswith("select id, user_id, title, archived")
            and "where id = %s and user_id = %s" in s
        ):
            conv_hit = self.conversations.get(str(params[0]))
            return _B5Cursor([conv_hit] if conv_hit and conv_hit["user_id"] == params[1] else [])
        if "from runs where user_id = %s and created_at >=" in s:
            return _B5Cursor(
                [{"cnt": sum(1 for r in self.runs.values() if r["user_id"] == params[0])}]
            )
        if "from runs where user_id = %s and status in ('queued', 'running')" in s:
            cnt = sum(
                1
                for r in self.runs.values()
                if r["user_id"] == params[0] and r["status"] in {"queued", "running"}
            )
            return _B5Cursor([{"cnt": cnt}])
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
            return _B5Cursor([run_row])
        if "select * from runs where id = %s and user_id = %s" in s:
            run_hit = self.runs.get(str(params[0]))
            return _B5Cursor([run_hit] if run_hit and run_hit["user_id"] == params[1] else [])
        if s.startswith("update runs set status = %s, worker_id"):
            new_st, _, _, _, _, err_j, use_j, rid, uid, expected = params
            run_upd = self.runs.get(str(rid))
            if run_upd and run_upd["user_id"] == uid and run_upd["status"] in expected:
                run_upd["status"] = new_st
                if err_j is not None:
                    run_upd["error"] = json.loads(err_j)
                if use_j is not None:
                    run_upd["usage"] = json.loads(use_j)
                return _B5Cursor([run_upd])
            return _B5Cursor([])
        if s.startswith("insert into messages"):
            return _B5Cursor([{"id": uuid.uuid4()}])
        if s.startswith("insert into briefs"):
            rid, uid, brief_j, md, stats_j = params
            self.briefs[str(rid)] = {
                "run_id": rid,
                "user_id": uid,
                "brief": json.loads(brief_j),
                "markdown": md,
                "stats": json.loads(stats_j),
            }
            return _B5Cursor([])
        if s.startswith("insert into run_events"):
            rid, uid, seq, ev_type, data_j = params
            self.events.append(
                {
                    "run_id": rid,
                    "user_id": uid,
                    "seq": seq,
                    "type": ev_type,
                    "data": json.loads(data_j),
                }
            )
            return _B5Cursor([])
        return _B5Cursor([])


class _B5DB:
    def __init__(self, pool: _B5Pool) -> None:
        self.pool: Any = pool
        self.checkpointer: Any = None

    async def ping(self) -> bool:
        return True

    async def close(self) -> None:
        return None


class _BrokenStructuredLLM(BaseChatModel):
    error_message: str = "Malformed JSON from LLM"

    @property
    def _llm_type(self) -> str:
        return "broken-llm"

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Runnable[Any, Any]:
        err_msg = self.error_message

        class _Runner(Runnable[Any, Any]):
            def invoke(self, input: Any, config: Any = None, **kw: Any) -> Any:
                raise ValueError(err_msg)

        return _Runner()

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="bad"))])


@pytest.mark.parametrize("failure_kind", ["429", "5xx", "timeout", "401"])
@pytest.mark.asyncio
async def test_adzuna_failure_injection_degrades_or_fails_cleanly_without_secrets(
    failure_kind: str,
) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if failure_kind == "429":
            return httpx.Response(429, headers={"Retry-After": "0"})
        if failure_kind == "5xx":
            return httpx.Response(503)
        if failure_kind == "timeout":
            raise httpx.ReadTimeout("simulated timeout")
        return httpx.Response(401, json={"error": "invalid credentials"})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = AdzunaClient(
        app_id="adzuna_id_b5",
        app_key="adzuna_key_b5",
        mode="live",
        http_client=http,
        circuit_breaker=CircuitBreaker(failure_threshold=20),
        sleep_fn=lambda _: None,
    )
    cfg = _settings()
    pool = _B5Pool()
    db = _B5DB(pool)
    rt = LangGraphRuntime(settings=cfg, adzuna_client=client, min_relevant=5)
    app = create_app(cfg, db_resources=db, runtime=rt, connect_db=False)  # type: ignore[arg-type]

    uid = str(uuid.uuid4())
    headers = {"Authorization": f"Bearer {_token(uid)}"}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as http_client:
        cid = (
            await http_client.post(
                "/api/conversations",
                json={"role": "Data Analyst", "location": "London"},
                headers=headers,
            )
        ).json()["id"]
        run_id = (
            await http_client.post(
                f"/api/conversations/{cid}/runs",
                json={
                    "request": {"role": "Data Analyst", "location": "London"},
                    "idempotency_key": f"b5-{failure_kind}",
                },
                headers=headers,
            )
        ).json()["run_id"]

        for _ in range(50):
            snap = (await http_client.get(f"/api/runs/{run_id}", headers=headers)).json()
            if snap["status"] in {"completed", "failed"}:
                break
            await asyncio.sleep(0.02)

        if failure_kind == "401":
            assert snap["status"] == "failed"
        else:
            assert snap["status"] == "completed"
            assert run_id in pool.briefs

        serialized = json.dumps(pool.events, default=str) + json.dumps(snap, default=str)
        assert "adzuna_id_b5" not in serialized
        assert "adzuna_key_b5" not in serialized
    await app.state.run_manager.shutdown(grace_seconds=1.0)


@pytest.mark.asyncio
async def test_llm_malformed_and_rate_limit_fallback_completes_run() -> None:
    cfg = _settings()
    broken = _BrokenStructuredLLM(error_message="429 rate limit exceeded / malformed JSON")
    rt = LangGraphRuntime(
        settings=cfg,
        adzuna_client=AdzunaClient(mode="replay"),
        extraction_model=broken,
        brief_model=broken,
        fallback_model=broken,
        min_relevant=5,
    )
    bus = InProcessEventBus()
    rid = str(uuid.uuid4())
    emitter = EventEmitter(run_id=rid, bus=bus)
    q = bus.subscribe(rid)

    signals = [
        s
        async for s in rt.stream(
            run_id=rid,
            user_input=HiringRequest(role="Data Analyst", location="London"),
            resume=None,
            emitter=emitter,
        )
    ]
    assert signals[-1].kind == "completed"
    assert signals[-1].brief is not None

    events = []
    while not q.empty():
        events.append(q.get_nowait())
    assert any(e.type == "warning" for e in events)
    assert events[-1].type == "run.completed"


@pytest.mark.asyncio
async def test_retention_prunes_in_bounded_batches() -> None:
    pool = _B5Pool()
    deleted = await prune_old_run_events(pool, retention_days=30, batch_limit=5)
    assert deleted == 7
    assert pool.pruned_calls == 2


def test_openapi_schema_exposes_all_expected_routes() -> None:
    app = create_app(_settings(), connect_db=False)
    schema = app.openapi()
    paths = set(schema["paths"].keys())
    expected = {
        "/healthz",
        "/readyz",
        "/api/me",
        "/api/conversations",
        "/api/conversations/{conversation_id}",
        "/api/conversations/{conversation_id}/runs",
        "/api/runs/{run_id}",
        "/api/runs/{run_id}/stream",
        "/api/runs/{run_id}/events",
        "/api/runs/{run_id}/resume",
        "/api/runs/{run_id}/cancel",
        "/api/runs/{run_id}/retry",
        "/api/runs/{run_id}/brief",
        "/api/runs/{run_id}/postings",
        "/api/tools",
    }
    assert expected.issubset(paths)

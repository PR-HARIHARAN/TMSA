"""B4 integration tests: LangGraphRuntime, Simulated-vs-Real contract, redaction, and endpoints."""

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
from talent_scout.api.events import STREAM_EVENT_ADAPTER, StreamEvent
from talent_scout.api.globals import redact_secrets, redact_url, sanitize_untrusted_text
from talent_scout.api.langgraph_runtime import LangGraphRuntime
from talent_scout.api.main import create_app
from talent_scout.api.runtime import AgentRuntime, SimulatedRuntime
from talent_scout.config import Settings
from talent_scout.models.request import HiringRequest
from talent_scout.tools.adzuna import AdzunaClient


def _settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        groq_api_key=SecretStr("gsk_super_secret_value"),
        adzuna_app_id=SecretStr("adzuna_secret_id"),
        adzuna_app_key=SecretStr("adzuna_secret_key"),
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


class _B4Cursor:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    async def __aenter__(self) -> _B4Cursor:
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    async def fetchone(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    async def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)


class _B4CursorAdapter(_B4Cursor):
    def __init__(self, pool: _B4FakePool) -> None:
        super().__init__([])
        self._pool = pool

    async def executemany(self, sql: str, param_seq: list[tuple[Any, ...]]) -> None:
        for params in param_seq:
            self._pool.execute_sync(sql, params)


class _B4Conn:
    def __init__(self, pool: _B4FakePool) -> None:
        self._pool = pool

    async def __aenter__(self) -> _B4Conn:
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    def cursor(self) -> _B4CursorAdapter:
        return _B4CursorAdapter(self._pool)

    async def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _B4Cursor:
        return self._pool.execute_sync(sql, params)


class _B4FakePool:
    """Self-contained fake DB pool supporting runs, briefs, and postings for B4."""

    def __init__(self) -> None:
        self.conversations: dict[str, dict[str, Any]] = {}
        self.runs: dict[str, dict[str, Any]] = {}
        self.messages: list[dict[str, Any]] = []
        self.events: list[dict[str, Any]] = []
        self.briefs: dict[str, dict[str, Any]] = {}
        self.postings: dict[tuple[str, str], dict[str, Any]] = {}

    def connection(self) -> _B4Conn:
        return _B4Conn(self)

    def execute_sync(self, sql: str, params: tuple[Any, ...]) -> _B4Cursor:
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
            return _B4Cursor([conv])
        if (
            s.startswith("select id, user_id, title, archived")
            and "where id = %s and user_id = %s" in s
        ):
            conv_hit = self.conversations.get(str(params[0]))
            return _B4Cursor([conv_hit] if conv_hit and conv_hit["user_id"] == params[1] else [])
        if "from runs where user_id = %s and created_at >=" in s:
            return _B4Cursor(
                [{"cnt": sum(1 for r in self.runs.values() if r["user_id"] == params[0])}]
            )
        if "from runs where user_id = %s and status in ('queued', 'running')" in s:
            cnt = sum(
                1
                for r in self.runs.values()
                if r["user_id"] == params[0] and r["status"] in {"queued", "running"}
            )
            return _B4Cursor([{"cnt": cnt}])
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
            return _B4Cursor([run_row])
        if "select * from runs where id = %s and user_id = %s" in s:
            run_hit = self.runs.get(str(params[0]))
            return _B4Cursor([run_hit] if run_hit and run_hit["user_id"] == params[1] else [])
        if s.startswith("update runs set status = %s, worker_id"):
            new_st, _, _, _, _, err_j, use_j, rid, uid, expected = params
            run_upd = self.runs.get(str(rid))
            if run_upd and run_upd["user_id"] == uid and run_upd["status"] in expected:
                run_upd["status"] = new_st
                if err_j is not None:
                    run_upd["error"] = json.loads(err_j)
                if use_j is not None:
                    run_upd["usage"] = json.loads(use_j)
                return _B4Cursor([run_upd])
            return _B4Cursor([])
        if s.startswith("insert into messages"):
            return _B4Cursor([{"id": uuid.uuid4()}])
        if s.startswith("insert into briefs"):
            rid, uid, brief_j, md, stats_j = params
            self.briefs[str(rid)] = {
                "run_id": rid,
                "user_id": uid,
                "brief": json.loads(brief_j),
                "markdown": md,
                "stats": json.loads(stats_j),
            }
            return _B4Cursor([])
        if "from briefs where run_id = %s and user_id = %s" in s:
            b_hit = self.briefs.get(str(params[0]))
            return _B4Cursor([b_hit] if b_hit and b_hit["user_id"] == params[1] else [])
        if s.startswith("insert into postings"):
            (
                rid,
                uid,
                pid,
                title,
                company,
                location,
                smin,
                smax,
                curr,
                pred,
                posted_at,
                url,
                snippet,
                fp,
                rel,
                rel_score,
                ext_j,
            ) = params
            self.postings[(str(rid), str(pid))] = {
                "run_id": rid,
                "user_id": uid,
                "posting_id": pid,
                "title": title,
                "company": company,
                "location": location,
                "salary_min": smin,
                "salary_max": smax,
                "currency": curr,
                "salary_is_predicted": pred,
                "posted_at": posted_at,
                "url": url,
                "snippet": snippet,
                "fingerprint": fp,
                "relevant": rel,
                "relevance_score": rel_score,
                "extraction": json.loads(ext_j) if ext_j else None,
            }
            return _B4Cursor([])
        if "from postings where" in s:
            rid, uid = params[0], params[1]
            rows = [p for p in self.postings.values() if p["run_id"] == rid and p["user_id"] == uid]
            if "relevant = %s" in s:
                rows = [r for r in rows if r["relevant"] == params[2]]
            rows.sort(key=lambda r: str(r["posting_id"]))
            return _B4Cursor(rows[:50])
        return _B4Cursor([])


class _B4FakeDB:
    def __init__(self, pool: _B4FakePool) -> None:
        self.pool: Any = pool
        self.checkpointer: Any = None

    async def ping(self) -> bool:
        return True

    async def close(self) -> None:
        return None


async def _collect_runtime_events(
    runtime: AgentRuntime,
    *,
    role: str,
    location: str,
    resume_payload: dict[str, Any] | None = None,
) -> list[StreamEvent]:
    bus = InProcessEventBus()
    run_id = str(uuid.uuid4())
    emitter = EventEmitter(run_id=run_id, bus=bus)
    q = bus.subscribe(run_id)
    req = HiringRequest(role=role, location=location)

    signals = []
    async for sig in runtime.stream(run_id=run_id, user_input=req, resume=None, emitter=emitter):
        signals.append(sig)

    if signals and signals[0].kind == "interrupt" and resume_payload is not None:
        res_with_id = {**resume_payload, "interrupt_id": signals[0].interrupt_id}
        async for sig in runtime.stream(
            run_id=run_id, user_input=req, resume=res_with_id, emitter=emitter
        ):
            signals.append(sig)

    collected: list[StreamEvent] = []
    while not q.empty():
        ev = q.get_nowait()
        STREAM_EVENT_ADAPTER.validate_python(ev.model_dump(mode="json"))
        collected.append(ev)
    bus.unsubscribe(run_id, q)
    return collected


def test_secret_redaction_and_untrusted_text_sanitization() -> None:
    dirty_url = "https://api.adzuna.com/v1/api/jobs/gb/search/1?app_id=SECRET_ID&app_key=SECRET_KEY&what=analyst"
    redacted_url = redact_url(dirty_url)
    assert "SECRET_ID" not in redacted_url
    assert "SECRET_KEY" not in redacted_url
    assert "what=analyst" in redacted_url

    nested = redact_secrets({"app_key": "raw-key", "nested": [{"url": dirty_url, "ok": "visible"}]})
    assert nested["app_key"] == "[REDACTED]"
    assert "SECRET_KEY" not in nested["nested"][0]["url"]
    assert nested["nested"][0]["ok"] == "visible"

    assert sanitize_untrusted_text("Hello\x00World\x07!", max_len=20) == "HelloWorld!"


@pytest.mark.asyncio
async def test_simulated_vs_langgraph_contract_clear_and_ambiguous() -> None:
    cfg = _settings()
    sim = SimulatedRuntime(step_delay_s=0.0)
    real = LangGraphRuntime(
        settings=cfg,
        adzuna_client=AdzunaClient(mode="replay"),
        min_relevant=5,
    )

    # 1. Clear request contract
    sim_clear = await _collect_runtime_events(sim, role="Data Analyst", location="London")
    real_clear = await _collect_runtime_events(real, role="Data Analyst", location="London")

    required_types = {
        "run.status",
        "step.started",
        "step.completed",
        "tool.call.started",
        "tool.call.completed",
        "artifact.updated",
        "message.started",
        "message.completed",
        "brief.ready",
        "usage",
        "run.completed",
    }
    assert required_types.issubset({e.type for e in sim_clear})
    assert required_types.issubset({e.type for e in real_clear})

    # Proof: no secrets in any emitted event from LangGraphRuntime
    serialized_real = json.dumps([e.model_dump(mode="json") for e in real_clear])
    for secret in ("gsk_super_secret_value", "adzuna_secret_id", "adzuna_secret_key"):
        assert secret not in serialized_real

    # 2. Ambiguous pause/resume contract
    resume_data = {
        "answers": ["Data Analyst", "London"],
        "role": "Data Analyst",
        "location": "London",
    }
    sim_amb = await _collect_runtime_events(
        sim, role="Engineer", location="Texas", resume_payload=resume_data
    )
    real_amb = await _collect_runtime_events(
        real, role="Engineer", location="Texas", resume_payload=resume_data
    )
    for ev_list in (sim_amb, real_amb):
        types = {e.type for e in ev_list}
        assert "interrupt.requested" in types
        assert "interrupt.resolved" in types
        assert ev_list[-1].type == "run.completed"


@pytest.mark.asyncio
async def test_http_end_to_end_with_langgraph_runtime_brief_postings_and_tools() -> None:
    cfg = _settings()
    pool = _B4FakePool()
    db = _B4FakeDB(pool)
    real_runtime = LangGraphRuntime(
        settings=cfg,
        adzuna_client=AdzunaClient(mode="replay"),
        min_relevant=5,
    )
    app = create_app(
        cfg,
        db_resources=db,  # type: ignore[arg-type]
        runtime=real_runtime,
        connect_db=False,
    )
    uid = str(uuid.uuid4())
    headers = {"Authorization": f"Bearer {_token(uid)}"}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        tools_res = await client.get("/api/tools", headers=headers)
        assert tools_res.status_code == 200
        assert tools_res.json()["tools"][0]["name"] == "search_jobs"

        cid = (
            await client.post(
                "/api/conversations",
                json={"role": "Data Analyst", "location": "London"},
                headers=headers,
            )
        ).json()["id"]

        run_id = (
            await client.post(
                f"/api/conversations/{cid}/runs",
                json={
                    "request": {"role": "Data Analyst", "location": "London"},
                    "idempotency_key": "b4-1",
                },
                headers=headers,
            )
        ).json()["run_id"]

        for _ in range(50):
            snap = (await client.get(f"/api/runs/{run_id}", headers=headers)).json()
            if snap["status"] == "completed":
                break
            await asyncio.sleep(0.02)
        assert snap["status"] == "completed"

        brief_json = await client.get(f"/api/runs/{run_id}/brief?format=json", headers=headers)
        assert brief_json.status_code == 200
        brief_payload = brief_json.json()["brief"]
        assert brief_payload["outlook"] in ("Favourable", "Competitive", "Hard to fill")
        assert brief_payload["outlook_reason"]

        brief_md = await client.get(f"/api/runs/{run_id}/brief?format=md", headers=headers)
        assert brief_md.status_code == 200
        assert "# Talent Market Brief" in brief_md.text

        postings_res = await client.get(
            f"/api/runs/{run_id}/postings?relevant=true", headers=headers
        )
        assert postings_res.status_code == 200
        assert len(postings_res.json()["items"]) == 9
    await app.state.run_manager.shutdown(grace_seconds=1.0)


class _StubChatRouterLLM(BaseChatModel):
    mode: str = "reply"

    @property
    def _llm_type(self) -> str:
        return "stub-chat-router"

    def bind_tools(self, tools: Any, **kwargs: Any) -> Runnable[Any, Any]:
        mode = self.mode

        class _Bound(Runnable[Any, Any]):
            def invoke(self, input: Any, config: Any = None, **kw: Any) -> AIMessage:
                if mode == "tool":
                    return AIMessage(
                        content="",
                        tool_calls=[
                            {
                                "id": "tc-stub-1",
                                "name": "start_market_scout",
                                "args": {"role": "Data Analyst", "location": "London"},
                            }
                        ],
                    )
                return AIMessage(content="Hello! Ask me anything or tell me a role and city.")

        return _Bound()

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="ok"))])


@pytest.mark.asyncio
async def test_general_chat_handles_direct_reply_and_tool_call_launch() -> None:
    cfg = _settings()

    # 1. Direct general chat reply (no pipeline tool call)
    bus1 = InProcessEventBus()
    rid1 = str(uuid.uuid4())
    q1 = bus1.subscribe(rid1)
    rt_reply = LangGraphRuntime(
        settings=cfg,
        adzuna_client=AdzunaClient(mode="replay"),
        assess_model=_StubChatRouterLLM(mode="reply"),
        min_relevant=5,
    )
    sigs1 = [
        s
        async for s in rt_reply.stream(
            run_id=rid1,
            user_input=None,
            user_message="Hi, what can you do?",
            resume=None,
            emitter=EventEmitter(run_id=rid1, bus=bus1),
        )
    ]
    assert sigs1[-1].kind == "completed"
    assert sigs1[-1].brief is None
    assert sigs1[-1].chat_reply is not None
    evs1 = []
    while not q1.empty():
        evs1.append(q1.get_nowait())
    assert any(e.type == "message.completed" for e in evs1)
    assert not any(e.type == "brief.ready" for e in evs1)

    # 2. Tool call launch (`start_market_scout` -> full graph brief)
    bus2 = InProcessEventBus()
    rid2 = str(uuid.uuid4())
    q2 = bus2.subscribe(rid2)
    rt_tool = LangGraphRuntime(
        settings=cfg,
        adzuna_client=AdzunaClient(mode="replay"),
        assess_model=_StubChatRouterLLM(mode="tool"),
        min_relevant=5,
    )
    sigs2 = [
        s
        async for s in rt_tool.stream(
            run_id=rid2,
            user_input=None,
            user_message="Scout Data Analyst roles in London",
            resume=None,
            emitter=EventEmitter(run_id=rid2, bus=bus2),
        )
    ]
    assert sigs2[-1].kind == "completed"
    assert sigs2[-1].brief is not None
    evs2 = []
    while not q2.empty():
        evs2.append(q2.get_nowait())
    assert any(e.type == "tool.call.started" and e.data.name == "start_market_scout" for e in evs2)
    assert any(e.type == "brief.ready" for e in evs2)


@pytest.mark.asyncio
async def test_byok_mode_boots_without_server_keys_and_never_persists_user_keys() -> None:
    cfg = Settings(
        _env_file=None,  # type: ignore[call-arg]
        allow_client_keys=True,
        require_auth=False,
        agent_mode="live",
        jobs_api_mode="replay",
    )
    pool = _B4FakePool()
    db = _B4FakeDB(pool)
    rt = LangGraphRuntime(
        settings=cfg,
        adzuna_client=AdzunaClient(mode="replay"),
        assess_model=_StubChatRouterLLM(mode="tool"),
        min_relevant=5,
    )
    app = create_app(
        cfg,
        db_resources=db,  # type: ignore[arg-type]
        runtime=rt,
        connect_db=False,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        ready = await client.get("/readyz")
        assert ready.status_code == 200
        assert ready.json()["allow_client_keys"] is True

        cid = (
            await client.post("/api/conversations", json={"message": "Data Analyst in London"})
        ).json()["id"]

        missing = await client.post(
            f"/api/conversations/{cid}/runs",
            json={"message": "Data Analyst in London", "idempotency_key": "byok-missing"},
        )
        assert missing.status_code == 422
        assert missing.json()["error"]["code"] == "missing_api_keys"

        ok = await client.post(
            f"/api/conversations/{cid}/runs",
            json={"message": "Data Analyst in London", "idempotency_key": "byok-ok"},
            headers={
                "X-Groq-API-Key": "gsk_client_secret_999",
                "X-Adzuna-App-ID": "client_adzuna_id_888",
                "X-Adzuna-App-Key": "client_adzuna_key_777",
            },
        )
        assert ok.status_code == 202
        run_id = ok.json()["run_id"]
        for _ in range(50):
            snap = (await client.get(f"/api/runs/{run_id}")).json()
            if snap["status"] == "completed":
                break
            await asyncio.sleep(0.02)

        dumped = json.dumps(
            {"runs": pool.runs, "events": pool.events, "briefs": pool.briefs},
            default=str,
        )
        assert "gsk_client_secret_999" not in dumped
        assert "client_adzuna_id_888" not in dumped
        assert "client_adzuna_key_777" not in dumped
    await app.state.run_manager.shutdown(grace_seconds=1.0)


@pytest.mark.asyncio
async def test_approve_plan_default_true_pauses_and_resumes() -> None:
    cfg = Settings(
        _env_file=None,  # type: ignore[call-arg]
        groq_api_key=SecretStr("gsk_test"),
        adzuna_app_id=SecretStr("adzuna_id"),
        adzuna_app_key=SecretStr("adzuna_key"),
        agent_mode="simulated",
        jobs_api_mode="replay",
    )
    assert cfg.approve_plan is True

    rt = LangGraphRuntime(settings=cfg, adzuna_client=AdzunaClient(mode="replay"), min_relevant=5)
    bus = InProcessEventBus()
    rid = str(uuid.uuid4())
    emitter = EventEmitter(run_id=rid, bus=bus)

    first_signals = [
        s
        async for s in rt.stream(
            run_id=rid,
            user_input=HiringRequest(role="Data Analyst", location="London"),
            resume=None,
            emitter=emitter,
        )
    ]
    assert first_signals[-1].kind == "interrupt"
    assert first_signals[-1].interrupt_kind == "approve_plan"

    resumed_signals = [
        s
        async for s in rt.stream(
            run_id=rid,
            user_input=None,
            resume={"approved": True},
            emitter=emitter,
        )
    ]
    assert resumed_signals[-1].kind == "completed"
    assert resumed_signals[-1].brief is not None

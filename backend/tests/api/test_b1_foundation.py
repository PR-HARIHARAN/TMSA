"""B1 Foundation tests: JWT auth, uniform errors, security headers, health, and RLS isolation."""

from __future__ import annotations

import os
import time
import uuid
from typing import Any

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from talent_scout.api.auth import JWTVerifier
from talent_scout.api.main import create_app
from talent_scout.api.repositories import deterministic_conversation_title
from talent_scout.config import Settings


def _test_settings(
    *,
    jwt_secret: str = "test-secret-key-at-least-32-bytes-long",
    require_auth: bool = False,
) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        groq_api_key=SecretStr("gsk_test"),
        adzuna_app_id=SecretStr("test_id"),
        adzuna_app_key=SecretStr("test_key"),
        agent_mode="simulated",
        jobs_api_mode="replay",
        require_auth=require_auth,
        supabase_jwt_mode="hs256",
        supabase_jwt_secret=SecretStr(jwt_secret),
        database_url=SecretStr(""),
    )


def _make_token(
    *,
    user_id: str,
    secret: str = "test-secret-key-at-least-32-bytes-long",
    is_anonymous: bool = False,
    exp_offset: int = 3600,
) -> str:
    now = int(time.time())
    payload = {
        "sub": user_id,
        "aud": "authenticated",
        "role": "authenticated",
        "is_anonymous": is_anonymous,
        "iat": now,
        "exp": now + exp_offset,
    }
    return jwt.encode(payload, secret, algorithm="HS256")


class _FakeDB:
    def __init__(self, *, healthy: bool = True) -> None:
        self.healthy = healthy
        self.pool: Any = _FakePool()

    async def ping(self) -> bool:
        return self.healthy

    async def close(self) -> None:
        return None


class _FakeCursor:
    def __init__(self, row: dict[str, Any] | None = None) -> None:
        self._row = row

    async def fetchone(self) -> dict[str, Any] | None:
        return self._row

    async def fetchall(self) -> list[dict[str, Any]]:
        return [self._row] if self._row else []


class _FakeConn:
    def __init__(self, store: dict[str, dict[str, Any]]) -> None:
        self._store = store

    async def __aenter__(self) -> _FakeConn:
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    async def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _FakeCursor:
        sql_low = sql.lower()
        if "count(*)" in sql_low:
            return _FakeCursor({"cnt": 2})
        if "insert into conversations" in sql_low:
            cid = uuid.uuid4()
            row = {
                "id": str(cid),
                "user_id": str(params[0]),
                "title": params[1],
                "archived": False,
                "created_at": "2026-12-12T00:00:00Z",
                "updated_at": "2026-12-12T00:00:00Z",
            }
            self._store[str(cid)] = row
            return _FakeCursor(row)
        if "delete from conversations" in sql_low:
            cid_str, uid_str = str(params[0]), str(params[1])
            found_row = self._store.get(cid_str)
            if found_row and found_row["user_id"] == uid_str:
                self._store.pop(cid_str, None)
                return _FakeCursor({"id": cid_str})
            return _FakeCursor(None)
        if "update conversations" in sql_low:
            cid_str, uid_str = str(params[2]), str(params[3])
            target_row = self._store.get(cid_str)
            if target_row and target_row["user_id"] == uid_str:
                if params[0] is not None:
                    target_row["title"] = params[0]
                if params[1] is not None:
                    target_row["archived"] = params[1]
                return _FakeCursor(target_row)
            return _FakeCursor(None)
        return _FakeCursor(None)


class _FakePool:
    def __init__(self) -> None:
        self._store: dict[str, dict[str, Any]] = {}

    def connection(self) -> _FakeConn:
        return _FakeConn(self._store)


def test_healthz_and_readyz_and_security_headers() -> None:
    app_no_db = create_app(_test_settings(), connect_db=False)
    with TestClient(app_no_db) as client:
        r_health = client.get("/healthz")
        assert r_health.status_code == 200
        assert r_health.json() == {"status": "ok"}
        assert r_health.headers["X-Content-Type-Options"] == "nosniff"
        assert r_health.headers["X-Frame-Options"] == "DENY"
        assert "X-Request-ID" in r_health.headers

        r_ready = client.get("/readyz")
        assert r_ready.status_code == 503
        assert r_ready.json()["error"]["code"] == "not_ready"

    app_with_db = create_app(_test_settings(), db_resources=_FakeDB(), connect_db=False)  # type: ignore[arg-type]
    with TestClient(app_with_db) as client:
        r_ready_ok = client.get("/readyz")
        assert r_ready_ok.status_code == 200
        assert r_ready_ok.json()["database"] == "ok"


def test_open_access_without_auth_by_default() -> None:
    app = create_app(_test_settings(require_auth=False), db_resources=_FakeDB(), connect_db=False)  # type: ignore[arg-type]
    client_id = str(uuid.uuid4())
    with TestClient(app) as client:
        r_me = client.get("/api/me")
        assert r_me.status_code == 200
        assert r_me.json()["daily_run_limit"] == 100

        r_scoped = client.get("/api/me", headers={"X-Client-ID": client_id})
        assert r_scoped.status_code == 200
        assert r_scoped.json()["user_id"] == client_id


def test_jwt_auth_rejects_missing_expired_and_enforces_anonymous_quota() -> None:
    app = create_app(_test_settings(require_auth=True), db_resources=_FakeDB(), connect_db=False)  # type: ignore[arg-type]
    uid = str(uuid.uuid4())
    anon_token = _make_token(user_id=uid, is_anonymous=True)
    reg_token = _make_token(user_id=uid, is_anonymous=False)
    expired_token = _make_token(user_id=uid, exp_offset=-60)

    with TestClient(app) as client:
        assert client.get("/api/me").status_code == 401
        assert client.get("/api/me", headers={"Authorization": "Bearer garbage"}).status_code == 401
        r_exp = client.get("/api/me", headers={"Authorization": f"Bearer {expired_token}"})
        assert r_exp.status_code == 401
        assert r_exp.json()["error"]["code"] == "token_expired"

        r_anon = client.get("/api/me", headers={"Authorization": f"Bearer {anon_token}"})
        assert r_anon.status_code == 200
        assert r_anon.json()["is_anonymous"] is True
        assert r_anon.json()["daily_run_limit"] == 10

        r_reg = client.get("/api/me", headers={"Authorization": f"Bearer {reg_token}"})
        assert r_reg.status_code == 200
        assert r_reg.json()["daily_run_limit"] == 100


def test_cross_user_isolation_prevents_user_b_from_modifying_user_a_conversation() -> None:
    app = create_app(_test_settings(), db_resources=_FakeDB(), connect_db=False)  # type: ignore[arg-type]
    user_a = str(uuid.uuid4())
    user_b = str(uuid.uuid4())
    tok_a = _make_token(user_id=user_a)
    tok_b = _make_token(user_id=user_b)

    with TestClient(app) as client:
        created = client.post(
            "/api/conversations",
            json={"role": "Data Analyst", "location": "Bangalore"},
            headers={"Authorization": f"Bearer {tok_a}"},
        )
        assert created.status_code == 201
        cid = created.json()["id"]
        assert created.json()["title"] == "Data Analyst — Bangalore"

        # User B cannot rename or delete User A's conversation
        r_patch = client.patch(
            f"/api/conversations/{cid}",
            json={"title": "Hijacked"},
            headers={"Authorization": f"Bearer {tok_b}"},
        )
        assert r_patch.status_code == 404

        r_del = client.delete(
            f"/api/conversations/{cid}",
            headers={"Authorization": f"Bearer {tok_b}"},
        )
        assert r_del.status_code == 404


def test_deterministic_conversation_title_and_verifier_jwks_config() -> None:
    assert deterministic_conversation_title("  Data   Analyst ", " Bangalore ") == (
        "Data Analyst — Bangalore"
    )
    verifier = JWTVerifier(_test_settings())
    assert verifier.mode == "hs256"


@pytest.mark.asyncio
async def test_postgres_rls_isolation_when_database_url_configured() -> None:
    dsn = os.getenv("DATABASE_URL", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL not set; skipping live Postgres RLS test")

    from talent_scout.api.db import open_database

    cfg = _test_settings()
    cfg = cfg.model_copy(update={"database_url": SecretStr(dsn)})
    db = await open_database(cfg, run_checkpointer_setup=False)
    user_a = uuid.uuid4()
    user_b = uuid.uuid4()
    try:
        async with db.pool.connection() as conn:
            cur = await conn.execute(
                "INSERT INTO conversations (user_id, title) VALUES (%s, %s) RETURNING id",
                (user_a, "RLS Test"),
            )
            row = await cur.fetchone()
            assert row is not None
            conv_id = row["id"]

            # Switch into authenticated role with User B's JWT claims to verify RLS blocks read
            await conn.execute("BEGIN")
            await conn.execute("SET LOCAL ROLE authenticated")
            await conn.execute(
                "SELECT set_config('request.jwt.claim.sub', %s, true)",
                (str(user_b),),
            )
            r_cur = await conn.execute(
                "SELECT id FROM conversations WHERE id = %s",
                (conv_id,),
            )
            assert await r_cur.fetchone() is None
            await conn.execute("ROLLBACK")

            # Clean up
            await conn.execute("DELETE FROM conversations WHERE id = %s", (conv_id,))
    finally:
        await db.close()

"""FastAPI application entrypoint, lifespan management, security middleware, and B1 routes."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated, Any
from uuid import UUID

import structlog
from fastapi import Depends, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, model_validator

from talent_scout.api.auth import AuthenticatedUser, JWTVerifier, get_current_user
from talent_scout.api.db import DatabaseResources, open_database
from talent_scout.api.errors import APIError, json_error, register_exception_handlers
from talent_scout.api.event_bus import (
    EventBusProtocol,
    InProcessEventBus,
    PostgresEventStore,
)
from talent_scout.api.globals import NODE_METADATA, TOOL_REGISTRY, SharedResources
from talent_scout.api.langgraph_runtime import LangGraphRuntime
from talent_scout.api.repositories import (
    ConversationRepository,
    RunRepository,
    deterministic_conversation_title,
)
from talent_scout.api.run_manager import PerKeyRateLimiter, RunManager
from talent_scout.api.runtime import AgentRuntime, SimulatedRuntime
from talent_scout.api.stream import build_sse_response, resolve_after_seq
from talent_scout.config import Settings, load_settings
from talent_scout.logging import configure_logging
from talent_scout.models.request import HiringRequest


class ConversationCreateRequest(BaseModel):
    role: str = Field(default="", max_length=200)
    location: str = Field(default="", max_length=200)
    message: str | None = Field(default=None, max_length=500)
    title: str | None = Field(default=None, max_length=120)


class ConversationPatchRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    archived: bool | None = None


class CreateRunRequest(BaseModel):
    request: HiringRequest | None = None
    message: str | None = Field(default=None, min_length=1, max_length=2000)
    options: dict[str, Any] | None = None
    idempotency_key: str = Field(..., min_length=1, max_length=128)

    @model_validator(mode="after")
    def _ensure_request_or_message(self) -> CreateRunRequest:
        if self.request is None and not (self.message and self.message.strip()):
            raise ValueError("Either 'message' or 'request' must be provided.")
        return self


class ResumeRunRequest(BaseModel):
    interrupt_id: UUID
    value: dict[str, Any]


class RetryRunRequest(BaseModel):
    idempotency_key: str = Field(..., min_length=1, max_length=128)


def create_app(
    settings: Settings | None = None,
    *,
    db_resources: DatabaseResources | None = None,
    event_bus: EventBusProtocol | None = None,
    runtime: AgentRuntime | None = None,
    run_manager: RunManager | None = None,
    heartbeat_interval_s: float = 15.0,
    connect_db: bool = True,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = settings if settings is not None else load_settings()
    configure_logging(cfg.log_level)
    bus = event_bus if event_bus is not None else InProcessEventBus()
    shared = SharedResources()
    active_runtime: AgentRuntime = (
        runtime
        if runtime is not None
        else (
            LangGraphRuntime(
                settings=cfg,
                checkpointer=db_resources.checkpointer if db_resources is not None else None,
                shared=shared,
            )
            if cfg.agent_mode == "live"
            else SimulatedRuntime()
        )
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = cfg
        app.state.jwt_verifier = JWTVerifier(cfg)
        app.state.event_bus = bus
        app.state.heartbeat_interval_s = heartbeat_interval_s
        app.state.db = db_resources
        app.state.shared = shared
        app.state.runtime = active_runtime
        owns_db = False

        if app.state.db is None and connect_db and cfg.database_url.get_secret_value().strip():
            app.state.db = await open_database(cfg, run_checkpointer_setup=False)
            owns_db = True

        if runtime is None and cfg.agent_mode == "live" and app.state.db is not None:
            app.state.runtime = LangGraphRuntime(
                settings=cfg,
                checkpointer=app.state.db.checkpointer,
                shared=shared,
            )

        if app.state.run_manager is None and app.state.db is not None:
            mgr = RunManager(
                settings=cfg,
                pool=app.state.db.pool,
                bus=bus,
                runtime=app.state.runtime,
            )
            await mgr.startup_recovery()
            app.state.run_manager = mgr

        try:
            yield
        finally:
            if app.state.run_manager is not None:
                await app.state.run_manager.shutdown(grace_seconds=5.0)
            if owns_db and app.state.db is not None:
                await app.state.db.close()

    app = FastAPI(
        title="Talent Market Scout Agent API",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.jwt_verifier = JWTVerifier(cfg)
    app.state.event_bus = bus
    app.state.heartbeat_interval_s = heartbeat_interval_s
    app.state.db = db_resources
    app.state.runtime = active_runtime
    app.state.ip_limiter = PerKeyRateLimiter(max_requests=60, window_seconds=60.0)
    app.state.user_limiter = PerKeyRateLimiter(max_requests=30, window_seconds=60.0)
    app.state.run_manager = (
        run_manager
        if run_manager is not None
        else (
            RunManager(
                settings=cfg,
                pool=db_resources.pool,
                bus=bus,
                runtime=active_runtime,
            )
            if db_resources is not None
            else None
        )
    )
    register_exception_handlers(app)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_allow_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Last-Event-ID",
            "X-Adzuna-App-ID",
            "X-Adzuna-App-Key",
            "X-Client-ID",
            "X-Groq-API-Key",
            "X-Groq-API-Keys",
            "X-Request-ID",
        ],
    )

    @app.middleware("http")
    async def _request_context_and_security_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = req_id
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=req_id)

        content_length = request.headers.get("content-length")
        if (
            content_length
            and content_length.isdigit()
            and int(content_length) > cfg.max_request_body_bytes
        ):
            return json_error(
                413,
                "payload_too_large",
                f"Request body exceeds {cfg.max_request_body_bytes} bytes.",
                request_id=req_id,
            )

        response = await call_next(request)
        response.headers["X-Request-ID"] = req_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    def _require_db(request: Request) -> DatabaseResources:
        db: DatabaseResources | None = getattr(request.app.state, "db", None)
        if db is None:
            raise APIError(
                status_code=503,
                code="db_unavailable",
                message="Database connection pool is not initialized.",
                retryable=True,
            )
        return db

    def _require_manager(request: Request) -> RunManager:
        mgr: RunManager | None = getattr(request.app.state, "run_manager", None)
        if mgr is None:
            raise APIError(
                status_code=503,
                code="run_manager_unavailable",
                message="RunManager is not initialized.",
                retryable=True,
            )
        return mgr

    def _check_rate_limits(request: Request, user: AuthenticatedUser) -> None:
        client_ip = request.client.host if request.client else "unknown"
        request.app.state.ip_limiter.check(client_ip)
        request.app.state.user_limiter.check(str(user.user_id))

    def _extract_user_credentials(request: Request) -> dict[str, str] | None:
        groq_key = (request.headers.get("X-Groq-API-Key") or "").strip()
        groq_keys = (request.headers.get("X-Groq-API-Keys") or "").strip()
        app_id = (request.headers.get("X-Adzuna-App-ID") or "").strip()
        app_key = (request.headers.get("X-Adzuna-App-Key") or "").strip()
        creds: dict[str, str] = {}
        if groq_key:
            creds["groq_api_key"] = groq_key
        if groq_keys:
            creds["groq_api_keys"] = groq_keys
        if app_id:
            creds["adzuna_app_id"] = app_id
        if app_key:
            creds["adzuna_app_key"] = app_key
        return creds or None

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def readyz(request: Request) -> dict[str, Any]:
        db: DatabaseResources | None = getattr(request.app.state, "db", None)
        if db is None:
            raise APIError(
                status_code=503,
                code="not_ready",
                message="Database pool is not ready.",
                retryable=True,
            )
        try:
            ok = await db.ping()
        except Exception as exc:
            raise APIError(
                status_code=503,
                code="not_ready",
                message="Database ping failed.",
                retryable=True,
            ) from exc
        if not ok:
            raise APIError(
                status_code=503,
                code="not_ready",
                message="Database ping returned non-ok.",
                retryable=True,
            )
        return {
            "status": "ready",
            "database": "ok",
            "agent_mode": cfg.agent_mode,
            "allow_client_keys": cfg.allow_client_keys,
        }

    @app.get("/api/me")
    async def get_me(
        request: Request,
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    ) -> dict[str, Any]:
        db = _require_db(request)
        runs_repo = RunRepository(db.pool)
        used_today = await runs_repo.count_daily_runs(user_id=user.user_id)
        return {
            "user_id": str(user.user_id),
            "is_anonymous": user.is_anonymous,
            "role": user.role,
            "daily_run_limit": user.daily_run_limit,
            "daily_runs_used": used_today,
            "daily_runs_remaining": max(0, user.daily_run_limit - used_today),
        }

    @app.post("/api/conversations", status_code=201)
    async def create_conversation(
        body: ConversationCreateRequest,
        request: Request,
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    ) -> dict[str, Any]:
        db = _require_db(request)
        repo = ConversationRepository(db.pool)
        title = (
            body.title.strip()
            if body.title and body.title.strip()
            else (
                body.message.strip()[:80]
                if body.message and body.message.strip()
                else deterministic_conversation_title(body.role, body.location)
            )
        )
        return await repo.create(user_id=user.user_id, title=title)

    @app.get("/api/conversations")
    async def list_conversations(
        request: Request,
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
        limit: int = 20,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        db = _require_db(request)
        repo = ConversationRepository(db.pool)
        items = await repo.list_for_user(
            user_id=user.user_id,
            limit=limit,
            cursor_updated_at=cursor,
        )
        next_cursor = (
            str(items[-1]["updated_at"]) if len(items) == min(max(limit, 1), 100) else None
        )
        return {"items": items, "next_cursor": next_cursor}

    @app.patch("/api/conversations/{conversation_id}")
    async def patch_conversation(
        conversation_id: UUID,
        body: ConversationPatchRequest,
        request: Request,
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    ) -> dict[str, Any]:
        db = _require_db(request)
        repo = ConversationRepository(db.pool)
        updated = await repo.update(
            conversation_id=conversation_id,
            user_id=user.user_id,
            title=body.title,
            archived=body.archived,
        )
        if updated is None:
            raise APIError(
                status_code=404,
                code="conversation_not_found",
                message="Conversation not found.",
            )
        return updated

    @app.delete("/api/conversations/{conversation_id}", status_code=204)
    async def delete_conversation(
        conversation_id: UUID,
        request: Request,
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    ) -> Response:
        db = _require_db(request)
        repo = ConversationRepository(db.pool)
        deleted = await repo.delete(conversation_id=conversation_id, user_id=user.user_id)
        if not deleted:
            raise APIError(
                status_code=404,
                code="conversation_not_found",
                message="Conversation not found.",
            )
        return Response(status_code=204)

    @app.get("/api/conversations/{conversation_id}")
    async def get_conversation_detail(
        conversation_id: UUID,
        request: Request,
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    ) -> dict[str, Any]:
        db = _require_db(request)
        conv_repo = ConversationRepository(db.pool)
        conv = await conv_repo.get(conversation_id=conversation_id, user_id=user.user_id)
        if conv is None:
            raise APIError(
                status_code=404,
                code="conversation_not_found",
                message="Conversation not found.",
            )
        run_repo = RunRepository(db.pool)
        messages = await run_repo.list_messages(
            conversation_id=conversation_id, user_id=user.user_id
        )
        runs = await run_repo.list_runs_for_conversation(
            conversation_id=conversation_id, user_id=user.user_id
        )
        return {"conversation": conv, "messages": messages, "runs": runs}

    @app.post("/api/conversations/{conversation_id}/runs", status_code=202)
    async def create_run(
        conversation_id: UUID,
        body: CreateRunRequest,
        request: Request,
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    ) -> dict[str, Any]:
        _check_rate_limits(request, user)
        mgr = _require_manager(request)
        run, _ = await mgr.create_and_start_run(
            conversation_id=conversation_id,
            user=user,
            hiring_request=body.request,
            user_message=body.message,
            chat_options=body.options,
            user_credentials=_extract_user_credentials(request),
            idempotency_key=body.idempotency_key,
        )
        rid = str(run["id"])
        return {
            "run_id": rid,
            "status": run["status"],
            "stream_url": f"/api/runs/{rid}/stream",
        }

    @app.get("/api/runs/{run_id}")
    async def get_run_detail(
        run_id: UUID,
        request: Request,
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    ) -> dict[str, Any]:
        db = _require_db(request)
        run_repo = RunRepository(db.pool)
        run = await run_repo.get_run(run_id=run_id, user_id=user.user_id)
        if run is None:
            raise APIError(status_code=404, code="run_not_found", message="Run not found.")
        pending_int = await run_repo.get_pending_interrupt(run_id=run_id, user_id=user.user_id)
        return {
            "id": str(run["id"]),
            "conversation_id": str(run["conversation_id"]),
            "status": run["status"],
            "request": run["request"],
            "usage": run.get("usage") or {},
            "error": run.get("error"),
            "pending_interrupt": pending_int,
            "created_at": run.get("created_at"),
            "started_at": run.get("started_at"),
            "finished_at": run.get("finished_at"),
        }

    @app.post("/api/runs/{run_id}/resume")
    async def resume_run_endpoint(
        run_id: UUID,
        body: ResumeRunRequest,
        request: Request,
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    ) -> dict[str, Any]:
        _check_rate_limits(request, user)
        mgr = _require_manager(request)
        return await mgr.resume_run(
            run_id=run_id,
            user=user,
            interrupt_id=body.interrupt_id,
            value=body.value,
            user_credentials=_extract_user_credentials(request),
        )

    @app.post("/api/runs/{run_id}/cancel")
    async def cancel_run_endpoint(
        run_id: UUID,
        request: Request,
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    ) -> dict[str, Any]:
        mgr = _require_manager(request)
        run = await mgr.cancel_run(run_id=run_id, user=user)
        return {"run_id": str(run["id"]), "status": run["status"]}

    @app.post("/api/runs/{run_id}/retry", status_code=202)
    async def retry_run_endpoint(
        run_id: UUID,
        body: RetryRunRequest,
        request: Request,
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    ) -> dict[str, Any]:
        _check_rate_limits(request, user)
        mgr = _require_manager(request)
        run, _ = await mgr.retry_run(
            run_id=run_id,
            user=user,
            idempotency_key=body.idempotency_key,
            user_credentials=_extract_user_credentials(request),
        )
        rid = str(run["id"])
        return {
            "run_id": rid,
            "status": run["status"],
            "parent_run_id": str(run_id),
            "stream_url": f"/api/runs/{rid}/stream",
        }

    @app.get("/api/runs/{run_id}/events")
    async def list_run_events(
        run_id: UUID,
        request: Request,
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
        after_seq: int = 0,
        limit: int = 200,
    ) -> dict[str, Any]:
        db = _require_db(request)
        runs_repo = RunRepository(db.pool)
        run = await runs_repo.get_run(run_id=run_id, user_id=user.user_id)
        if run is None:
            raise APIError(status_code=404, code="run_not_found", message="Run not found.")
        store = PostgresEventStore(db.pool)
        items = await store.fetch_events(
            run_id=run_id,
            user_id=user.user_id,
            after_seq=max(after_seq, 0),
            limit=limit,
        )
        return {"run_id": str(run_id), "items": items}

    @app.get("/api/runs/{run_id}/stream")
    async def stream_run_events(
        run_id: UUID,
        request: Request,
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
        after_seq: int | None = None,
    ) -> Response:
        db = _require_db(request)
        runs_repo = RunRepository(db.pool)
        run = await runs_repo.get_run(run_id=run_id, user_id=user.user_id)
        if run is None:
            raise APIError(status_code=404, code="run_not_found", message="Run not found.")
        resolved_after = resolve_after_seq(request, after_seq)
        store = PostgresEventStore(db.pool)
        return build_sse_response(
            request=request,
            run_id=run_id,
            user_id=user.user_id,
            run_status=str(run.get("status", "running")),
            after_seq=resolved_after,
            bus=request.app.state.event_bus,
            event_store=store,
            heartbeat_interval_s=float(request.app.state.heartbeat_interval_s),
        )

    @app.get("/api/runs/{run_id}/brief")
    async def download_brief(
        run_id: UUID,
        request: Request,
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
        format: str = "json",
    ) -> Response:
        db = _require_db(request)
        run_repo = RunRepository(db.pool)
        row = await run_repo.get_brief(run_id=run_id, user_id=user.user_id)
        if row is None:
            raise APIError(status_code=404, code="brief_not_found", message="Brief not ready.")
        if format == "md":
            return Response(
                content=str(row["markdown"]),
                media_type="text/markdown; charset=utf-8",
                headers={
                    "Content-Disposition": f'attachment; filename="brief-{run_id}.md"',
                },
            )
        if format != "json":
            raise APIError(
                status_code=422,
                code="invalid_format",
                message="Supported formats are 'json' and 'md'.",
            )
        import json

        return Response(
            content=json.dumps({"brief": row["brief"], "stats": row["stats"]}, default=str),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="brief-{run_id}.json"',
            },
        )

    @app.get("/api/runs/{run_id}/postings")
    async def list_run_postings(
        run_id: UUID,
        request: Request,
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
        relevant: bool | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        db = _require_db(request)
        run_repo = RunRepository(db.pool)
        run = await run_repo.get_run(run_id=run_id, user_id=user.user_id)
        if run is None:
            raise APIError(status_code=404, code="run_not_found", message="Run not found.")
        items = await run_repo.list_postings(
            run_id=run_id,
            user_id=user.user_id,
            relevant=relevant,
            cursor=cursor,
            limit=limit,
        )
        bounded = min(max(limit, 1), 200)
        next_cursor = str(items[-1]["posting_id"]) if len(items) == bounded else None
        return {"run_id": str(run_id), "items": items, "next_cursor": next_cursor}

    @app.get("/api/tools")
    async def get_tools_registry(
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    ) -> dict[str, Any]:
        _ = user
        return {"tools": TOOL_REGISTRY, "nodes": NODE_METADATA}

    return app

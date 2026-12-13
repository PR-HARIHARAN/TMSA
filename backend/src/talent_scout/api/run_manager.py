"""Background RunManager for decoupled execution, CAS transitions, resume, and shutdown."""

from __future__ import annotations

import asyncio
import contextlib
import time
import uuid
from collections import defaultdict
from typing import Any
from uuid import UUID

import structlog
from pydantic import ValidationError

from talent_scout.api.auth import AuthenticatedUser
from talent_scout.api.errors import APIError
from talent_scout.api.event_bus import (
    EventBusProtocol,
    EventEmitter,
    EventStoreProtocol,
    EventWriteBuffer,
    PostgresEventStore,
    bind_emitter,
)
from talent_scout.api.repositories import (
    ConversationRepository,
    RunRepository,
    deterministic_conversation_title,
)
from talent_scout.api.runtime import AgentRuntime, RuntimeSignal
from talent_scout.config import Settings
from talent_scout.graph.nodes.approve import PlanApprovalResponse
from talent_scout.logging import get_logger
from talent_scout.models.request import ClarificationResponse, HiringRequest


class PerKeyRateLimiter:
    """Lightweight sliding-window / token-bucket rate limiter per user or IP."""

    def __init__(self, *, max_requests: int = 30, window_seconds: float = 60.0) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, list[float]] = defaultdict(list)

    def check(self, key: str) -> None:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        recent = [t for t in self._hits[key] if t > cutoff]
        if len(recent) >= self.max_requests:
            self._hits[key] = recent
            raise APIError(
                status_code=429,
                code="rate_limited",
                message="Too many requests; please retry shortly.",
                retryable=True,
            )
        recent.append(now)
        self._hits[key] = recent


def validate_resume_value(
    *,
    node: str,
    response_schema: dict[str, Any],
    value: Any,
) -> dict[str, Any]:
    """Validate a resume payload against the stored interrupt schema without losing the run."""
    if not isinstance(value, dict):
        raise APIError(
            status_code=422,
            code="invalid_resume_payload",
            message="Resume value must be a JSON object.",
        )

    title = str(response_schema.get("title", ""))
    try:
        if node == "approve_plan" or title == "PlanApprovalResponse":
            parsed_plan = PlanApprovalResponse.model_validate(value)
            return parsed_plan.model_dump()
        parsed_clarify = ClarificationResponse.model_validate(value)
        return parsed_clarify.model_dump()
    except ValidationError as exc:
        errs = exc.errors()
        loc = ".".join(str(x) for x in errs[0]["loc"]) if errs else ""
        msg = str(errs[0]["msg"]) if errs else "Invalid resume answer"
        raise APIError(
            status_code=422,
            code="invalid_resume_payload",
            message=f"{loc}: {msg}" if loc else msg,
        ) from exc


def _unpack_run_input(
    payload: dict[str, Any],
) -> tuple[HiringRequest | None, str | None, dict[str, Any] | None]:
    if isinstance(payload.get("message"), str) and payload["message"].strip():
        opts = payload.get("options")
        return None, str(payload["message"]).strip(), dict(opts) if isinstance(opts, dict) else None
    return HiringRequest.model_validate(payload), None, None


class RunManager:
    """Owns background run tasks, concurrency gates, heartbeats, and graceful shutdown."""

    def __init__(
        self,
        *,
        settings: Settings,
        pool: Any,
        bus: EventBusProtocol,
        runtime: AgentRuntime,
        event_store: EventStoreProtocol | None = None,
        worker_id: str | None = None,
        heartbeat_interval_s: float = 5.0,
    ) -> None:
        self.settings = settings
        self.pool = pool
        self.bus = bus
        self.runtime = runtime
        self.event_store: EventStoreProtocol = (
            event_store if event_store is not None else PostgresEventStore(pool)
        )
        self.worker_id = worker_id or f"worker-{uuid.uuid4().hex[:8]}"
        self.heartbeat_interval_s = heartbeat_interval_s

        self._global_sem = asyncio.Semaphore(settings.max_concurrent_runs)
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._buffers: dict[str, EventWriteBuffer] = {}
        self._resume_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._shutting_down = False
        self._logger = get_logger("talent_scout.api.run_manager")

    async def startup_recovery(self) -> int:
        """Mark stale running rows from prior crashed processes as interrupted."""
        repo = RunRepository(self.pool)
        count = await repo.mark_stale_runs_interrupted(stale_after_seconds=30)
        if count:
            self._logger.warning("stale_runs_marked_interrupted", count=count)
        return count

    def _validate_live_credentials(self, user_credentials: dict[str, str] | None) -> None:
        if self.settings.agent_mode != "live":
            return
        creds = user_credentials or {}
        has_groq = bool(
            creds.get("groq_api_key", "").strip()
            or creds.get("groq_api_keys", "").strip()
            or self.settings.get_groq_api_keys()
        )
        has_adzuna = bool(
            (
                creds.get("adzuna_app_id", "").strip()
                or self.settings.adzuna_app_id.get_secret_value().strip()
            )
            and (
                creds.get("adzuna_app_key", "").strip()
                or self.settings.adzuna_app_key.get_secret_value().strip()
            )
        )
        if not has_groq or not has_adzuna:
            raise APIError(
                status_code=422,
                code="missing_api_keys",
                message="Please provide your Groq API key and Adzuna App ID and App Key.",
            )

    async def create_and_start_run(
        self,
        *,
        conversation_id: UUID,
        user: AuthenticatedUser,
        hiring_request: HiringRequest | None = None,
        user_message: str | None = None,
        chat_options: dict[str, Any] | None = None,
        user_credentials: dict[str, str] | None = None,
        idempotency_key: str,
        parent_run_id: UUID | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Create a run idempotently, enforce quotas/caps, and launch background execution."""
        if self._shutting_down:
            raise APIError(
                status_code=503,
                code="shutting_down",
                message="Server is shutting down and not accepting new runs.",
                retryable=True,
            )
        if hiring_request is None and not (user_message and user_message.strip()):
            raise APIError(
                status_code=422,
                code="invalid_run_input",
                message="Either 'message' or 'request' is required.",
            )
        self._validate_live_credentials(user_credentials)

        conv_repo = ConversationRepository(self.pool)
        conv = await conv_repo.get(conversation_id=conversation_id, user_id=user.user_id)
        if conv is None:
            raise APIError(
                status_code=404,
                code="conversation_not_found",
                message="Conversation not found.",
            )

        run_repo = RunRepository(self.pool)
        request_payload: dict[str, Any] = (
            hiring_request.model_dump()
            if hiring_request is not None
            else {"message": str(user_message).strip(), "options": dict(chat_options or {})}
        )

        # Idempotent create first so retries of an existing key don't trip active/daily caps
        run, created = await run_repo.create_or_get_idempotent(
            conversation_id=conversation_id,
            user_id=user.user_id,
            request_payload=request_payload,
            idempotency_key=idempotency_key,
            parent_run_id=parent_run_id,
        )
        if not created:
            return run, False

        # Enforce daily quota & per-user active run cap
        daily_used = await run_repo.count_daily_runs(user_id=user.user_id)
        if daily_used > user.daily_run_limit:
            await run_repo.transition_status(
                run_id=UUID(str(run["id"])),
                user_id=user.user_id,
                expected_from=("queued",),
                new_status="failed",
                error={"code": "daily_quota_exceeded", "message": "Daily run quota exceeded."},
            )
            raise APIError(
                status_code=429,
                code="daily_quota_exceeded",
                message=f"Daily run quota ({user.daily_run_limit}) exceeded.",
                retryable=False,
            )

        active_count = await run_repo.count_active_runs(user_id=user.user_id)
        if active_count > self.settings.max_user_concurrent_runs:
            await run_repo.transition_status(
                run_id=UUID(str(run["id"])),
                user_id=user.user_id,
                expected_from=("queued",),
                new_status="failed",
                error={"code": "too_many_active_runs", "message": "Per-user concurrency cap hit."},
            )
            raise APIError(
                status_code=429,
                code="too_many_active_runs",
                message=(
                    f"Maximum {self.settings.max_user_concurrent_runs} "
                    "concurrent active runs allowed."
                ),
                retryable=True,
            )

        # Update conversation title deterministically if default
        if conv.get("title") in {"New conversation", "Talent Search", ""}:
            derived_title = (
                deterministic_conversation_title(hiring_request.role, hiring_request.location)
                if hiring_request is not None
                else (str(user_message).strip()[:80] or "Talent Search")
            )
            await conv_repo.update(
                conversation_id=conversation_id,
                user_id=user.user_id,
                title=derived_title,
            )

        # Persist initial user message
        user_msg_text = (
            f"{hiring_request.role} — {hiring_request.location}"
            if hiring_request is not None
            else str(user_message).strip()
        )
        await run_repo.append_message(
            conversation_id=conversation_id,
            user_id=user.user_id,
            run_id=UUID(str(run["id"])),
            role="user",
            parts=[{"type": "text", "text": user_msg_text}],
        )

        # CAS transition queued -> running and spawn detached background task
        started_run = await run_repo.transition_status(
            run_id=UUID(str(run["id"])),
            user_id=user.user_id,
            expected_from=("queued",),
            new_status="running",
            worker_id=self.worker_id,
        )
        if started_run is not None:
            self._spawn_task(
                run=started_run,
                user_id=user.user_id,
                hiring_request=hiring_request,
                user_message=user_message,
                chat_options=chat_options,
                user_credentials=user_credentials,
                resume_value=None,
            )
            return started_run, True

        return run, False

    async def resume_run(
        self,
        *,
        run_id: UUID,
        user: AuthenticatedUser,
        interrupt_id: UUID,
        value: Any,
        user_credentials: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Validate, idempotently resolve an interrupt, and launch background continuation."""
        if self._shutting_down:
            raise APIError(
                status_code=503,
                code="shutting_down",
                message="Server is shutting down.",
                retryable=True,
            )

        lock = self._resume_locks[str(run_id)]
        async with lock:
            repo = RunRepository(self.pool)
            run = await repo.get_run(run_id=run_id, user_id=user.user_id)
            if run is None:
                raise APIError(status_code=404, code="run_not_found", message="Run not found.")

            interrupt_row = await repo.get_interrupt(
                interrupt_id=interrupt_id,
                run_id=run_id,
                user_id=user.user_id,
            )
            if interrupt_row is None:
                raise APIError(
                    status_code=404,
                    code="interrupt_not_found",
                    message="Interrupt not found.",
                )

            # Validate payload against schema BEFORE mutating any state
            validated_value = validate_resume_value(
                node=str(interrupt_row.get("node", "")),
                response_schema=dict(interrupt_row.get("response_schema") or {}),
                value=value,
            )

            # Idempotency check if already resolved
            if interrupt_row["status"] == "resolved":
                stored_answer = interrupt_row.get("answer")
                if stored_answer == validated_value:
                    return {
                        "run_id": str(run_id),
                        "status": run["status"],
                        "interrupt_id": str(interrupt_id),
                        "idempotent": True,
                    }
                raise APIError(
                    status_code=409,
                    code="interrupt_conflict",
                    message="Interrupt was already resolved with a different answer.",
                )

            if interrupt_row["status"] != "pending":
                raise APIError(
                    status_code=409,
                    code="interrupt_expired",
                    message=(
                        f"Interrupt is in state {interrupt_row['status']!r} and cannot be resumed."
                    ),
                )

            resolved = await repo.resolve_interrupt(
                interrupt_id=interrupt_id,
                run_id=run_id,
                user_id=user.user_id,
                answer=validated_value,
            )
            if resolved is None:
                raise APIError(
                    status_code=409,
                    code="interrupt_conflict",
                    message="Concurrent resume detected.",
                )

            resumed_run = await repo.transition_status(
                run_id=run_id,
                user_id=user.user_id,
                expected_from=("awaiting_input", "interrupted"),
                new_status="running",
                worker_id=self.worker_id,
            )
            if resumed_run is None:
                raise APIError(
                    status_code=409,
                    code="invalid_run_state",
                    message=f"Run is in state {run['status']!r} and cannot be resumed.",
                )

            hiring_request, user_msg, chat_opts = _unpack_run_input(dict(run["request"]))
            resume_payload = {**validated_value, "interrupt_id": str(interrupt_id)}
            self._spawn_task(
                run=resumed_run,
                user_id=user.user_id,
                hiring_request=hiring_request,
                user_message=user_msg,
                chat_options=chat_opts,
                user_credentials=user_credentials,
                resume_value=resume_payload,
            )
            return {
                "run_id": str(run_id),
                "status": "running",
                "interrupt_id": str(interrupt_id),
                "idempotent": False,
            }

    async def cancel_run(self, *, run_id: UUID, user: AuthenticatedUser) -> dict[str, Any]:
        """Cancel a queued, running, or awaiting_input run cleanly."""
        repo = RunRepository(self.pool)
        run = await repo.get_run(run_id=run_id, user_id=user.user_id)
        if run is None:
            raise APIError(status_code=404, code="run_not_found", message="Run not found.")

        run_key = str(run_id)
        task = self._tasks.get(run_key)
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

        updated = await repo.transition_status(
            run_id=run_id,
            user_id=user.user_id,
            expected_from=("queued", "running", "awaiting_input", "interrupted"),
            new_status="cancelled",
        )
        if updated is None:
            latest = await repo.get_run(run_id=run_id, user_id=user.user_id)
            return latest or run

        # If task wasn't running (e.g. awaiting_input), emit cancellation events directly
        if task is None:
            initial_seq = await self._get_initial_seq(run_id)
            buf = EventWriteBuffer(user_id=user.user_id, store=self.event_store)
            emitter = EventEmitter(
                run_id=run_key,
                bus=self.bus,
                write_buffer=buf,
                initial_seq=initial_seq,
            )
            await emitter.emit("run.status", {"status": "cancelled", "reason": "User cancelled"})
            await emitter.emit("run.completed", {"status": "cancelled", "duration_ms": 0.0})
            await buf.close()

        return updated

    async def retry_run(
        self,
        *,
        run_id: UUID,
        user: AuthenticatedUser,
        idempotency_key: str,
        user_credentials: dict[str, str] | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Start a new run using the original run's HiringRequest, linking parent_run_id."""
        repo = RunRepository(self.pool)
        orig = await repo.get_run(run_id=run_id, user_id=user.user_id)
        if orig is None:
            raise APIError(status_code=404, code="run_not_found", message="Run not found.")
        req, user_msg, chat_opts = _unpack_run_input(dict(orig["request"]))
        return await self.create_and_start_run(
            conversation_id=UUID(str(orig["conversation_id"])),
            user=user,
            hiring_request=req,
            user_message=user_msg,
            chat_options=chat_opts,
            user_credentials=user_credentials,
            idempotency_key=idempotency_key,
            parent_run_id=run_id,
        )

    async def _get_initial_seq(self, run_id: UUID) -> int:
        if isinstance(self.event_store, PostgresEventStore):
            return await self.event_store.get_max_seq(run_id)
        get_max = getattr(self.event_store, "get_max_seq", None)
        if callable(get_max):
            res = get_max(run_id)
            if asyncio.iscoroutine(res):
                return int(await res)
            return int(res)
        return 0

    def _spawn_task(
        self,
        *,
        run: dict[str, Any],
        user_id: UUID,
        hiring_request: HiringRequest | None,
        resume_value: Any | None,
        user_message: str | None = None,
        chat_options: dict[str, Any] | None = None,
        user_credentials: dict[str, str] | None = None,
    ) -> None:
        run_key = str(run["id"])
        task = asyncio.create_task(
            self._execute_run(
                run_id=UUID(run_key),
                conversation_id=UUID(str(run["conversation_id"])),
                user_id=user_id,
                hiring_request=hiring_request,
                user_message=user_message,
                chat_options=chat_options,
                user_credentials=user_credentials,
                resume_value=resume_value,
            ),
            name=f"run-{run_key}",
        )
        self._tasks[run_key] = task
        task.add_done_callback(lambda _: self._tasks.pop(run_key, None))

    async def _execute_run(
        self,
        *,
        run_id: UUID,
        conversation_id: UUID,
        user_id: UUID,
        hiring_request: HiringRequest | None,
        resume_value: Any | None,
        user_message: str | None = None,
        chat_options: dict[str, Any] | None = None,
        user_credentials: dict[str, str] | None = None,
    ) -> None:
        run_key = str(run_id)
        repo = RunRepository(self.pool)
        initial_seq = await self._get_initial_seq(run_id)
        buf = EventWriteBuffer(user_id=user_id, store=self.event_store)
        buf.start()
        self._buffers[run_key] = buf

        emitter = EventEmitter(
            run_id=run_key,
            bus=self.bus,
            write_buffer=buf,
            initial_seq=initial_seq,
        )
        token = bind_emitter(emitter)
        structlog.contextvars.bind_contextvars(
            run_id=run_key,
            user_id=str(user_id),
            conversation_id=str(conversation_id),
        )

        async def _heartbeat_loop() -> None:
            while True:
                await asyncio.sleep(self.heartbeat_interval_s)
                with contextlib.suppress(Exception):
                    await repo.touch_heartbeat(run_id=run_id)

        hb_task = asyncio.create_task(_heartbeat_loop())
        started = time.monotonic()

        try:
            async with self._global_sem:

                async def _consume_runtime() -> None:
                    async for signal in self.runtime.stream(
                        run_id=run_key,
                        user_input=hiring_request,
                        resume=resume_value,
                        emitter=emitter,
                        user_message=user_message,
                        chat_options=chat_options,
                        user_credentials=user_credentials,
                    ):
                        await self._handle_signal(
                            signal=signal,
                            run_id=run_id,
                            conversation_id=conversation_id,
                            user_id=user_id,
                            repo=repo,
                        )

                await asyncio.wait_for(
                    _consume_runtime(),
                    timeout=float(self.settings.run_active_timeout_seconds),
                )
        except asyncio.CancelledError:
            elapsed_ms = round((time.monotonic() - started) * 1000, 1)
            await repo.transition_status(
                run_id=run_id,
                user_id=user_id,
                expected_from=("running", "queued"),
                new_status="cancelled",
            )
            await emitter.emit("run.status", {"status": "cancelled", "reason": "Cancelled"})
            await emitter.emit("run.completed", {"status": "cancelled", "duration_ms": elapsed_ms})
            raise
        except TimeoutError:
            elapsed_ms = round((time.monotonic() - started) * 1000, 1)
            err = {
                "code": "run_timeout",
                "message": f"Active run exceeded {self.settings.run_active_timeout_seconds}s.",
            }
            await repo.transition_status(
                run_id=run_id,
                user_id=user_id,
                expected_from=("running",),
                new_status="failed",
                error=err,
            )
            await emitter.emit(
                "error",
                {"code": "run_timeout", "user_message": err["message"], "retryable": True},
            )
            await emitter.emit("run.status", {"status": "failed", "reason": err["message"]})
            await emitter.emit("run.completed", {"status": "failed", "duration_ms": elapsed_ms})
        except Exception as exc:
            elapsed_ms = round((time.monotonic() - started) * 1000, 1)
            self._logger.exception("run_execution_failed", run_id=run_key, error=str(exc))
            err = {"code": "execution_error", "message": "Run encountered an internal error."}
            await repo.transition_status(
                run_id=run_id,
                user_id=user_id,
                expected_from=("running",),
                new_status="failed",
                error=err,
            )
            await emitter.emit(
                "error",
                {
                    "code": "execution_error",
                    "user_message": "Run encountered an internal error.",
                    "retryable": True,
                },
            )
            await emitter.emit("run.status", {"status": "failed", "reason": err["message"]})
            await emitter.emit("run.completed", {"status": "failed", "duration_ms": elapsed_ms})
        finally:
            hb_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await hb_task
            await buf.close()
            self._buffers.pop(run_key, None)
            bind_emitter(None)
            _ = token

    async def _handle_signal(
        self,
        *,
        signal: RuntimeSignal,
        run_id: UUID,
        conversation_id: UUID,
        user_id: UUID,
        repo: RunRepository,
    ) -> None:
        if signal.kind == "interrupt" and signal.interrupt_id:
            int_uuid = UUID(signal.interrupt_id)
            await repo.create_interrupt(
                interrupt_id=int_uuid,
                run_id=run_id,
                user_id=user_id,
                node="ask_user" if signal.interrupt_kind == "clarify" else "approve_plan",
                payload=signal.interrupt_payload,
                response_schema=signal.response_schema,
            )
            await repo.transition_status(
                run_id=run_id,
                user_id=user_id,
                expected_from=("running",),
                new_status="awaiting_input",
            )
            await repo.append_message(
                conversation_id=conversation_id,
                user_id=user_id,
                run_id=run_id,
                role="assistant",
                parts=[
                    {
                        "type": "question",
                        "interrupt_id": signal.interrupt_id,
                        "kind": signal.interrupt_kind,
                        "payload": signal.interrupt_payload,
                    }
                ],
            )
        elif signal.kind == "completed":
            if signal.postings:
                await repo.bulk_upsert_postings(
                    run_id=run_id,
                    user_id=user_id,
                    postings=signal.postings,
                )
            if signal.brief is not None:
                await repo.save_brief(
                    run_id=run_id,
                    user_id=user_id,
                    brief=signal.brief,
                    markdown=signal.markdown or "",
                    stats=signal.stats or {},
                )
                await repo.append_message(
                    conversation_id=conversation_id,
                    user_id=user_id,
                    run_id=run_id,
                    role="assistant",
                    parts=[
                        {"type": "text", "text": str(signal.brief.get("summary", ""))},
                        {"type": "artifact", "artifact": "brief", "data": signal.brief},
                    ],
                )
            elif signal.chat_reply:
                await repo.append_message(
                    conversation_id=conversation_id,
                    user_id=user_id,
                    run_id=run_id,
                    role="assistant",
                    parts=[{"type": "text", "text": signal.chat_reply}],
                )
            await repo.transition_status(
                run_id=run_id,
                user_id=user_id,
                expected_from=("running",),
                new_status="completed",
                usage=signal.usage,
            )
        elif signal.kind == "failed":
            await repo.transition_status(
                run_id=run_id,
                user_id=user_id,
                expected_from=("running",),
                new_status="failed",
                error=signal.error or {"code": "failed", "message": "Run failed."},
                usage=signal.usage,
            )

    async def shutdown(self, *, grace_seconds: float = 5.0) -> None:
        """Stop accepting runs, wait up to grace_seconds, mark remaining interrupted, and flush."""
        self._shutting_down = True
        active = [t for t in self._tasks.values() if not t.done()]
        if active:
            _, pending = await asyncio.wait(active, timeout=grace_seconds)
            for task in pending:
                task.cancel()
            for task in pending:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        for buf in list(self._buffers.values()):
            await buf.close()
        repo = RunRepository(self.pool)
        with contextlib.suppress(Exception):
            await repo.mark_stale_runs_interrupted(stale_after_seconds=0)

"""Parameterised async repository layer enforcing user_id ownership on all queries."""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from psycopg_pool import AsyncConnectionPool


def deterministic_conversation_title(role: str, location: str) -> str:
    """Build a deterministic conversation title from role and location (never LLM-generated)."""
    r = " ".join(role.strip().split()) or "Talent Search"
    loc = " ".join(location.strip().split())
    title = f"{r} — {loc}" if loc else r
    return title[:120]


class ConversationRepository:
    """CRUD operations for conversations, strictly scoped by user_id."""

    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def create(
        self,
        *,
        user_id: UUID,
        title: str,
    ) -> dict[str, Any]:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO conversations (user_id, title)
                VALUES (%s, %s)
                RETURNING id, user_id, title, archived, created_at, updated_at
                """,
                (user_id, title[:120]),
            )
            row = await cur.fetchone()
            assert row is not None
            return dict(row)

    async def get(self, *, conversation_id: UUID, user_id: UUID) -> dict[str, Any] | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT id, user_id, title, archived, created_at, updated_at
                FROM conversations
                WHERE id = %s AND user_id = %s
                """,
                (conversation_id, user_id),
            )
            row = await cur.fetchone()
            return dict(row) if row is not None else None

    async def list_for_user(
        self,
        *,
        user_id: UUID,
        limit: int = 20,
        cursor_updated_at: str | None = None,
    ) -> list[dict[str, Any]]:
        bounded_limit = min(max(limit, 1), 100)
        async with self._pool.connection() as conn:
            if cursor_updated_at:
                cur = await conn.execute(
                    """
                    SELECT id, user_id, title, archived, created_at, updated_at
                    FROM conversations
                    WHERE user_id = %s AND updated_at < %s::timestamptz
                    ORDER BY updated_at DESC
                    LIMIT %s
                    """,
                    (user_id, cursor_updated_at, bounded_limit),
                )
            else:
                cur = await conn.execute(
                    """
                    SELECT id, user_id, title, archived, created_at, updated_at
                    FROM conversations
                    WHERE user_id = %s
                    ORDER BY updated_at DESC
                    LIMIT %s
                    """,
                    (user_id, bounded_limit),
                )
            rows = await cur.fetchall()
            return [dict(r) for r in rows]

    async def update(
        self,
        *,
        conversation_id: UUID,
        user_id: UUID,
        title: str | None = None,
        archived: bool | None = None,
    ) -> dict[str, Any] | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                UPDATE conversations
                SET
                    title = COALESCE(%s, title),
                    archived = COALESCE(%s, archived),
                    updated_at = now()
                WHERE id = %s AND user_id = %s
                RETURNING id, user_id, title, archived, created_at, updated_at
                """,
                (title[:120] if title is not None else None, archived, conversation_id, user_id),
            )
            row = await cur.fetchone()
            return dict(row) if row is not None else None

    async def delete(self, *, conversation_id: UUID, user_id: UUID) -> bool:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                DELETE FROM conversations
                WHERE id = %s AND user_id = %s
                RETURNING id
                """,
                (conversation_id, user_id),
            )
            row = await cur.fetchone()
            return row is not None


class RunRepository:
    """Parameterised persistence for runs, CAS status transitions, interrupts, and messages."""

    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def count_daily_runs(self, *, user_id: UUID) -> int:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT COUNT(*)::int AS cnt
                FROM runs
                WHERE user_id = %s AND created_at >= date_trunc('day', now())
                """,
                (user_id,),
            )
            row = await cur.fetchone()
            return int(row["cnt"]) if row else 0

    async def count_active_runs(self, *, user_id: UUID) -> int:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT COUNT(*)::int AS cnt
                FROM runs
                WHERE user_id = %s AND status IN ('queued', 'running')
                """,
                (user_id,),
            )
            row = await cur.fetchone()
            return int(row["cnt"]) if row else 0

    async def create_or_get_idempotent(
        self,
        *,
        conversation_id: UUID,
        user_id: UUID,
        request_payload: dict[str, Any],
        idempotency_key: str,
        parent_run_id: UUID | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Insert a queued run or return the existing row on (user_id, idempotency_key) conflict."""
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO runs (
                    conversation_id, user_id, status, request, idempotency_key, parent_run_id
                )
                VALUES (%s, %s, 'queued', %s::jsonb, %s, %s)
                ON CONFLICT (user_id, idempotency_key) DO NOTHING
                RETURNING *
                """,
                (
                    conversation_id,
                    user_id,
                    json.dumps(request_payload),
                    idempotency_key,
                    parent_run_id,
                ),
            )
            created = await cur.fetchone()
            if created is not None:
                return dict(created), True

            existing_cur = await conn.execute(
                """
                SELECT * FROM runs
                WHERE user_id = %s AND idempotency_key = %s
                """,
                (user_id, idempotency_key),
            )
            existing = await existing_cur.fetchone()
            assert existing is not None
            return dict(existing), False

    async def get_run(self, *, run_id: UUID, user_id: UUID) -> dict[str, Any] | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM runs WHERE id = %s AND user_id = %s",
                (run_id, user_id),
            )
            row = await cur.fetchone()
            return dict(row) if row is not None else None

    async def list_runs_for_conversation(
        self, *, conversation_id: UUID, user_id: UUID
    ) -> list[dict[str, Any]]:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT * FROM runs
                WHERE conversation_id = %s AND user_id = %s
                ORDER BY created_at ASC
                """,
                (conversation_id, user_id),
            )
            rows = await cur.fetchall()
            return [dict(r) for r in rows]

    async def transition_status(
        self,
        *,
        run_id: UUID,
        user_id: UUID,
        expected_from: tuple[str, ...],
        new_status: str,
        worker_id: str | None = None,
        error: dict[str, Any] | None = None,
        usage: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Compare-and-swap status transition; returns updated row or None on conflict."""
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                UPDATE runs
                SET
                    status = %s,
                    worker_id = COALESCE(%s, worker_id),
                    heartbeat_at = CASE WHEN %s = 'running' THEN now() ELSE heartbeat_at END,
                    started_at = CASE
                        WHEN %s = 'running' AND started_at IS NULL THEN now()
                        ELSE started_at
                    END,
                    finished_at = CASE
                        WHEN %s IN ('completed', 'failed', 'cancelled', 'interrupted') THEN now()
                        ELSE finished_at
                    END,
                    error = COALESCE(%s::jsonb, error),
                    usage = COALESCE(%s::jsonb, usage)
                WHERE id = %s AND user_id = %s AND status = ANY(%s)
                RETURNING *
                """,
                (
                    new_status,
                    worker_id,
                    new_status,
                    new_status,
                    new_status,
                    json.dumps(error) if error is not None else None,
                    json.dumps(usage) if usage is not None else None,
                    run_id,
                    user_id,
                    list(expected_from),
                ),
            )
            row = await cur.fetchone()
            return dict(row) if row is not None else None

    async def touch_heartbeat(self, *, run_id: UUID) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(
                "UPDATE runs SET heartbeat_at = now() WHERE id = %s AND status = 'running'",
                (run_id,),
            )

    async def mark_stale_runs_interrupted(self, *, stale_after_seconds: int = 30) -> int:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                UPDATE runs
                SET status = 'interrupted', finished_at = now()
                WHERE status = 'running'
                  AND (
                    heartbeat_at IS NULL
                    OR heartbeat_at < now() - (%s * interval '1 second')
                  )
                RETURNING id
                """,
                (stale_after_seconds,),
            )
            rows = await cur.fetchall()
            return len(rows)

    async def create_interrupt(
        self,
        *,
        interrupt_id: UUID,
        run_id: UUID,
        user_id: UUID,
        node: str,
        payload: dict[str, Any],
        response_schema: dict[str, Any],
    ) -> dict[str, Any]:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO interrupts (
                    id, run_id, user_id, node, payload, response_schema, status
                )
                VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, 'pending')
                ON CONFLICT (id) DO NOTHING
                RETURNING *
                """,
                (
                    interrupt_id,
                    run_id,
                    user_id,
                    node,
                    json.dumps(payload),
                    json.dumps(response_schema),
                ),
            )
            row = await cur.fetchone()
            assert row is not None
            return dict(row)

    async def get_interrupt(
        self, *, interrupt_id: UUID, run_id: UUID, user_id: UUID
    ) -> dict[str, Any] | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT * FROM interrupts
                WHERE id = %s AND run_id = %s AND user_id = %s
                """,
                (interrupt_id, run_id, user_id),
            )
            row = await cur.fetchone()
            return dict(row) if row is not None else None

    async def get_pending_interrupt(self, *, run_id: UUID, user_id: UUID) -> dict[str, Any] | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT * FROM interrupts
                WHERE run_id = %s AND user_id = %s AND status = 'pending'
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (run_id, user_id),
            )
            row = await cur.fetchone()
            return dict(row) if row is not None else None

    async def resolve_interrupt(
        self,
        *,
        interrupt_id: UUID,
        run_id: UUID,
        user_id: UUID,
        answer: dict[str, Any],
    ) -> dict[str, Any] | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                UPDATE interrupts
                SET status = 'resolved', answer = %s::jsonb, resolved_at = now()
                WHERE id = %s AND run_id = %s AND user_id = %s AND status = 'pending'
                RETURNING *
                """,
                (json.dumps(answer), interrupt_id, run_id, user_id),
            )
            row = await cur.fetchone()
            return dict(row) if row is not None else None

    async def append_message(
        self,
        *,
        conversation_id: UUID,
        user_id: UUID,
        run_id: UUID | None,
        role: str,
        parts: list[dict[str, Any]],
    ) -> dict[str, Any]:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO messages (conversation_id, user_id, run_id, role, parts, position)
                VALUES (
                    %s,
                    %s,
                    %s,
                    %s,
                    %s::jsonb,
                    COALESCE(
                        (SELECT MAX(position) + 1 FROM messages WHERE conversation_id = %s),
                        1
                    )
                )
                RETURNING *
                """,
                (conversation_id, user_id, run_id, role, json.dumps(parts), conversation_id),
            )
            row = await cur.fetchone()
            assert row is not None
            return dict(row)

    async def list_messages(self, *, conversation_id: UUID, user_id: UUID) -> list[dict[str, Any]]:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT * FROM messages
                WHERE conversation_id = %s AND user_id = %s
                ORDER BY position ASC
                """,
                (conversation_id, user_id),
            )
            rows = await cur.fetchall()
            return [dict(r) for r in rows]

    async def save_brief(
        self,
        *,
        run_id: UUID,
        user_id: UUID,
        brief: dict[str, Any],
        markdown: str,
        stats: dict[str, Any],
    ) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                INSERT INTO briefs (run_id, user_id, brief, markdown, stats)
                VALUES (%s, %s, %s::jsonb, %s, %s::jsonb)
                ON CONFLICT (run_id) DO UPDATE
                SET brief = EXCLUDED.brief, markdown = EXCLUDED.markdown, stats = EXCLUDED.stats
                """,
                (run_id, user_id, json.dumps(brief), markdown, json.dumps(stats)),
            )

    async def get_brief(self, *, run_id: UUID, user_id: UUID) -> dict[str, Any] | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM briefs WHERE run_id = %s AND user_id = %s",
                (run_id, user_id),
            )
            row = await cur.fetchone()
            return dict(row) if row is not None else None

    async def bulk_upsert_postings(
        self,
        *,
        run_id: UUID,
        user_id: UUID,
        postings: list[dict[str, Any]],
    ) -> int:
        if not postings:
            return 0
        rows = [
            (
                run_id,
                user_id,
                str(p["posting_id"]),
                str(p.get("title", "")),
                str(p.get("company", "")),
                str(p.get("location", "")),
                p.get("salary_min"),
                p.get("salary_max"),
                str(p.get("currency", "")),
                bool(p.get("salary_is_predicted", False)),
                p.get("posted_at"),
                str(p.get("url", "")),
                str(p.get("snippet", "")),
                str(p.get("fingerprint", "")),
                bool(p.get("relevant", False)),
                float(p.get("relevance_score", 0.0)),
                json.dumps(p["extraction"]) if p.get("extraction") is not None else None,
            )
            for p in postings
        ]
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.executemany(
                """
                    INSERT INTO postings (
                        run_id, user_id, posting_id, title, company, location,
                        salary_min, salary_max, currency, salary_is_predicted,
                        posted_at, url, snippet, fingerprint, relevant,
                        relevance_score, extraction
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb
                    )
                    ON CONFLICT (run_id, posting_id) DO UPDATE SET
                        relevant = EXCLUDED.relevant,
                        relevance_score = EXCLUDED.relevance_score,
                        extraction = EXCLUDED.extraction
                    """,
                rows,
            )
        return len(rows)

    async def list_postings(
        self,
        *,
        run_id: UUID,
        user_id: UUID,
        relevant: bool | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        bounded = min(max(limit, 1), 200)
        clauses = ["run_id = %s", "user_id = %s"]
        params: list[Any] = [run_id, user_id]
        if relevant is not None:
            clauses.append("relevant = %s")
            params.append(relevant)
        if cursor:
            clauses.append("posting_id > %s")
            params.append(cursor)
        params.append(bounded)

        sql = (
            "SELECT posting_id, title, company, location, salary_min, salary_max, "
            "currency, salary_is_predicted, posted_at, url, snippet, fingerprint, "
            "relevant, relevance_score "
            f"FROM postings WHERE {' AND '.join(clauses)} "
            "ORDER BY posting_id ASC LIMIT %s"
        )
        async with self._pool.connection() as conn:
            cur = await conn.execute(sql, tuple(params))
            rows = await cur.fetchall()
            return [dict(r) for r in rows]

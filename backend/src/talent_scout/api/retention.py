"""Bounded retention cleanup for run_events (default 30 days)."""

from __future__ import annotations

from typing import Any


async def prune_old_run_events(
    pool: Any,
    *,
    retention_days: int = 30,
    batch_limit: int = 5000,
) -> int:
    """Delete expired run_events rows in bounded batches; returns total rows deleted."""
    if retention_days < 1:
        raise ValueError("retention_days must be >= 1")
    total_deleted = 0
    while True:
        async with pool.connection() as conn:
            cur = await conn.execute(
                """
                WITH doomed AS (
                    SELECT run_id, seq
                    FROM run_events
                    WHERE created_at < now() - (%s * interval '1 day')
                    LIMIT %s
                )
                DELETE FROM run_events AS target
                USING doomed
                WHERE target.run_id = doomed.run_id AND target.seq = doomed.seq
                RETURNING target.seq
                """,
                (retention_days, batch_limit),
            )
            rows = await cur.fetchall()
            deleted = len(rows)
            total_deleted += deleted
            if deleted < batch_limit:
                break
    return total_deleted

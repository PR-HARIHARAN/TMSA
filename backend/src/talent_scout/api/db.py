"""Async psycopg 3 connection pool and LangGraph AsyncPostgresSaver lifecycle."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from talent_scout.config import Settings
from talent_scout.persistence import build_serde


@dataclass
class DatabaseResources:
    """Shared async Postgres pool and LangGraph checkpointer."""

    pool: AsyncConnectionPool[Any]
    checkpointer: AsyncPostgresSaver

    async def ping(self) -> bool:
        """Verify pool connectivity with a lightweight SELECT 1."""
        async with self.pool.connection() as conn:
            cur = await conn.execute("SELECT 1 AS ok")
            row = await cur.fetchone()
            return bool(row and row.get("ok") == 1)

    async def close(self) -> None:
        await self.pool.close()


async def open_database(
    settings: Settings,
    *,
    run_checkpointer_setup: bool = False,
) -> DatabaseResources:
    """Open an async psycopg_pool configured for Supabase Session/Transaction pooling."""
    dsn = settings.database_url.get_secret_value().strip()
    if not dsn:
        raise ValueError("DATABASE_URL is required to open the Postgres connection pool")

    pool: AsyncConnectionPool[Any] = AsyncConnectionPool(
        conninfo=dsn,
        min_size=settings.db_pool_min_size,
        max_size=settings.db_pool_max_size,
        max_idle=300.0,
        max_lifetime=1800.0,
        timeout=15.0,
        open=False,
        check=AsyncConnectionPool.check_connection,
        kwargs={
            "autocommit": True,
            "prepare_threshold": None,
            "row_factory": dict_row,
        },
    )
    await pool.open()
    await pool.wait(timeout=15.0)

    checkpointer = AsyncPostgresSaver(pool, serde=build_serde())
    if run_checkpointer_setup:
        await checkpointer.setup()

    return DatabaseResources(pool=pool, checkpointer=checkpointer)

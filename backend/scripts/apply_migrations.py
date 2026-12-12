"""Apply Supabase SQL migrations and initialize LangGraph Postgres checkpoint tables."""

from __future__ import annotations

import asyncio
from pathlib import Path

from talent_scout.api.db import open_database
from talent_scout.config import load_settings


async def apply_all(migrations_dir: Path = Path("supabase/migrations")) -> None:
    """Apply SQL migrations in order and run AsyncPostgresSaver.setup()."""
    settings = load_settings()
    db = await open_database(settings, run_checkpointer_setup=True)
    try:
        sql_files = sorted(migrations_dir.glob("*.sql"))
        async with db.pool.connection() as conn:
            for sql_file in sql_files:
                sql_text = sql_file.read_text(encoding="utf-8")
                await conn.execute(sql_text)
                print(f"Applied migration: {sql_file.name}")
    finally:
        await db.close()


if __name__ == "__main__":
    asyncio.run(apply_all(), loop_factory=asyncio.SelectorEventLoop)

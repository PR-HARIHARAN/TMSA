"""Scheduled CLI entrypoint for 30-day run_events retention pruning."""

from __future__ import annotations

import asyncio

from talent_scout.api.db import open_database
from talent_scout.api.retention import prune_old_run_events
from talent_scout.config import load_settings


async def main() -> None:
    settings = load_settings()
    db = await open_database(settings, run_checkpointer_setup=False)
    try:
        deleted = await prune_old_run_events(db.pool, retention_days=30)
        print(f"Pruned {deleted} expired run_events rows")
    finally:
        await db.close()


if __name__ == "__main__":
    asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)

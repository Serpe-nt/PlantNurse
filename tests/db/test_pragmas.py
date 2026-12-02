"""Every connection gets WAL, foreign keys, a busy timeout and synchronous NORMAL."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


async def test_fresh_connection_pragmas(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        values = {
            name: (await connection.execute(text(f"PRAGMA {name}"))).scalar_one()
            for name in ("journal_mode", "foreign_keys", "busy_timeout", "synchronous")
        }
    assert values == {
        "journal_mode": "wal",
        "foreign_keys": 1,
        "busy_timeout": 5000,
        "synchronous": 1,
    }


async def test_parameters_are_hidden_from_errors(engine: AsyncEngine) -> None:
    assert engine.sync_engine.hide_parameters is True

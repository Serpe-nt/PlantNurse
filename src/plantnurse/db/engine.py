"""Async SQLite engine for one file. Every connection gets WAL, foreign keys and a busy timeout.

Transactions are explicit: the pysqlite recipe (isolation_level None, our own BEGIN) so a write
transaction can take the write lock at once (BEGIN IMMEDIATE) and never fails later on a stale
read snapshot.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import URL, Connection
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

WRITE_OPTION = "plantnurse_write"  # execution option: begin this transaction with BEGIN IMMEDIATE
BUSY_TIMEOUT_MS = 5000


def make_engine(db_path: Path) -> AsyncEngine:
    # hide_parameters: SQL parameters never reach a log or an exception message.
    # URL.create keeps `#`, `?` and `%` in the path literal (a formatted URL string would decode them).
    url = URL.create("sqlite+aiosqlite", database=str(db_path))
    engine = create_async_engine(url, hide_parameters=True)

    @event.listens_for(engine.sync_engine, "connect")
    def _on_connect(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.isolation_level = None  # we issue BEGIN ourselves
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
            cursor.execute("PRAGMA synchronous=NORMAL")
        finally:
            cursor.close()

    @event.listens_for(engine.sync_engine, "begin")
    def _on_begin(conn: Connection) -> None:
        if conn.get_execution_options().get(WRITE_OPTION):
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        else:
            conn.exec_driver_sql("BEGIN")

    return engine

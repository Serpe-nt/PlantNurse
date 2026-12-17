"""Migrations: read-only status and `upgrade_to_head` with the pre-migration backup (app.md section 9).

Synchronous on purpose: Alembic's async env runs its own event loop, so callers in async code use
asyncio.to_thread.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from pydantic import BaseModel
from sqlalchemy.engine import URL

from plantnurse.clock import Clock, SystemClock
from plantnurse.config import Settings
from plantnurse.db.backup import create_backup, sqlite_ro_uri

logger = logging.getLogger(__name__)

SCRIPT_LOCATION = Path(__file__).parent / "migrations"


class MigrationStatus(BaseModel):
    current: str | None  # the database's Alembic revision; None when the file is absent or has none
    head: str  # the newest revision the code ships
    at_head: bool  # current == head


def _config(settings: Settings, script_location: Path) -> Config:
    config = Config()
    config.set_main_option("script_location", str(script_location))
    # URL.create percent-encodes the path; configparser then needs every % doubled.
    url = URL.create("sqlite+aiosqlite", database=str(settings.db_path))
    config.set_main_option(
        "sqlalchemy.url", url.render_as_string(hide_password=False).replace("%", "%%")
    )
    return config


def _head(script_location: Path) -> str:
    head = ScriptDirectory(str(script_location)).get_current_head()
    if head is None:
        raise RuntimeError("no migration revisions")
    return head


def _inspect(db_path: Path) -> tuple[str | None, bool]:
    """(current revision, holds_schema) without ever creating or changing anything."""
    if not db_path.is_file():
        return None, False
    conn = sqlite3.connect(sqlite_ro_uri(db_path), uri=True)
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        revision: str | None = None
        if "alembic_version" in tables:
            row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
            revision = row[0] if row else None
        return revision, bool(tables - {"alembic_version"})
    finally:
        conn.close()


def migration_status(
    settings: Settings, *, script_location: Path = SCRIPT_LOCATION
) -> MigrationStatus:
    head = _head(script_location)
    current, _ = _inspect(settings.db_path)
    return MigrationStatus(current=current, head=head, at_head=current == head)


def upgrade_to_head(
    settings: Settings, clock: Clock, *, script_location: Path = SCRIPT_LOCATION
) -> None:
    """Upgrade the database to head. A database that holds data and is not at head is backed up
    first; if that fails, nothing is migrated and the error is raised."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        pass
    else:  # Alembic's env runs its own event loop, which cannot nest in this thread's loop
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(upgrade_to_head, settings, clock, script_location=script_location).result()
        return
    head = _head(script_location)
    current, holds_data = _inspect(settings.db_path)
    if holds_data and current != head:
        create_backup(settings, clock, "pre-migrate", note=f"{current or 'none'}-to-{head}")
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    command.upgrade(_config(settings, script_location), "head")


if __name__ == "__main__":  # `make migrate`
    logging.basicConfig(level=logging.INFO)
    upgrade_to_head(Settings(), SystemClock())

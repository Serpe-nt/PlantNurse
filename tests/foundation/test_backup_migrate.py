from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import threading
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import pytest
from alembic.script import ScriptDirectory

from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.db.backup import (
    backup_database,
    create_backup,
    prune_backups,
    restore_backup,
)
from plantnurse.db.engine import make_engine
from plantnurse.db.migrate import SCRIPT_LOCATION, migration_status, upgrade_to_head

HEAD = ScriptDirectory(str(SCRIPT_LOCATION)).get_current_head()

EXTRA_REVISION = f"""
from alembic import op
import sqlalchemy as sa

revision = "0099_test"
down_revision = "{HEAD}"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("extra", sa.Column("id", sa.Integer(), primary_key=True))


def downgrade() -> None:
    op.drop_table("extra")
"""


def newer_script_location(tmp_path: Path) -> Path:
    target = tmp_path / "migrations_plus"
    shutil.copytree(SCRIPT_LOCATION, target, ignore=shutil.ignore_patterns("__pycache__"))
    (target / "versions" / "0099_test.py").write_text(EXTRA_REVISION)
    return target


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def backup_dirs(settings: Settings, reason: str) -> list[Path]:
    if not settings.backups_dir.is_dir():
        return []
    return sorted(p for p in settings.backups_dir.iterdir() if p.name.endswith(f"-{reason}"))


def revision_of(path: Path) -> str | None:
    conn = sqlite3.connect(path)
    try:
        row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    finally:
        conn.close()
    return None if row is None else str(row[0])


# -- backup_database ------------------------------------------------------------------------


def test_backup_taken_while_another_connection_inserts(tmp_path: Path) -> None:
    source = tmp_path / "live.sqlite3"
    writer = sqlite3.connect(source, isolation_level=None)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    stop = threading.Event()

    def insert_loop() -> None:
        con = sqlite3.connect(source, isolation_level=None, timeout=30)
        while not stop.is_set():
            con.execute("INSERT INTO t DEFAULT VALUES")
        con.close()

    thread = threading.Thread(target=insert_loop)
    thread.start()
    try:
        copies = []
        for i in range(5):
            dest = tmp_path / f"copy{i}.sqlite3"
            backup_database(source, dest)
            copies.append(dest)
    finally:
        stop.set()
        thread.join()
        writer.close()
    for dest in copies:
        assert mode(dest) == 0o600
        con = sqlite3.connect(dest)
        assert con.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        ids = [r[0] for r in con.execute("SELECT id FROM t ORDER BY id")]
        con.close()
        assert ids == list(range(1, len(ids) + 1))  # a consistent prefix of the inserts
    assert not list(tmp_path.glob("copy*-wal"))


def test_backup_database_refuses_to_overwrite_and_cleans_up(tmp_path: Path) -> None:
    source = tmp_path / "a.sqlite3"
    sqlite3.connect(source).close()
    dest = tmp_path / "b.sqlite3"
    backup_database(source, dest)
    with pytest.raises(FileExistsError):
        backup_database(source, dest)
    with pytest.raises(sqlite3.OperationalError):
        backup_database(tmp_path / "missing.sqlite3", tmp_path / "c.sqlite3")
    assert not (tmp_path / "c.sqlite3").exists()


# -- create_backup, prune, restore ---------------------------------------------------------


def make_data(settings: Settings) -> bytes:
    data = settings.data_dir
    (data / "photos" / "derived").mkdir(parents=True)
    (data / "art").mkdir()
    (data / "render").mkdir()
    content = b"original photo bytes"
    name = hashlib.sha256(content).hexdigest()
    (data / "photos" / f"{name}.jpg").write_bytes(content)
    (data / "photos" / "derived" / "thumb.jpg").write_bytes(b"derived")
    (data / "art" / "x.png").write_bytes(b"art")
    (data / "render" / "r.png").write_bytes(b"render")
    con = sqlite3.connect(settings.db_path)
    con.execute("CREATE TABLE t (id INTEGER)")
    con.commit()
    con.close()
    return content


def test_create_backup_layout(settings: Settings, clock: ManualClock) -> None:
    settings.data_dir.mkdir(parents=True)
    content = make_data(settings)
    result = create_backup(settings, clock, "manual", note="before upgrade")
    root = result.path
    assert root.name == "20261202T120000Z-manual" and mode(root) == 0o700
    assert result.integrity_ok and result.files_linked == 2 and result.files_copied == 0
    assert sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()) == sorted(
        [
            "manifest.json",
            "plantnurse.sqlite3",
            f"photos/{hashlib.sha256(content).hexdigest()}.jpg",
            "art/x.png",
        ]
    )
    original = settings.photos_dir / f"{hashlib.sha256(content).hexdigest()}.jpg"
    assert os.path.samefile(original, root / "photos" / original.name)  # a hard link
    manifest = json.loads((root / "manifest.json").read_text())
    assert manifest["reason"] == "manual" and manifest["note"] == "before upgrade"
    assert manifest["file_count"] == 2 and manifest["created_at"] == "2026-12-02T12:00:00Z"
    db = root / "plantnurse.sqlite3"
    assert manifest["database_sha256"] == hashlib.sha256(db.read_bytes()).hexdigest()
    assert mode(db) == 0o600 and mode(root / "manifest.json") == 0o600


def test_prune_keeps_thirteen_days_and_deletes_fifteen(
    settings: Settings, clock: ManualClock
) -> None:
    settings.data_dir.mkdir(parents=True)
    make_data(settings)
    old = create_backup(settings, ManualClock(clock.now() - timedelta(days=15)), "nightly")
    clock.set(clock.now())
    # the 15-day-old copy was current when made; make it old relative to now
    recent = create_backup(settings, ManualClock(clock.now() - timedelta(days=13)), "nightly")
    assert old.path.exists() and recent.path.exists()
    removed = prune_backups(settings, clock)
    assert removed == (old.path,)
    assert recent.path.exists() and not old.path.exists()
    (settings.backups_dir / "notes").mkdir()
    assert prune_backups(settings, clock) == ()


def test_an_undeletable_old_backup_does_not_fail_a_new_one(
    settings: Settings, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.data_dir.mkdir(parents=True)
    make_data(settings)
    stuck = create_backup(settings, ManualClock(clock.now() - timedelta(days=16)), "nightly")
    old = create_backup(settings, ManualClock(clock.now() - timedelta(days=15)), "nightly")
    real_rmtree = shutil.rmtree

    def rmtree(path: Path, *args: object, **kwargs: object) -> None:
        if Path(path) == stuck.path:
            raise PermissionError(13, "Permission denied")
        real_rmtree(path)

    monkeypatch.setattr(shutil, "rmtree", rmtree)
    new = create_backup(settings, clock, "pre-migrate")
    assert new.path.exists() and new.integrity_ok
    assert stuck.path.exists() and not old.path.exists()  # the next old backup is still removed


def test_restore_checks_database_and_file_hashes(
    settings: Settings, clock: ManualClock, tmp_path: Path
) -> None:
    settings.data_dir.mkdir(parents=True)
    make_data(settings)
    backup = create_backup(settings, clock, "manual").path
    target = tmp_path / "restored"
    result = restore_backup(backup, target)
    assert result.database_ok and result.files_restored == 2 and result.files_mismatched == ()
    assert (target / "plantnurse.sqlite3").exists()
    with pytest.raises(FileExistsError):
        restore_backup(backup, target)
    photo = next((backup / "photos").iterdir())
    photo.unlink()
    photo.write_bytes(b"tampered")  # the link is replaced by a file with other bytes
    other = restore_backup(backup, tmp_path / "restored2")
    assert other.files_mismatched == (f"photos/{photo.name}",)


# -- migrations -------------------------------------------------------------------------------


def test_status_is_read_only(settings: Settings) -> None:
    status = migration_status(settings)
    assert (status.current, status.head, status.at_head) == (None, HEAD, False)
    assert not settings.data_dir.exists()


def test_fresh_and_current_databases_are_not_backed_up(
    settings: Settings, clock: ManualClock
) -> None:
    upgrade_to_head(settings, clock)
    assert backup_dirs(settings, "pre-migrate") == []
    assert migration_status(settings).at_head
    upgrade_to_head(settings, clock)
    assert backup_dirs(settings, "pre-migrate") == []


def test_upgrade_from_an_old_revision_writes_exactly_one_backup_first(
    settings: Settings, clock: ManualClock, tmp_path: Path
) -> None:
    upgrade_to_head(settings, clock)
    newer = newer_script_location(tmp_path)
    upgrade_to_head(settings, clock, script_location=newer)
    dirs = backup_dirs(settings, "pre-migrate")
    assert len(dirs) == 1
    assert json.loads((dirs[0] / "manifest.json").read_text())["note"] == f"{HEAD}-to-0099_test"
    assert revision_of(dirs[0] / "plantnurse.sqlite3") == HEAD  # the copy is the old state
    assert revision_of(settings.db_path) == "0099_test"


def _failing_location(tmp_path: Path, *, broken: bool) -> Path:
    target = tmp_path / "migrations_scratch"
    if not target.exists():
        shutil.copytree(SCRIPT_LOCATION, target, ignore=shutil.ignore_patterns("__pycache__"))
    boom = "    raise RuntimeError('crash mid migration')\n" if broken else ""
    (target / "versions" / "0098_scratch.py").write_text(
        f'''
import sqlalchemy as sa
from alembic import op

revision = "0098_scratch"
down_revision = "{HEAD}"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("scratch_t", sa.Column("id", sa.Integer(), primary_key=True))
    op.add_column("plants", sa.Column("scratch_c", sa.Integer(), nullable=True))
{boom}

def downgrade() -> None:
    pass
'''
    )
    return target


def _schema(path: Path) -> tuple[bool, list[str]]:
    conn = sqlite3.connect(path)
    try:
        table = conn.execute("SELECT 1 FROM sqlite_master WHERE name='scratch_t'").fetchone()
        columns = [row[1] for row in conn.execute("PRAGMA table_info(plants)")]
    finally:
        conn.close()
    return table is not None, columns


def test_a_revision_that_fails_midway_leaves_nothing_behind_and_reruns(
    settings: Settings, clock: ManualClock, tmp_path: Path
) -> None:
    upgrade_to_head(settings, clock)
    before = _schema(settings.db_path)[1]
    with pytest.raises(RuntimeError, match="crash mid migration"):
        upgrade_to_head(settings, clock, script_location=_failing_location(tmp_path, broken=True))
    assert _schema(settings.db_path) == (False, before)
    assert "scratch_c" not in before and revision_of(settings.db_path) == HEAD
    clock.advance(timedelta(minutes=5))
    upgrade_to_head(settings, clock, script_location=_failing_location(tmp_path, broken=False))
    assert _schema(settings.db_path) == (True, [*before, "scratch_c"])
    assert revision_of(settings.db_path) == "0098_scratch"


def test_failed_backup_stops_the_migration(
    make_settings: Callable[..., Settings], clock: ManualClock, tmp_path: Path
) -> None:
    settings = make_settings()
    upgrade_to_head(settings, clock)
    settings.backups_dir.write_text("a file where the backup directory should be")
    with pytest.raises(OSError):
        upgrade_to_head(settings, clock, script_location=newer_script_location(tmp_path))
    assert revision_of(settings.db_path) == HEAD


@pytest.mark.parametrize("name", ["a%41b", "plant#1"])
def test_migrations_and_the_engine_open_a_data_dir_with_uri_characters(
    make_settings: Callable[..., Settings], clock: ManualClock, tmp_path: Path, name: str
) -> None:
    settings = make_settings(data_dir=tmp_path / name)
    settings.data_dir.mkdir(parents=True)
    upgrade_to_head(settings, clock)
    assert migration_status(settings).at_head
    assert [p.name for p in tmp_path.iterdir()] == [name]

    async def revision() -> str:
        engine = make_engine(settings.db_path)
        try:
            async with engine.connect() as conn:
                result = await conn.exec_driver_sql("SELECT version_num FROM alembic_version")
                return str(result.scalar_one())
        finally:
            await engine.dispose()

    assert asyncio.run(revision()) == migration_status(settings).head

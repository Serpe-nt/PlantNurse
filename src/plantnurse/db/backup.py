"""Backup, restore and pruning (app.md section 9).

A backup is a directory under DATA_DIR/backups holding the database (online backup API), hard links
of the content-addressed photo and art files, and manifest.json. Everything here is synchronous:
callers in async code use asyncio.to_thread.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from pydantic import BaseModel

from plantnurse.clock import Clock
from plantnurse.config import DEFAULTS, Settings

logger = logging.getLogger(__name__)

DB_NAME = "plantnurse.sqlite3"
MANIFEST_NAME = "manifest.json"
STAMP_FORMAT = "%Y%m%dT%H%M%SZ"
_STAMP_RE = re.compile(r"^(\d{8}T\d{6}Z)-")
_HASH_RE = re.compile(r"[0-9a-f]{64}")
_TEMP_SUFFIX = ".tmp"  # atomic writes in photos and art name their temporary files this way
_FILE_TREES = ("photos", "art")  # backed up as hard links; render/ is derived and is not
_DERIVED = ("photos", "derived")  # regenerated on read, so skipped


class BackupResult(BaseModel):
    path: Path
    database_bytes: int
    files_linked: int
    files_copied: int
    integrity_ok: bool


class RestoreResult(BaseModel):
    target: Path
    database_ok: bool  # PRAGMA integrity_check
    files_restored: int
    files_mismatched: tuple[str, ...]  # files whose content does not match the hash in their name


def sqlite_ro_uri(path: Path) -> str:
    """A read-only SQLite URI; the path is percent-encoded, so `#`, `?` and `%` in it stay part of the path."""
    return f"file:{quote(str(path))}?mode=ro"


def _integrity_ok(path: Path) -> bool:
    conn = sqlite3.connect(sqlite_ro_uri(path), uri=True)
    try:
        return conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    finally:
        conn.close()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def backup_database(db_path: Path, dest_path: Path) -> None:
    """Copy a live database with SQLite's online backup API (safe while others write in WAL mode).

    The copy has mode 600 and passes PRAGMA integrity_check; otherwise it is removed and an
    error is raised. `dest_path` must not exist.
    """
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    os.close(os.open(dest_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    try:
        source = sqlite3.connect(sqlite_ro_uri(db_path), uri=True, timeout=30)
        try:
            target = sqlite3.connect(dest_path)
            try:
                source.backup(target)  # one step: a single consistent snapshot
                target.execute("PRAGMA journal_mode=DELETE")  # a lone file, no -wal/-shm
            finally:
                target.close()
        finally:
            source.close()
        if not _integrity_ok(dest_path):
            raise RuntimeError("backup failed its integrity check")
        os.chmod(dest_path, 0o600)
    except BaseException:
        dest_path.unlink(missing_ok=True)
        raise


def _tree_files(settings: Settings, name: str) -> list[Path]:
    root = settings.data_dir / name
    if not root.is_dir():
        return []
    derived = settings.data_dir.joinpath(*_DERIVED)
    return sorted(
        p for p in root.rglob("*") if p.is_file() and derived not in p.parents and not _is_temp(p)
    )


def _is_temp(path: Path) -> bool:
    """A leftover of an interrupted atomic write (`<hash>.<ext>.<token>.tmp`): never a stored file."""
    return path.name.endswith(_TEMP_SUFFIX)


def _link_files(settings: Settings, directory: Path) -> tuple[int, int, set[Path]]:
    """Hard-link (or copy) every photo and art file into the backup; returns the sources it got."""
    linked = copied = 0
    done: set[Path] = set()
    for tree in _FILE_TREES:
        for source in _tree_files(settings, tree):
            target = directory / source.relative_to(settings.data_dir)
            parent = directory  # mkdir's mode reaches only the last directory, so go one by one
            for part in target.parent.relative_to(directory).parts:
                parent = parent / part
                parent.mkdir(exist_ok=True, mode=0o700)
            try:
                try:
                    os.link(source, target)
                    linked += 1
                except FileNotFoundError:
                    raise
                except OSError:
                    shutil.copy2(source, target)
                    os.chmod(target, 0o600)
                    copied += 1
            except FileNotFoundError:
                continue  # deleted after it was listed: nothing to back up
            done.add(source)
    return linked, copied, done


def create_backup(
    settings: Settings,
    clock: Clock,
    reason: Literal["nightly", "pre-migrate", "manual"],
    *,
    note: str = "",
) -> BackupResult:
    """Database first (every row in the snapshot then has its file), then hard links of the files,
    then manifest.json. A successful backup prunes backups past retention."""
    now = clock.now()
    settings.backups_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    directory = settings.backups_dir / f"{now.strftime(STAMP_FORMAT)}-{reason}"
    directory.mkdir(mode=0o700)
    try:
        for attempt in (1, 2):
            before = {p for tree in _FILE_TREES for p in _tree_files(settings, tree) if p.exists()}
            db_copy = directory / DB_NAME
            backup_database(settings.db_path, db_copy)
            linked, copied, done = _link_files(settings, directory)
            # A file removed while the backup ran may still have its row in the snapshot (a photo
            # released meanwhile): take the whole backup again once; a second race is kept as it is.
            if attempt == 2 or not before - done:
                break
            shutil.rmtree(directory)
            directory.mkdir(mode=0o700)
        manifest = {
            "created_at": now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "database_sha256": _sha256(db_copy),
            "file_count": linked + copied,
            "note": note,
            "reason": reason,
        }
        manifest_path = directory / MANIFEST_NAME
        manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
        os.chmod(manifest_path, 0o600)
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)
        raise
    # The new backup is complete: a failed clean-up of old ones must not report it as failed.
    try:
        prune_backups(settings, clock)
    except OSError as exc:
        logger.warning("old backup clean-up failed", extra={"error_type": type(exc).__name__})
    return BackupResult(
        path=directory,
        database_bytes=db_copy.stat().st_size,
        files_linked=linked,
        files_copied=copied,
        integrity_ok=True,
    )


def prune_backups(settings: Settings, clock: Clock) -> tuple[Path, ...]:
    """Delete backup directories older than the retention (by the time in their name)."""
    if not settings.backups_dir.is_dir():
        return ()
    cutoff = clock.now() - timedelta(days=DEFAULTS.backup_retention_days)
    removed: list[Path] = []
    for entry in sorted(settings.backups_dir.iterdir()):
        match = _STAMP_RE.match(entry.name)
        if not entry.is_dir() or match is None:
            continue
        stamp = datetime.strptime(match.group(1), STAMP_FORMAT).replace(tzinfo=UTC)
        if stamp < cutoff:
            try:
                shutil.rmtree(entry)
            except OSError as exc:  # one undeletable backup does not keep the others
                logger.warning(
                    "old backup not removed",
                    extra={"backup": entry.name, "error_type": type(exc).__name__},
                )
                continue
            removed.append(entry)
    return tuple(removed)


def _mkdir_700(path: Path) -> None:
    """Create every missing directory down to `path` with mode 700 (mkdir's mode reaches only the
    last component of parents=True)."""
    for directory in reversed([path, *path.parents]):
        if not directory.exists():
            directory.mkdir(mode=0o700)


def restore_backup(backup_dir: Path, target_data_dir: Path) -> RestoreResult:
    """Copy a backup into an empty data directory and check it (database integrity, and every
    file's content against the SHA-256 in its name). Reference checks belong to the owners."""
    if target_data_dir.exists() and any(target_data_dir.iterdir()):
        raise FileExistsError(f"{target_data_dir} is not empty")
    _mkdir_700(target_data_dir)
    db_target = target_data_dir / DB_NAME
    shutil.copyfile(backup_dir / DB_NAME, db_target)
    os.chmod(db_target, 0o600)
    database_ok = _integrity_ok(db_target)
    manifest_path = backup_dir / MANIFEST_NAME
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text())
        except ValueError:
            manifest = None
        expected = manifest.get("database_sha256") if isinstance(manifest, dict) else None
        database_ok = database_ok and expected == _sha256(db_target)
    restored = 0
    mismatched: list[str] = []
    for tree in _FILE_TREES:
        for source in (
            sorted((backup_dir / tree).rglob("*")) if (backup_dir / tree).is_dir() else []
        ):
            if not source.is_file() or _is_temp(source):
                continue
            relative = source.relative_to(backup_dir)
            target = target_data_dir / relative
            _mkdir_700(target.parent)
            shutil.copyfile(source, target)
            os.chmod(target, 0o600)
            restored += 1
            named = _HASH_RE.search(source.name)
            if named is not None and _sha256(target) != named.group(0):
                mismatched.append(relative.as_posix())
    return RestoreResult(
        target=target_data_dir,
        database_ok=database_ok,
        files_restored=restored,
        files_mismatched=tuple(mismatched),
    )

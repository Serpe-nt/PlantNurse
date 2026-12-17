"""Restore a backup into an EMPTY data directory: a wrapper around plantnurse.db.backup.restore_backup.

    python scripts/restore.py <backup-dir> <target-data-dir>

Stop the application first (docs/RUNBOOK.md, "Rollback"). The script refuses a non-empty target,
copies the database and the photo and art files (real copies, no links), checks the database
(PRAGMA integrity_check) and every file's content against the hash in its name, then asks the
photo and art stores whether every file their rows reference exists (app.md section 4, rule 5).
It prints what it restored and exits non-zero on any failure.
"""

from __future__ import annotations

import argparse
import asyncio
import sqlite3
import sys
from collections.abc import Mapping
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from plantnurse.app import build_app
from plantnurse.clock import SystemClock
from plantnurse.config import Settings, SettingsError
from plantnurse.db.backup import RestoreResult, restore_backup


async def check_references(
    settings: Settings, overrides: Mapping[type[object], object] | None = None
) -> list[str]:
    """Build the app (never prepare or start it) and ask the stores about their references.
    Returns the problems found; prints one line per store that was checked or skipped."""
    from plantnurse.domain.art import ArtLibrary
    from plantnurse.domain.services import Photos

    app = build_app(settings, SystemClock(), None, None, overrides=overrides)
    container = app.container
    problems: list[str] = []
    try:
        if container.has(Photos):
            photos = await container.get(Photos).verify_store()
            problems += [f"photo {h[:12]} is missing" for h in photos.missing]
            problems += [f"photo {h[:12]} does not match its hash" for h in photos.mismatched]
            print(f"photos: {photos.referenced} referenced, {len(problems)} problems")
        else:
            print("photos: reference check skipped (the photo store is not part of this build)")
        if container.has(ArtLibrary):
            art = await container.get(ArtLibrary).verify_store()
            problems += [str(problem) for problem in art.problems]
            print(f"art: {art.checked} checked, {len(art.problems)} problems")
        else:
            print("art: reference check skipped (the art library is not part of this build)")
    finally:
        await container.bot.session.close()
        await container.db.close()
    return problems


def main(
    argv: list[str] | None = None,
    *,
    settings: Settings | None = None,
    overrides: Mapping[type[object], object] | None = None,
) -> int:
    parser = argparse.ArgumentParser(prog="restore.py", description="Restore a backup.")
    parser.add_argument("backup_dir", type=Path)
    parser.add_argument("target_data_dir", type=Path)
    args = parser.parse_args(argv)
    failures: list[str] = []
    try:
        result: RestoreResult = restore_backup(args.backup_dir, args.target_data_dir)
    except (OSError, ValueError, sqlite3.Error) as exc:  # OSError covers FileExistsError
        print(f"restore failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(f"restored into {result.target}: {result.files_restored} photo and art files")
    if not result.database_ok:
        failures.append("database failed its integrity check or does not match the manifest")
    failures += [f"file does not match its hash: {name}" for name in result.files_mismatched]
    try:
        base = settings if settings is not None else Settings(_env_file=None)
        target_settings = base.model_copy(update={"data_dir": args.target_data_dir})
        if not failures:
            failures += asyncio.run(check_references(target_settings, overrides))
    except (SettingsError, OSError, RuntimeError, sqlite3.Error, SQLAlchemyError) as exc:
        failures.append(f"reference check could not run: {type(exc).__name__}: {exc}")
    if failures:
        for line in failures:
            print(f"FAIL {line}", file=sys.stderr)
        print(
            f"restore failed: {len(failures)} problem(s); {args.target_data_dir} was left as it is "
            "for inspection. Empty it before trying again.",
            file=sys.stderr,
        )
        return 1
    print("restore ok: database intact, every file matches its hash")
    return 0


if __name__ == "__main__":
    sys.exit(main())

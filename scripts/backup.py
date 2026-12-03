"""Take one backup by hand: a thin wrapper around plantnurse.db.backup.create_backup.

    docker compose exec -T plantnurse python scripts/backup.py [--note TEXT]

Exit 0 and one line with the backup path on success; non-zero and one line with the reason on
failure. The nightly job and the pre-migration backup call the same function.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys

from plantnurse.clock import Clock, SystemClock
from plantnurse.config import Settings, SettingsError
from plantnurse.db.backup import create_backup


def main(
    argv: list[str] | None = None, *, settings: Settings | None = None, clock: Clock | None = None
) -> int:
    parser = argparse.ArgumentParser(prog="backup.py", description="Take one backup now.")
    parser.add_argument("--note", default="", help="free text stored in the backup's manifest")
    args = parser.parse_args(argv)
    try:
        cfg = settings if settings is not None else Settings(_env_file=None)
        result = create_backup(cfg, clock or SystemClock(), "manual", note=args.note)
    except (SettingsError, OSError, RuntimeError, sqlite3.Error) as exc:
        reason = " ".join(f"{type(exc).__name__}: {exc}".split())
        print(f"backup failed: {reason}", file=sys.stderr)
        return 1
    print(
        f"backup ok: {result.path} (database {result.database_bytes} bytes, "
        f"{result.files_linked} files linked, {result.files_copied} copied)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

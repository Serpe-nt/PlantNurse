"""Print the AI spend report for a date range, month by month, from the ledger.

    uv run python scripts/ai_report.py --from 2026-12-01 --to 2026-12-31 [--zone Europe/Berlin]

It reads only through the LedgerQueries protocol (`plantnurse.ai.report`) and never writes. The household
time zone is the household's (its city's zone, else the settings default) unless --zone is given.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import date
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from plantnurse.ai.ledger_queries import SqlLedgerQueries
from plantnurse.ai.report import render_report
from plantnurse.clock import Clock, SystemClock
from plantnurse.config import Settings, SettingsError
from plantnurse.container import Database
from plantnurse.services.common.uow import UnitOfWork
from plantnurse.services.household.service import HouseholdService
from plantnurse.state import StateHandle


async def run(settings: Settings, clock: Clock, start: date, end: date, zone: str | None) -> str:
    """`zone` None means the household's own zone, read exactly as the app reads it."""
    db = Database(settings)
    try:
        if zone is None:
            household = HouseholdService(UnitOfWork(db, clock), settings.default_time_zone)
            zone = await household.time_zone()
        queries = SqlLedgerQueries(db, StateHandle("ai", db, clock), clock)
        return await render_report(queries, start, end, zone)
    finally:
        await db.close()


def main(
    argv: list[str] | None = None, *, settings: Settings | None = None, clock: Clock | None = None
) -> int:
    parser = argparse.ArgumentParser(prog="ai_report.py", description="AI spend report.")
    parser.add_argument("--from", dest="start", type=date.fromisoformat, required=True)
    parser.add_argument("--to", dest="end", type=date.fromisoformat, required=True)
    parser.add_argument("--zone", default=None, help="IANA zone (default: the household's)")
    args = parser.parse_args(argv)
    if args.end < args.start:
        print("--to is before --from", file=sys.stderr)
        return 2
    try:
        cfg = settings if settings is not None else Settings(_env_file=None)
    except SettingsError as exc:  # names variables, never values
        print(f"settings: {exc}", file=sys.stderr)
        return 2
    zone: str | None = args.zone
    try:
        ZoneInfo(zone or cfg.default_time_zone)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        parser.error(f"unknown time zone {zone or cfg.default_time_zone!r}")  # exits 2
    if not cfg.db_path.is_file():  # opening the engine would create an empty database
        print(f"no database yet at {cfg.db_path} (has the app started?)", file=sys.stderr)
        return 2
    print(asyncio.run(run(cfg, clock or SystemClock(), args.start, args.end, zone)), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

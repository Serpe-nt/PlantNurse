"""Acceptance 11: the report prints every section from a ledger fixture, in a stable order (snapshot)."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from scripts import ai_report

from plantnurse.ai.ledger import Ledger
from plantnurse.ai.ledger_queries import SqlLedgerQueries
from plantnurse.ai.report import render_report
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Database
from plantnurse.domain.ai import AiCallRecord, AttemptUsage
from plantnurse.domain.enums import Effort, Route, RouterStage
from plantnurse.state import StateHandle
from tests.ai.conftest import seed_plants

SNAPSHOT = Path(__file__).parent / "snapshots" / "ai_report.txt"
SONNET, OPUS = "claude-sonnet-5-5", "claude-opus-5-5"


def call(route: Route, model: str, at: datetime, **kw: object) -> AiCallRecord:
    usage = {
        k: kw.pop(k)
        for k in ("input_tokens", "output_tokens", "cache_write_1h_tokens", "cache_read_tokens")
        if k in kw
    }
    return AiCallRecord(
        route=route,
        requested_model=model,
        served_model=model,
        effort=Effort.low,
        prompt_version_shared="shared_v1",
        prompt_version_route=f"{route.value}_v1",
        attempts=(AttemptUsage(model=model, **usage),),
        started_at=at,
        **{"stop_reason": "end_turn", **kw},
    )


async def fill(ledger: Ledger, db: Database) -> None:
    a, b = await seed_plants(db, ["Fern", "Basil"])

    def t(day: int, hour: int) -> datetime:
        return datetime(2026, 11, day, hour, 0, tzinfo=UTC)

    def d(day: int, hour: int) -> datetime:
        return datetime(2026, 12, day, hour, 0, tzinfo=UTC)

    rows = [
        call(Route.chat, SONNET, t(30, 22), plant_id=a, session_id="s", input_tokens=500,
             cache_write_1h_tokens=2000, output_tokens=300),
        call(Route.chat, SONNET, d(2, 9), plant_id=a, session_id="s", input_tokens=200,
             cache_read_tokens=2400, output_tokens=250, clamped_fields=("reason",)),
        call(Route.daily_decision, SONNET, d(3, 5), plant_id=b, input_tokens=900, cache_read_tokens=100,
             output_tokens=400, clamped_fields=("reason", "confidence")),
        call(Route.rescue_plan, OPUS, d(4, 7), plant_id=b, input_tokens=4000, output_tokens=9000),
        call(Route.diagnose, SONNET, d(5, 8), plant_id=a, input_tokens=3000, output_tokens=800,
             stop_reason="refusal", refusal_category="bio", error_kind="refused"),
    ]  # fmt: skip
    for row in rows:
        await ledger.record_call(row)
    await ledger.record_router_stage(RouterStage.lexical, d(3, 6))


async def test_the_report_has_every_section_in_a_stable_order(
    db: Database, ledger: Ledger, queries: SqlLedgerQueries
) -> None:
    await fill(ledger, db)
    text = await render_report(queries, date(2026, 11, 1), date(2026, 12, 31), "Europe/Berlin")
    assert text == await render_report(
        queries, date(2026, 11, 1), date(2026, 12, 31), "Europe/Berlin"
    )
    for heading in (
        "-- spend and tokens by route and served model",
        "-- cache reads per route (measured, expected minimum)",
        "-- router stages",
        "-- clamps by route and field",
        "-- refusals by category and fallback-served calls",
        "-- cost per plant",
        "most expensive calls",
    ):
        assert heading in text
    assert text.index("== 2026-11") < text.index("== 2026-12")  # months oldest first
    if os.environ.get("UPDATE_AI_SNAPSHOTS"):  # on purpose only; a deleted snapshot fails
        SNAPSHOT.parent.mkdir(exist_ok=True)
        SNAPSHOT.write_text(text, encoding="utf-8")
    assert SNAPSHOT.exists(), "no snapshot for the report: run with UPDATE_AI_SNAPSHOTS=1"
    assert text == SNAPSHOT.read_text(encoding="utf-8")


def test_the_script_prints_the_same_report_from_the_database(
    migrated_db: Settings, manual_clock: ManualClock, capsys: pytest.CaptureFixture[str]
) -> None:
    import asyncio

    async def arrange() -> None:
        db = Database(migrated_db)
        try:
            state = StateHandle("ai", db, manual_clock)

            async def zone() -> str:
                return "Europe/Berlin"

            await fill(Ledger(db, state, manual_clock, zone), db)
        finally:
            await db.close()

    asyncio.run(arrange())
    code = ai_report.main(
        ["--from", "2026-11-01", "--to", "2026-12-31", "--zone", "Europe/Berlin"],
        settings=migrated_db,
        clock=manual_clock,
    )
    assert code == 0 and capsys.readouterr().out == SNAPSHOT.read_text(encoding="utf-8")
    assert ai_report.main(["--from", "2026-12-31", "--to", "2026-12-01"], settings=migrated_db) == 2

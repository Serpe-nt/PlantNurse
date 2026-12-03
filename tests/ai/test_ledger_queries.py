"""Acceptance 13: each query against a fixture with hand-computed answers, month boundaries in a
non-UTC zone, stable order for ties, validation and the 0.5 s bound on a synthetic year of 15,000 rows."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta

import pytest

from plantnurse.ai.ledger import Ledger
from plantnurse.ai.ledger_queries import SqlLedgerQueries
from plantnurse.clock import ManualClock
from plantnurse.container import Database
from plantnurse.db.models.ai import AiCallRow
from plantnurse.domain.ai import AiCallRecord, AttemptUsage, LocalDateRange, MonthRef
from plantnurse.domain.enums import Effort, Route, RouterStage
from plantnurse.domain.errors import ValidationFailed
from tests.ai.conftest import ZONE, seed_plants

S, OP = "claude-sonnet-5-5", "claude-opus-5-5"
APRIL = MonthRef(year=2026, month=4, time_zone=ZONE)


def use(model: str = S, **tokens: int) -> AttemptUsage:
    return AttemptUsage(model=model, **tokens)


def rec(route: Route, at: datetime, *attempts: AttemptUsage, **changes: object) -> AiCallRecord:
    base: dict[str, object] = {
        "route": route,
        "requested_model": S,
        "served_model": S,
        "effort": Effort.low,
        "prompt_version_shared": "shared_v1",
        "prompt_version_route": f"{route.value}_v1",
        "attempts": attempts or (use(input_tokens=100, output_tokens=10),),
        "started_at": at,
    }
    return AiCallRecord(**{**base, **changes})


async def test_spend_by_route_and_model_in_route_then_model_order(
    ledger: Ledger, queries: SqlLedgerQueries
) -> None:
    at = datetime(2026, 4, 10, 9, 0, tzinfo=UTC)
    await ledger.record_call(rec(Route.weekly_review, at, use(input_tokens=1000)))  # 2,000
    await ledger.record_call(
        rec(Route.identify, at, use(input_tokens=1000, output_tokens=100))
    )  # 3,000
    await ledger.record_call(
        rec(
            Route.identify,
            at,
            use(input_tokens=500),
            served_model="claude-sonnet-5",
            fallback_served=True,
        )
    )  # 1,000
    await ledger.record_call(
        rec(Route.identify, at, use(input_tokens=1000, output_tokens=100))
    )  # 3,000
    rows = await queries.spend_by_route_model(APRIL)
    got = [(r.route, r.served_model, r.totals.calls, r.totals.cost_micros) for r in rows]
    assert got == [
        (Route.identify, "claude-sonnet-5", 1, 1_000),
        (Route.identify, S, 2, 6_000),
        (Route.weekly_review, S, 1, 2_000),
    ]
    assert rows[1].totals.input_tokens == 2000 and rows[1].totals.output_tokens == 200


async def test_month_boundaries_in_a_non_utc_zone(
    ledger: Ledger, queries: SqlLedgerQueries
) -> None:
    for at in (
        datetime(2026, 3, 31, 21, 59, tzinfo=UTC),  # March 31 23:59 in Berlin (UTC+2)
        datetime(2026, 3, 31, 22, 0, tzinfo=UTC),  # April 1 00:00 in Berlin: first instant of April
        datetime(2026, 4, 30, 21, 59, tzinfo=UTC),  # April 30 23:59 in Berlin
        datetime(2026, 4, 30, 22, 0, tzinfo=UTC),  # May 1 00:00 in Berlin
    ):
        await ledger.record_call(rec(Route.router, at))
    berlin = await queries.monthly_totals(APRIL, APRIL)
    utc = await queries.monthly_totals(
        MonthRef(year=2026, month=4, time_zone="UTC"), MonthRef(year=2026, month=4, time_zone="UTC")
    )
    assert [m.totals.calls for m in berlin] == [2]
    assert [m.totals.calls for m in utc] == [2]  # both rows of April 30 are April in UTC
    march = await queries.spend_by_route_model(MonthRef(year=2026, month=3, time_zone=ZONE))
    assert march[0].totals.calls == 1


async def test_monthly_totals_across_a_year_end_and_validation(
    ledger: Ledger, queries: SqlLedgerQueries
) -> None:
    await ledger.record_call(
        rec(Route.router, datetime(2026, 12, 31, 23, 30, tzinfo=UTC))
    )  # Jan 1 Berlin
    rows = await queries.monthly_totals(
        MonthRef(year=2026, month=11, time_zone=ZONE), MonthRef(year=2027, month=2, time_zone=ZONE)
    )
    assert [(r.year, r.month, r.totals.calls) for r in rows] == [
        (2026, 11, 0),
        (2026, 12, 0),
        (2027, 1, 1),
        (2027, 2, 0),
    ]
    with pytest.raises(ValidationFailed):
        await queries.monthly_totals(
            MonthRef(year=2020, month=1, time_zone=ZONE),
            MonthRef(year=2023, month=1, time_zone=ZONE),
        )
    with pytest.raises(ValidationFailed):
        await queries.monthly_totals(APRIL, MonthRef(year=2026, month=5, time_zone="UTC"))
    assert (
        len(
            await queries.monthly_totals(
                MonthRef(year=2024, month=1, time_zone=ZONE),
                MonthRef(year=2026, month=12, time_zone=ZONE),
            )
        )
        == 36
    )  # exactly 36 months is allowed


async def test_cache_reads_ratio_is_reads_over_all_prompt_tokens(
    ledger: Ledger, queries: SqlLedgerQueries
) -> None:
    at = datetime(2026, 4, 10, 9, 0, tzinfo=UTC)
    await ledger.record_call(
        rec(Route.chat, at, use(input_tokens=100, cache_write_1h_tokens=300, cache_read_tokens=0))
    )
    await ledger.record_call(
        rec(Route.chat, at, use(input_tokens=100, cache_write_5m_tokens=100, cache_read_tokens=700))
    )
    await ledger.record_call(rec(Route.router, at, use()))
    rows = await queries.cache_reads(APRIL)
    chat, router = rows
    assert (chat.route, chat.calls, chat.prompt_tokens, chat.cache_read_tokens) == (
        Route.chat,
        2,
        1300,
        700,
    )
    assert chat.read_ratio == pytest.approx(700 / 1300)
    assert (chat.cache_write_1h_tokens, chat.cache_write_5m_tokens) == (300, 100)
    assert (router.route, router.read_ratio) == (Route.router, 0.0)  # no prompt tokens: 0.0


async def test_clamp_counts_count_a_field_once_per_row(
    ledger: Ledger, queries: SqlLedgerQueries
) -> None:
    at = datetime(2026, 4, 10, 9, 0, tzinfo=UTC)
    await ledger.record_call(rec(Route.identify, at, clamped_fields=("confidence",)))
    await ledger.record_call(
        rec(Route.daily_decision, at, clamped_fields=("reason", "reason", "action"))
    )
    await ledger.record_call(rec(Route.daily_decision, at, clamped_fields=("reason",)))
    rows = await queries.clamp_counts(APRIL)
    assert [(r.route, r.field, r.count) for r in rows] == [
        (Route.identify, "confidence", 1),
        (Route.daily_decision, "action", 1),
        (Route.daily_decision, "reason", 2),
    ]


async def test_refusals_and_fallback_served_calls(
    ledger: Ledger, queries: SqlLedgerQueries
) -> None:
    at = datetime(2026, 4, 10, 9, 0, tzinfo=UTC)
    for category in ("bio", "bio", None, "cyber"):
        await ledger.record_call(
            rec(Route.chat, at, stop_reason="refusal", refusal_category=category)
        )
    await ledger.record_call(rec(Route.chat, at, fallback_served=True, stop_reason="end_turn"))
    await ledger.record_call(rec(Route.chat, at, stop_reason="end_turn"))
    await ledger.record_call(
        rec(Route.diagnose, at, stop_reason="refusal", refusal_category="general_harms")
    )
    rows = await queries.refusals(APRIL)
    assert [(r.route, r.category, r.refused, r.fallback_served) for r in rows] == [
        (Route.diagnose, "general_harms", 1, 0),
        (Route.chat, None, 1, 1),
        (Route.chat, "bio", 2, 0),
        (Route.chat, "cyber", 1, 0),
    ]


async def test_cost_per_plant_highest_first_with_ties_by_id(
    ledger: Ledger, queries: SqlLedgerQueries, db: Database
) -> None:
    a, b, c = await seed_plants(db, ["A", "B", "C"])
    at = datetime(2026, 4, 10, 9, 0, tzinfo=UTC)
    for plant, tokens in ((b, 1000), (a, 1000), (c, 5000)):
        await ledger.record_call(rec(Route.diagnose, at, use(input_tokens=tokens), plant_id=plant))
    await ledger.record_call(rec(Route.router, at, use(input_tokens=9999)))  # no plant: excluded
    rows = await queries.cost_per_plant(APRIL)
    assert [(r.plant_id, r.calls, r.cost_micros) for r in rows] == [
        (c, 1, 10_000),
        (a, 1, 2_000),
        (b, 1, 2_000),
    ]


async def test_month_to_date_stops_at_now(
    ledger: Ledger, queries: SqlLedgerQueries, manual_clock: ManualClock
) -> None:
    now = manual_clock.now()  # 2026-12-01 05:00 UTC, 06:00 in Berlin
    await ledger.record_call(
        rec(Route.router, now - timedelta(hours=7), use(input_tokens=1000))
    )  # Nov 30 23:00 in Berlin: November
    await ledger.record_call(rec(Route.router, now - timedelta(hours=1), use(input_tokens=1000)))
    await ledger.record_call(rec(Route.router, now, use(input_tokens=1000)))
    await ledger.record_call(rec(Route.router, now + timedelta(minutes=1), use(input_tokens=1000)))
    spend = await queries.month_to_date_spend(ZONE)
    assert (spend.year, spend.month, spend.cost_micros) == (2026, 12, 4_000)
    nov = await queries.month_to_date_spend("America/Los_Angeles")  # still Nov 30 21:00 there
    assert (nov.year, nov.month, nov.cost_micros) == (2026, 11, 6_000)


async def test_most_expensive_calls_order_and_inclusive_local_dates(
    ledger: Ledger, queries: SqlLedgerQueries
) -> None:
    day = datetime(2026, 4, 10, 9, 0, tzinfo=UTC)
    first = await ledger.record_call(rec(Route.router, day, use(input_tokens=5000)))
    tie_later = await ledger.record_call(
        rec(Route.router, day + timedelta(hours=1), use(input_tokens=5000))
    )
    tie_same = await ledger.record_call(
        rec(Route.router, day + timedelta(hours=1), use(input_tokens=5000))
    )
    cheap = await ledger.record_call(rec(Route.router, day, use(input_tokens=10)))
    outside = await ledger.record_call(
        rec(Route.router, datetime(2026, 4, 11, 22, 0, tzinfo=UTC), use(input_tokens=99999))
    )  # Apr 12 Berlin
    period = LocalDateRange(start=date(2026, 4, 10), end=date(2026, 4, 11), time_zone=ZONE)
    rows = await queries.most_expensive_calls(period, limit=10)
    assert [r.ai_call_id for r in rows] == [first, tie_later, tie_same, cheap]
    assert outside not in [r.ai_call_id for r in rows]
    assert [r.ai_call_id for r in await queries.most_expensive_calls(period, limit=2)] == [
        first,
        tie_later,
    ]
    assert (
        rows[0].served_model == S and rows[0].input_tokens == 5000 and rows[0].cost_micros == 10_000
    )


async def test_cache_warnings(ledger: Ledger, queries: SqlLedgerQueries) -> None:
    low = use(input_tokens=700, cache_read_tokens=300)
    at = datetime(2026, 4, 10, 9, 0, tzinfo=UTC)
    for _ in range(20):  # exactly the minimum number of calls
        await ledger.record_call(rec(Route.chat, at, low))
    for _ in range(19):
        await ledger.record_call(
            rec(Route.daily_decision, at, use(input_tokens=500, cache_read_tokens=100))
        )  # 0.167 < 0.3
    for _ in range(25):
        await ledger.record_call(
            rec(Route.photo_compare, at, use(input_tokens=700, cache_read_tokens=300))
        )  # 0.3 >= 0.2
    for _ in range(25):
        await ledger.record_call(rec(Route.router, at, low))
    rows = {w.route: w for w in await queries.cache_warnings(APRIL)}
    assert list(rows) == [  # route order, only routes with an expected minimum
        Route.daily_decision,
        Route.chat,
        Route.general_chat,
        Route.photo_compare,
        Route.weekly_review,
    ]
    assert rows[Route.chat].flagged and rows[Route.chat].measured_ratio == pytest.approx(0.3)
    assert rows[Route.chat].expected_min == 0.6 and rows[Route.chat].calls == 20
    assert not rows[Route.daily_decision].flagged and rows[Route.daily_decision].calls == 19
    assert not rows[Route.photo_compare].flagged
    assert (rows[Route.general_chat].calls, rows[Route.general_chat].flagged) == (0, False)
    assert Route.router not in rows


async def test_router_stage_counts_read_the_counters(
    ledger: Ledger, queries: SqlLedgerQueries
) -> None:
    at = datetime(2026, 4, 10, 9, 0, tzinfo=UTC)
    for stage in (RouterStage.lexical, RouterStage.lexical, RouterStage.general):
        await ledger.record_router_stage(stage, at)
    rows = await queries.router_stage_counts(APRIL)
    assert [r.stage for r in rows] == list(RouterStage) and [r.count for r in rows] == [
        0,
        0,
        2,
        0,
        0,
        1,
    ]


async def test_validation(queries: SqlLedgerQueries) -> None:
    for month in (0, 13):
        with pytest.raises(ValidationFailed):
            await queries.spend_by_route_model(MonthRef(year=2026, month=month, time_zone=ZONE))
    with pytest.raises(ValidationFailed):
        await queries.router_stage_counts(MonthRef(year=2026, month=1, time_zone="Mars/Olympus"))
    with pytest.raises(ValidationFailed):
        await queries.month_to_date_spend("Mars/Olympus")
    period = LocalDateRange(start=date(2026, 4, 1), end=date(2026, 4, 2), time_zone=ZONE)
    for limit in (0, 101):
        with pytest.raises(ValidationFailed):
            await queries.most_expensive_calls(period, limit=limit)
    with pytest.raises(ValidationFailed):
        await queries.most_expensive_calls(
            LocalDateRange(start=date(2026, 4, 3), end=date(2026, 4, 2), time_zone=ZONE)
        )


async def test_every_query_answers_in_under_half_a_second_on_a_synthetic_year(
    queries: SqlLedgerQueries, db: Database
) -> None:
    plants = await seed_plants(db, [f"P{i}" for i in range(20)])
    routes = list(Route)
    start = datetime(2026, 1, 1, tzinfo=UTC)
    rows = [
        AiCallRow(
            route=routes[i % len(routes)],
            requested_model=S,
            served_model=S,
            fallback_served=i % 50 == 0,
            effort=Effort.low,
            is_batch=False,
            prompt_version_shared="shared_v1",
            prompt_version_route="r_v1",
            input_tokens=1000 + i % 7,
            output_tokens=200,
            cache_write_5m_tokens=100,
            cache_write_1h_tokens=0,
            cache_read_tokens=500,
            cost_micros=3000 + i % 11,
            cost_unknown=False,
            stop_reason="refusal" if i % 40 == 0 else "end_turn",
            refusal_category="bio" if i % 40 == 0 else None,
            clamped_fields=["reason"] if i % 9 == 0 else [],
            plant_id=plants[i % len(plants)],
            started_at=start + timedelta(minutes=35 * i),  # 15,000 calls, about 365 days
        )
        for i in range(15_000)
    ]
    async with db.transaction() as session:
        session.add_all(rows)
    june = MonthRef(year=2026, month=6, time_zone=ZONE)
    year = LocalDateRange(start=date(2026, 1, 1), end=date(2026, 12, 31), time_zone=ZONE)
    jobs: dict[str, Callable[[], Awaitable[object]]] = {
        "spend_by_route_model": lambda: queries.spend_by_route_model(june),
        "monthly_totals": lambda: queries.monthly_totals(
            MonthRef(year=2026, month=1, time_zone=ZONE),
            MonthRef(year=2026, month=12, time_zone=ZONE),
        ),
        "cache_reads": lambda: queries.cache_reads(june),
        "router_stage_counts": lambda: queries.router_stage_counts(june),
        "clamp_counts": lambda: queries.clamp_counts(june),
        "refusals": lambda: queries.refusals(june),
        "cost_per_plant": lambda: queries.cost_per_plant(june),
        "month_to_date_spend": lambda: queries.month_to_date_spend(ZONE),
        "most_expensive_calls": lambda: queries.most_expensive_calls(year, limit=100),
        "cache_warnings": lambda: queries.cache_warnings(june),
    }
    for name, job in jobs.items():
        best = float("inf")
        for _ in range(
            3
        ):  # best of three: scheduler noise under load must not fail the 0.5 s requirement
            began = time.perf_counter()
            await job()
            best = min(best, time.perf_counter() - began)
        assert best < 0.5, name

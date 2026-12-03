"""Acceptance 7: the dated three-year archive, resumable, rolling forward after 15 January."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from plantnurse.domain.events import ArchiveRevisedEvent
from plantnurse.state import StateHandle
from plantnurse.weather import store
from plantnurse.weather.parse import ArchiveHour
from tests.weather.conftest import World, at
from tests.weather.openmeteo import ARCHIVE_HOST, default_ghi

HOUR = timedelta(hours=1)


async def years_held(world: World, location_id: int) -> dict[int, int]:
    async with world.db.session() as session:
        return await store.archive_year_counts(session, location_id)


async def revised(world: World) -> list[ArchiveRevisedEvent]:
    seen: list[ArchiveRevisedEvent] = []

    async def collect(event: ArchiveRevisedEvent) -> None:
        seen.append(event)

    world.bus.subscribe(ArchiveRevisedEvent, "test.revised", collect)
    return seen


async def test_three_complete_years_one_request_each_with_every_hour_dated(world: World) -> None:
    seen = await revised(world)
    loc = await world.set_location()
    await world.service.archive_job()
    await world.bus.drain()
    assert world.om.archive_years_asked() == [2023, 2024, 2025]  # the three newest complete years
    for request in world.om.to(ARCHIVE_HOST):
        year = request.url.params["start_date"][:4]
        assert request.url.params["start_date"] == f"{year}-01-01"
        assert request.url.params["end_date"] == f"{year}-12-31"
    assert await years_held(world, loc.id) == {2023: 8760, 2024: 8784, 2025: 8760}
    async with world.db.session() as session:
        assert await store.archive_revision(session, loc.id) == 2025
        rows = await store.archive_hours(session, loc.id, at(2022, 12, 31, 23), at(2023, 1, 1, 1))
    assert [r.hour_end for r in rows] == [at(2023, 1, 1, 0), at(2023, 1, 1, 1)]
    assert [(e.revision, e.first_year, e.last_year, e.location_id) for e in seen] == [
        (2025, 2023, 2025, loc.id)
    ]


async def test_hours_are_kept_dated_never_averaged_by_month_or_hour_of_day(world: World) -> None:
    loc = await world.set_location()
    world.om.archive_ghi = lambda h: default_ghi(h) + 10.0 * (h.year - 2022)
    await world.service.archive_job()
    async with world.db.session() as session:
        noon = [
            (await store.archive_hours(session, loc.id, at(y, 6, 21, 11), at(y, 6, 21, 12)))[0]
            for y in (2023, 2024, 2025)
        ]
    assert [n.hour_end.year for n in noon] == [2023, 2024, 2025]
    assert len({n.ghi for n in noon}) == 3  # three separate dated values, not one average
    assert noon[1].ghi - noon[0].ghi == 10.0


async def test_a_failure_in_year_two_resumes_with_years_two_and_three_only(world: World) -> None:
    seen = await revised(world)
    loc = await world.set_location()
    world.om.archive_fail_years = {2024}
    await world.service.archive_job()
    assert await years_held(world, loc.id) == {2023: 8760}
    assert 2025 not in world.om.archive_years_asked()
    await world.service.archive_job()  # inside the 15-minute wait: no request at all
    assert world.om.archive_years_asked().count(2024) == 4  # one try and three retries, once
    world.clock.advance(timedelta(minutes=14))
    await world.service.archive_job()
    assert world.om.archive_years_asked().count(2024) == 4
    world.clock.advance(timedelta(minutes=1))
    world.om.archive_fail_years = set()
    world.om.requests.clear()
    await world.service.archive_job()
    assert world.om.archive_years_asked() == [2024, 2025]
    assert await years_held(world, loc.id) == {2023: 8760, 2024: 8784, 2025: 8760}
    await world.bus.drain()
    assert len(seen) == 1  # the revision completed once


async def test_a_year_missing_hours_is_not_stored_and_is_retried_later(world: World) -> None:
    seen = await revised(world)
    loc = await world.set_location()
    world.om.archive_truncate_years = {2023}
    await world.service.archive_job()
    assert await years_held(world, loc.id) == {}
    await world.bus.drain()
    assert seen == []
    world.om.archive_truncate_years = set()
    world.clock.advance(timedelta(minutes=15))
    await world.service.archive_job()
    assert set(await years_held(world, loc.id)) == {2023, 2024, 2025}


async def test_a_complete_current_archive_makes_no_request(world: World) -> None:
    await world.set_location()
    await world.service.archive_job()
    world.om.requests.clear()
    for _ in range(3):
        await world.service.archive_job()
    assert world.om.requests == []


async def test_roll_forward_after_15_january_drops_the_oldest_year_and_emits_once(
    world: World,
) -> None:
    seen = await revised(world)
    loc = await world.set_location()
    await world.service.archive_job()
    world.om.requests.clear()
    world.clock.set(at(2027, 1, 14, 12))  # household date 14 January: still 2023-2025
    await world.service.archive_job()
    assert world.om.requests == []
    world.clock.set(at(2027, 1, 15, 12))
    await world.service.archive_job()
    assert world.om.archive_years_asked() == [2026]  # only the newer year
    assert await years_held(world, loc.id) == {2024: 8784, 2025: 8760, 2026: 8760}
    async with world.db.session() as session:
        assert await store.archive_revision(session, loc.id) == 2026
        assert not await store.sun_year_exists(session, loc.id, 2023)  # its positions go too
        assert await store.sun_year_exists(session, loc.id, 2026)
        assert await store.sun_year_exists(session, loc.id, 2027)  # the forecast year
    await world.service.archive_job()
    await world.bus.drain()
    assert [(e.revision, e.first_year, e.last_year) for e in seen] == [
        (2025, 2023, 2025),
        (2026, 2024, 2026),
    ]
    assert len(world.om.requests) == 1


async def test_the_household_date_decides_the_roll_not_the_utc_date(world: World) -> None:
    """15 January 00:30 in Berlin is still 14 January in UTC: the household date rules."""
    await world.set_location()
    await world.service.archive_job()
    world.om.requests.clear()
    world.clock.set(datetime(2027, 1, 14, 23, 30, tzinfo=UTC))  # 00:30 on 15 January in Berlin
    await world.service.archive_job()
    assert world.om.archive_years_asked() == [2026]


async def test_archive_hours_feed_the_light_inputs_with_snow_albedo(
    world: World,
) -> None:
    loc = await world.set_location()
    rows = [
        ArchiveHour(at(2025, 1, 1, 1) + i * HOUR, 10.0, 20.0, 5.0, 15.0, -3.0, snow)
        for i, snow in enumerate((0.05, 0.02, 0.019, None))
    ]
    async with world.db.transaction() as session:
        await store.put_archive_year(session, loc.id, rows)
    async with world.db.session() as session:
        inputs = await store.hourly_inputs(
            session, loc.id, at(2025, 1, 1, 0), at(2025, 1, 1, 5), source="archive"
        )
    assert [(i.beam_horizontal, i.diffuse_horizontal, i.albedo) for i in inputs] == [
        (10.0, 5.0, 0.6),
        (10.0, 5.0, 0.6),
        (10.0, 5.0, 0.2),
        (10.0, 5.0, 0.2),
    ]


# --- holes in the archive and the retry back-off ---------------------------------------------


async def retry_state(world: World) -> dict[str, object] | None:
    state = StateHandle("weather", world.db, world.clock)
    async with world.db.session() as session:
        value = await state.get(session, "archive_retry_after")
    return value if isinstance(value, dict) else None  # type: ignore[return-value]


async def test_a_few_null_radiation_hours_are_gaps_and_the_year_completes(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    seen = await revised(world)
    loc = await world.set_location()
    holes = {at(2023, 6, 1, h) for h in range(10, 15)}  # 5 hours: far under 1% of 8760
    world.om.archive_null_hours = holes
    with caplog.at_level("WARNING", logger="plantnurse.weather.service"):
        await world.service.archive_job()
    assert await years_held(world, loc.id) == {2023: 8755, 2024: 8784, 2025: 8760}
    async with world.db.session() as session:
        assert await store.archive_years_held(session, loc.id) == (2023, 2024, 2025)
        read = await store.archive_hours(session, loc.id, at(2023, 5, 31, 23), at(2023, 6, 2, 0))
        inputs = await store.hourly_inputs(
            session, loc.id, at(2023, 5, 31, 23), at(2023, 6, 2, 0), source="archive"
        )
    assert holes.isdisjoint({r.hour_end for r in read})  # left out, never filled
    assert holes.isdisjoint({i.hour_end for i in inputs})
    assert len(read) == 24 - 5 + 1  # hour_end 1 June 00:00 to 2 June 00:00
    gap_logs = [r for r in caplog.records if r.getMessage() == "archive year has radiation gaps"]
    assert [(r.year, r.gap_hours, r.hours) for r in gap_logs] == [(2023, 5, 8760)]  # type: ignore[attr-defined]
    assert await retry_state(world) is None
    await world.bus.drain()
    assert len(seen) == 1
    assert isinstance(await world.service.dark_months(), tuple)  # the archive is usable


async def test_the_allowance_is_one_percent_of_the_years_hours(world: World) -> None:
    loc = await world.set_location()
    world.om.archive_null_hours = {
        at(2023, 1, 2) + HOUR * i for i in range(87)
    }  # exactly 1% of 8760: floor 87
    await world.service.archive_job()
    assert (await years_held(world, loc.id))[2023] == 8760 - 87


async def test_over_one_percent_nulls_is_a_failed_fetch_and_the_wait_doubles_to_a_cap(
    world: World,
) -> None:
    seen = await revised(world)
    loc = await world.set_location()
    world.om.archive_null_hours = {at(2024, 1, 2) + HOUR * i for i in range(100)}  # over 87
    gaps: list[timedelta] = []
    for _ in range(10):
        await world.service.archive_job()
        state = await retry_state(world)
        assert state is not None
        until = datetime.fromisoformat(str(state["until"]))
        gaps.append(until - world.clock.now())
        assert until > world.clock.now()
        world.clock.set(until)
    minutes = [int(g.total_seconds() // 60) for g in gaps]
    assert minutes == [15, 30, 60, 120, 240, 480, 960, 1440, 1440, 1440]  # capped at 24 h
    assert await years_held(world, loc.id) == {2023: 8760}  # 2024 never stored
    await world.bus.drain()
    assert seen == []


async def test_a_success_resets_the_back_off(world: World) -> None:
    await world.set_location()
    holes = {at(2024, 1, 2) + HOUR * i for i in range(100)}
    world.om.archive_null_hours = holes
    for _ in range(3):  # failures: waits of 15, 30 and 60 minutes
        await world.service.archive_job()
        state = await retry_state(world)
        assert state is not None
        world.clock.set(datetime.fromisoformat(str(state["until"])))
    world.om.archive_null_hours = set()
    await world.service.archive_job()  # the hole is fixed: the archive completes
    assert await retry_state(world) is None
    world.clock.set(
        at(2027, 1, 15, 12)
    )  # a roll-forward fetch that fails starts again at 15 minutes
    world.om.archive_null_hours = {at(2026, 1, 2) + HOUR * i for i in range(100)}
    await world.service.archive_job()
    state = await retry_state(world)
    assert state is not None
    assert datetime.fromisoformat(str(state["until"])) - world.clock.now() == timedelta(minutes=15)
    assert state["failures"] == 1

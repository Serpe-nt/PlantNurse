"""The spring wake-up round (engine.md section 4 rule 1; owner decision 2026-12-13): once a year, on the
first evaluation on or after the growing start, repot checks and the first feed arrive together."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any, cast

import pytest

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    ChoreCadence,
    PlantStatus,
    StatusSource,
    TaskKind,
    TaskOrigin,
    TaskState,
)
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.light_weather import Weather
from plantnurse.domain.services import NewOccurrence, Occurrence, Plant
from plantnurse.engine.care_windows import constants as k
from plantnurse.engine.care_windows import planner as pl
from plantnurse.engine.care_windows import reconcile_occurrences
from tests.contracts.light_weather import ELEV, LAT, LON, ZONE
from tests.engine.care_windows.conftest import occurrences_of
from tests.engine.conftest import EngineWorld
from tests.fakes.light_weather import FakeWeather

APRIL_1 = datetime(2027, 4, 1, 10, 0, tzinfo=UTC)  # dark months October to March (the fallback)
APRIL_3 = datetime(2027, 4, 3, 10, 0, tzinfo=UTC)


async def put(w: EngineWorld, pid: PlantId, kind: TaskKind, due: date) -> OccurrenceId:
    """The plant's open recurrence item of that kind (made if missing), re-dated to `due`."""
    found = [
        o
        for o in await occurrences_of(w, pid, kind, origin=TaskOrigin.recurrence)
        if o.state is TaskState.open
    ]
    window = await w.engine.window_for(kind, TaskOrigin.recurrence, pid, due)
    if found:
        await w.tasks.redate(
            SYSTEM,
            found[0].id,
            due_on=due,
            earliest_on=window.earliest_on,
            latest_on=window.latest_on,
            reset_original=True,
        )
        return found[0].id
    w._n += 1
    made = await w.tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=pid,
            kind=kind,
            origin=TaskOrigin.recurrence,
            due_on=due,
            earliest_on=window.earliest_on,
            latest_on=window.latest_on,
            idempotency_key=f"spring-test:{w._n}",
        ),
    )
    return made.id


async def get(w: EngineWorld, oid: OccurrenceId) -> Occurrence:
    return await w.tasks.get(oid)


async def marker(w: EngineWorld, year: int) -> object:
    state = w.container.state_for(k.PACKAGE)
    async with w.db.session() as session:
        return await state.get(session, f"{k.SPRING_MARKER_PREFIX}{year}")


async def test_a_retry_skips_the_plants_already_woken(
    engine_world: EngineWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Final QA round E6: a member skipped plant a's feed after the first run; the retry for plant b
    must not pull it again."""
    w = engine_world
    w.clock.set(APRIL_1)
    a, b = [await w.new_plant() for _ in range(2)]
    await w.drain()
    feed_a = await put(w, a, TaskKind.feed, date(2027, 4, 20))
    await put(w, b, TaskKind.repot_check, date(2027, 8, 1))
    wake = pl.Planner._wake_plant
    broken = {"on": True}

    async def flaky(self: pl.Planner, plant: Plant, day: date, dark_from: datetime) -> None:
        if plant.id == b and broken["on"]:
            raise RuntimeError("boom")
        await wake(self, plant, day, dark_from)

    monkeypatch.setattr(pl.Planner, "_wake_plant", flaky)
    await reconcile_occurrences(w.container, date(2027, 4, 1))
    assert (await get(w, feed_a)).due_on == date(2027, 4, 1)
    assert await marker(w, 2027) is None
    await w.tasks.cancel(w.admin, feed_a, reason="skip")
    await w.drain()
    broken["on"] = False
    w.clock.set(APRIL_3)
    await reconcile_occurrences(w.container, date(2027, 4, 3))
    assert await marker(w, 2027) is not None
    feeds = await occurrences_of(w, a, TaskKind.feed)
    assert all(o.due_on != date(2027, 4, 3) for o in feeds if o.state is TaskState.open)


async def test_the_wake_up_moves_repot_checks_due_within_180_days_and_leaves_the_rest(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    w.clock.set(APRIL_1)
    soon, far, past = [await w.new_plant() for _ in range(3)]
    await w.drain()
    a = await put(w, soon, TaskKind.repot_check, date(2027, 8, 1))
    b = await put(w, far, TaskKind.repot_check, date(2027, 11, 1))
    c = await put(w, past, TaskKind.repot_check, date(2027, 3, 30))
    await reconcile_occurrences(w.container, date(2027, 4, 1))
    moved = await get(w, a)
    assert moved.due_on == date(2027, 4, 1)
    window = await w.engine.window_for(
        TaskKind.repot_check, TaskOrigin.recurrence, soon, moved.due_on
    )
    assert (moved.earliest_on, moved.latest_on) == (window.earliest_on, window.latest_on)
    assert (await get(w, b)).due_on == date(2027, 11, 1)  # 214 days away: not this round
    assert (await get(w, c)).due_on == date(2027, 3, 30)  # already due: left alone
    assert await marker(w, 2027) is not None


async def test_the_first_feed_moves_only_where_the_feeding_months_include_the_month(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    w.clock.set(APRIL_1)
    feeds, no_feed = await w.new_plant(), await w.new_plant()
    key = (await w.inventory.plant(no_feed)).species_key
    assert key is not None
    profile = await w.book.get(key)
    assert profile is not None
    w.book.put(profile.model_copy(update={"feeding_months": (6, 7, 8)}))  # not April
    await w.drain()
    yes = await put(w, feeds, TaskKind.feed, date(2027, 4, 20))
    no = await put(w, no_feed, TaskKind.feed, date(2027, 5, 20))
    await reconcile_occurrences(w.container, date(2027, 4, 1))
    assert (await get(w, yes)).due_on == date(2027, 4, 1)
    assert (await get(w, no)).due_on == date(2027, 5, 20)


async def test_a_held_feed_is_not_woken(engine_world: EngineWorld) -> None:
    w = engine_world
    w.clock.set(APRIL_1)
    pid = await w.new_plant()
    await w.drain()
    feed = await put(w, pid, TaskKind.feed, date(2027, 4, 20))
    await w.health.set_status(
        w.admin, pid, PlantStatus.stressed, reason="test", source=StatusSource.admin
    )
    await reconcile_occurrences(w.container, date(2027, 4, 1))
    held = await get(w, feed)
    assert held.due_on == date(2027, 4, 20)  # never brought forward; the guard supersedes it
    assert held.state is not TaskState.open or held.due_on > date(2027, 4, 1)


async def test_a_second_evaluation_the_same_year_changes_nothing(engine_world: EngineWorld) -> None:
    w = engine_world
    w.clock.set(APRIL_1)
    pid = await w.new_plant()
    await w.drain()
    repot = await put(w, pid, TaskKind.repot_check, date(2027, 8, 1))
    await reconcile_occurrences(w.container, date(2027, 4, 1))
    assert (await get(w, repot)).due_on == date(2027, 4, 1)
    again = await put(w, pid, TaskKind.repot_check, date(2027, 8, 1))
    assert again == repot
    w.clock.set(datetime(2027, 4, 5, 10, 0, tzinfo=UTC))
    await reconcile_occurrences(w.container, date(2027, 4, 5))
    assert (await get(w, repot)).due_on == date(2027, 8, 1)


async def test_downtime_still_runs_the_round_once_through_the_morning_evaluation(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    w.clock.set(APRIL_3)
    pid = await w.new_plant()
    await w.drain()
    repot = await put(w, pid, TaskKind.repot_check, date(2027, 8, 1))
    await w.jobs.run_morning(w.clock.now())  # the first evaluation of the year: April 3
    await w.drain()
    assert (await get(w, repot)).due_on == date(2027, 4, 3)
    assert await marker(w, 2027) is not None


async def test_the_round_runs_up_to_14_days_after_the_growing_start_and_not_later(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    w.clock.set(APRIL_1)
    pid = await w.new_plant()
    await w.drain()
    repot = await put(w, pid, TaskKind.repot_check, date(2027, 8, 1))
    await reconcile_occurrences(w.container, date(2027, 4, 16))  # 15 days after April 1
    assert (await get(w, repot)).due_on == date(2027, 8, 1)
    assert await marker(w, 2027) is None
    await reconcile_occurrences(w.container, date(2027, 4, 15))  # 14 days after: still runs
    assert (await get(w, repot)).due_on == date(2027, 4, 15)
    assert await marker(w, 2027) is not None


async def test_nothing_moves_outside_the_growing_start_or_without_a_dark_month(
    engine_world: EngineWorld,
) -> None:
    w = engine_world  # December: a dark month, no wake-up
    pid = await w.new_plant()
    await w.drain()
    repot = await put(w, pid, TaskKind.repot_check, date(2027, 4, 15))
    await reconcile_occurrences(w.container, w.today)
    assert (await get(w, repot)).due_on == date(2027, 4, 15)
    assert await marker(w, 2026) is None and await marker(w, 2027) is None


async def test_the_round_uses_the_weather_dark_months_when_provided(
    engine_world: EngineWorld,
) -> None:
    """The fallback (October to March) makes March 2 a dark day with no round; the weather's own dark
    months (November to February) make it the growing start's week."""
    w = engine_world
    weather = FakeWeather(w.clock)
    await weather.arrange.set_location(LAT, LON, ELEV, ZONE)
    await weather.arrange.archive_ready()
    weather.set_dark_months((11, 12, 1, 2))
    w.container.provide(Weather, cast(Any, weather))
    march = datetime(2027, 3, 2, 10, 0, tzinfo=UTC)
    w.clock.set(march)
    pid = await w.new_plant()
    await w.drain()
    repot = await put(w, pid, TaskKind.repot_check, date(2027, 8, 1))
    await reconcile_occurrences(w.container, date(2027, 3, 2))
    assert (await get(w, repot)).due_on == date(2027, 3, 2)
    assert await marker(w, 2027) is not None


async def test_a_stopped_chore_is_not_created_by_the_spring_round(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    w.clock.set(APRIL_1)
    pid = await w.new_plant()
    await w.drain()
    await put(w, pid, TaskKind.repot_check, date(2027, 8, 1))
    await w.engine.set_chore_cadence(w.admin, pid, TaskKind.repot_check, ChoreCadence.stopped)
    await w.engine.set_chore_cadence(w.admin, pid, TaskKind.feed, ChoreCadence.stopped)
    assert await occurrences_of(w, pid, TaskKind.repot_check, TaskKind.feed) == []
    await reconcile_occurrences(w.container, date(2027, 4, 1))
    await w.drain()
    assert await occurrences_of(w, pid, TaskKind.repot_check, TaskKind.feed) == []
    assert await marker(w, 2027) is not None

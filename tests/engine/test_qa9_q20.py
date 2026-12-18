"""QA round 9, batch Q20: calibration check back after a restore, a repeated not-ready reading event never
re-sets the floor a newer ready reading cleared, a known no-feeding profile withdraws a feed chore, and an
estimated next watering is never a past day."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    FeedAdvice,
    ReadingMeaning,
    TaskKind,
    TaskOrigin,
    TaskState,
    WateringSensitivity,
)
from plantnurse.domain.ids import PlantId, ReadingId
from plantnurse.domain.services import Occurrence
from plantnurse.engine.care_windows.planner import Planner
from tests.engine.care_windows.conftest import planner_of
from tests.engine.conftest import EngineWorld


async def _calibration_checks(w: EngineWorld, pid: PlantId) -> list[Occurrence]:
    everything = await w.tasks.with_latest_between(
        w.today - timedelta(days=400), w.today + timedelta(days=400)
    )
    return [o for o in everything if o.plant_id == pid and o.origin is TaskOrigin.calibration]


async def test_a_restored_plant_gets_its_calibration_check_back_once(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    entry = await w.watering(pid, happened_at=w.clock.now(), recorded_at=w.clock.now())
    await w.drain()
    (before,) = await _calibration_checks(w, pid)
    assert before.source_ref == f"care:{entry}" and before.state is TaskState.open

    await w.inventory.archive(w.admin, pid)
    await w.drain()
    gone = await w.tasks.get(before.id)
    assert gone.state is TaskState.cancelled and gone.cancel_reason == "archived"

    await w.inventory.restore(w.admin, pid)
    await w.drain()
    for _ in range(2):  # the daily pass, repeated
        await planner_of(w).reconcile_calibration(w.today)
        await w.drain()
    open_now = [o for o in await _calibration_checks(w, pid) if o.state is TaskState.open]
    assert len(open_now) == 1 and open_now[0].source_ref == f"care:{entry}"


async def test_a_done_calibration_check_is_not_asked_again_by_the_pass(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    await w.watering(pid, happened_at=w.clock.now(), recorded_at=w.clock.now())
    await w.drain()
    (check,) = await _calibration_checks(w, pid)
    await w.tasks.cancel(SYSTEM, check.id, reason="done elsewhere")
    await planner_of(w).reconcile_calibration(w.today)
    await w.drain()
    assert [o for o in await _calibration_checks(w, pid) if o.state is TaskState.open] == []


async def test_a_repeated_not_ready_event_does_not_reset_the_floor_a_ready_reading_cleared(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    planner = planner_of(w)
    floor, cleared = planner._floor_key(pid), planner._cleared_key(pid)
    at = w.clock.now()
    await planner._apply_reading(pid, ReadingId(4), ReadingMeaning.not_ready, at)
    assert (await planner._get(floor)) is not None
    await planner._apply_reading(pid, ReadingId(5), ReadingMeaning.ready, at)
    assert await planner._get(floor) is None
    await planner._apply_reading(pid, ReadingId(4), ReadingMeaning.not_ready, at)  # the repeat
    assert await planner._get(floor) is None and await planner._get(cleared) == 5
    # a newer not-ready reading still sets it; the clearing is gone
    await planner._apply_reading(pid, ReadingId(6), ReadingMeaning.not_ready, at)
    stored = await planner._get(floor)
    assert isinstance(stored, dict) and stored["reading_id"] == 6
    assert await planner._get(cleared) is None


def test_a_feed_chore_is_withdrawn_when_a_known_profile_takes_no_feeding() -> None:
    st = SimpleNamespace(
        watering_sensitivity=WateringSensitivity.average,
        feeding_months=(),
        guards=SimpleNamespace(feed=FeedAdvice.full),
    )
    due = date(2026, 4, 10)
    assert Planner._known_not_to_apply(TaskKind.feed, None, st, due) is True  # type: ignore[arg-type]
    unknown = SimpleNamespace(watering_sensitivity=None, feeding_months=(), guards=st.guards)
    assert Planner._known_not_to_apply(TaskKind.feed, None, unknown, due) is False  # type: ignore[arg-type]


async def test_an_estimated_next_watering_is_never_a_past_day(engine_world: EngineWorld) -> None:
    w = engine_world
    pid = await w.new_plant()
    for days_ago in (74, 67, 60):  # three cycles of seven days, the last one two months back
        at = w.clock.now() - timedelta(days=days_ago)
        await w.watering(pid, happened_at=at, recorded_at=at)
    await w.drain()
    for occ in await w.tasks.open_for_plant(pid):
        await w.tasks.cancel(SYSTEM, occ.id, reason="premise")
    assert await w.tasks.open_for_plant(pid) == ()
    ready_on = (await w.engine.estimate(pid)).ready_on
    assert ready_on is not None and ready_on < w.today
    upcoming = await w.engine.upcoming(w.today, 14)
    (mine,) = [p for p in upcoming.plants if p.plant_id == pid]
    assert mine.occurrence_id is None and mine.is_estimate
    assert mine.next_on == w.today

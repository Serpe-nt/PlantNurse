"""QA8 batch 1: the planner and a medium change, an archive and restore, and a repeated reading event."""

from __future__ import annotations

from datetime import timedelta

from plantnurse.domain.enums import (
    CheckKind,
    GrowingMedium,
    ReadingLevel,
    ReadingMeaning,
    TaskKind,
    TaskOrigin,
)
from plantnurse.domain.services import PlantFactsUpdate
from tests.engine.care_windows.conftest import occurrences_of, planner_of
from tests.engine.conftest import EngineWorld
from tests.engine.support import read_ago

CHECKS = (TaskKind.check, TaskKind.reservoir_check)


async def test_switching_to_water_culture_withdraws_the_open_check(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    await w.drain()
    assert await occurrences_of(w, pid, TaskKind.check, origin=TaskOrigin.first_check)
    await w.inventory.update_facts(
        w.admin, pid, PlantFactsUpdate(medium=GrowingMedium.water_culture)
    )
    await w.drain()
    assert await occurrences_of(w, pid, *CHECKS) == []
    await planner_of(w).sync_plant(pid)  # the daily pass finds nothing more to do
    assert await occurrences_of(w, pid, *CHECKS) == []


async def test_a_repeated_old_ready_reading_keeps_the_newer_floor(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    ready = await read_ago(w, pid, CheckKind.finger_depth, ReadingLevel.dry, timedelta(days=3))
    await w.drain()
    not_ready = await read_ago(
        w, pid, CheckKind.finger_depth, ReadingLevel.moist, timedelta(days=1)
    )
    await w.drain()
    planner = planner_of(w)
    key = planner._floor_key(pid)
    before = await planner._get(key)
    assert isinstance(before, dict) and before["reading_id"] == int(not_ready)
    at = w.clock.now() - timedelta(days=3)
    await planner._apply_reading(pid, ready, ReadingMeaning.ready, at)  # the event arrives again
    assert await planner._get(key) == before
    await planner._apply_reading(
        pid, not_ready, ReadingMeaning.ready, at
    )  # a newer ready reading clears it
    assert await planner._get(key) is None


async def test_a_restore_makes_the_first_check_and_chores_again(engine_world: EngineWorld) -> None:
    w = engine_world
    pid = await w.new_plant()
    await w.drain()
    before = {(o.kind, o.origin) for o in await occurrences_of(w, pid)}
    assert (TaskKind.check, TaskOrigin.first_check) in before
    assert any(origin is TaskOrigin.recurrence for _, origin in before)
    await w.inventory.archive(w.admin, pid)
    await w.drain()
    assert await w.tasks.open_for_plant(pid) == ()
    await w.inventory.restore(w.admin, pid)
    await w.drain()
    after = await occurrences_of(w, pid)
    assert {(o.kind, o.origin) for o in after} >= {
        pair for pair in before if pair[1] in (TaskOrigin.first_check, TaskOrigin.recurrence)
    }
    await planner_of(w).plant_pass(pid)  # a repeat creates nothing more
    await w.drain()
    assert sorted(o.id for o in await occurrences_of(w, pid)) == sorted(o.id for o in after)
    await w.inventory.archive(w.admin, pid)  # a second round trip makes them again
    await w.drain()
    await w.inventory.restore(w.admin, pid)
    await w.drain()
    assert {(o.kind, o.origin) for o in await occurrences_of(w, pid)} >= {
        (TaskKind.check, TaskOrigin.first_check)
    }

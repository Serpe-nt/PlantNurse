"""What a snapshot reuses, and that a change between two calls is seen by the second."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import CheckKind, GrowingMedium, ReadingLevel, TaskKind, TaskOrigin
from plantnurse.domain.ids import PlantId
from plantnurse.services import read_scope
from tests.engine.care_windows.conftest import occurrences_of, planner_of
from tests.engine.conftest import EngineWorld
from tests.engine.support import diagnosis, past_calibration, read_ago
from tests.engine.test_evaluation import completed, three_plants

DAY = timedelta(days=1)
MIN = timedelta(minutes=1)
FD = CheckKind.finger_depth


async def test_a_reading_between_two_snapshots_is_seen_by_the_second(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    pid = await past_calibration(w)
    before = await w.engine.input_hash(pid)
    async with read_scope(w.container.db):
        cycle = await w.care.care_cycle(pid)
        await read_ago(
            w, pid, FD, ReadingLevel.dry, MIN
        )  # committed inside the scope, by this task
        after_cycle = await w.care.care_cycle(pid)
        assert len(after_cycle.readings) == len(cycle.readings) + 1
        assert await w.engine.input_hash(pid) != before  # the nested snapshot sees it too


async def test_a_diagnosis_on_a_carried_plant_during_the_run_leaves_the_day_uncompleted(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    plants = await three_plants(w)
    await w.jobs.run_morning(w.clock.now())
    assert len(await completed(w)) == 1
    w.clock.set(w.clock.now() + DAY)  # day two: the three decisions are carried
    fresh = await w.new_plant()  # no decision yet: the run calls the advisor for it
    in_flight = asyncio.Event()

    async def announce(state: Any) -> None:
        in_flight.set()

    w.advisor.during = announce
    w.advisor.gate = asyncio.Event()
    run = asyncio.create_task(w.jobs.run_morning(w.clock.now()))
    await in_flight.wait()  # the advisor call for `fresh` is in flight
    # a diagnosis bumps neither revision of the plant, yet it is part of its input hash
    before = await w.inventory.plant(plants[0])
    await w.health.record_diagnosis(SYSTEM, plants[0], diagnosis(nutrient=True), analysis_id=None)
    after = await w.inventory.plant(plants[0])
    assert (after.revision, after.care_state_revision) == (
        before.revision,
        before.care_state_revision,
    )
    w.advisor.gate.set()
    assert fresh in w.advisor.started
    await run
    assert len(await completed(w)) == 1  # day two is not written
    assert await w.store.uncovered(w.today) == (plants[0],)


async def test_a_plant_without_a_species_builds_no_state_for_its_chores_and_gets_the_medium_ones(
    bare_world: EngineWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = bare_world
    soil = await w.new_plant(sensitivity=None)
    culture = await w.new_plant(medium=GrowingMedium.water_culture, sensitivity=None)
    pebbles = await w.new_plant(medium=GrowingMedium.clay_pebbles_reservoir, sensitivity=None)
    known = await w.new_plant()
    await w.drain()
    for pid in (
        soil,
        culture,
        pebbles,
        known,
    ):  # clear the chores: ensure_chores must make them again
        for occ in await occurrences_of(w, pid, origin=TaskOrigin.recurrence):
            await w.tasks.cancel(SYSTEM, occ.id, reason="cleared")
    asked: list[PlantId] = []
    real = w.engine.evaluation_state

    async def counted(plant_id: PlantId) -> Any:
        asked.append(plant_id)
        return await real(plant_id)

    monkeypatch.setattr(w.engine, "evaluation_state", counted)
    planner = planner_of(w)
    for pid in (soil, culture, pebbles, known):
        await planner.ensure_chores(await w.inventory.plant(pid), w.today)
    assert asked == [known]  # only a plant with a species has a class to look at
    chores = {
        pid: {o.kind for o in await occurrences_of(w, pid, origin=TaskOrigin.recurrence)}
        for pid in (soil, culture, pebbles, known)
    }
    assert chores[soil] == set()
    assert chores[culture] == {TaskKind.water_change}
    assert chores[pebbles] == {TaskKind.flush}
    assert TaskKind.rotate in chores[known]

"""P4: chores that no longer apply are withdrawn, and a purge takes the cadence answers with it."""

from __future__ import annotations

from typing import Any

import pytest

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import ChoreCadence, HumidityNeed, TaskKind, TaskState
from plantnurse.domain.ids import PlantId
from plantnurse.engine.care_windows import constants as k
from plantnurse.engine.care_windows import reconcile_occurrences
from plantnurse.engine.care_windows.part import CareWindowsImpl
from plantnurse.engine.care_windows.planner import Planner
from tests.contracts.light_weather import measured_hours
from tests.engine.care_windows import test_p1 as p1
from tests.engine.care_windows.test_chores import chores, run_job, set_profile
from tests.engine.conftest import EngineWorld


async def test_humidity_care_is_withdrawn_when_the_heating_season_ends(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    weather = await p1._cold_spell(w)
    pid = await w.new_plant()
    await set_profile(w, pid, humidity_need=HumidityNeed.high)
    await run_job(w)
    humidity = (await chores(w, pid))[TaskKind.humidity_care]
    await reconcile_occurrences(w.container, w.today)
    assert (await w.tasks.get(humidity.id)).state is TaskState.open  # the heating season goes on
    weather.store(measured_hours(w.clock.now(), 120, temperature_c=20.0))  # it has ended
    assert (await w.engine.evaluation_state(pid)).heating_season is False
    await reconcile_occurrences(w.container, w.today)
    gone = await w.tasks.get(humidity.id)
    assert gone.state is TaskState.superseded and gone.resolved_by is None  # by the system
    assert TaskKind.humidity_care not in await chores(w, pid)


async def test_an_unknown_class_withdraws_nothing(engine_world: EngineWorld) -> None:
    w = engine_world
    pid = await w.new_plant()
    await run_job(w)
    before = {kind: o.id for kind, o in (await chores(w, pid)).items()}
    assert TaskKind.rotate in before
    await w.inventory.set_species(
        w.admin, pid, None, None, None
    )  # chores are created only for a known class
    await w.drain()
    await reconcile_occurrences(w.container, w.today)
    assert {
        kind: o.id for kind, o in (await chores(w, pid)).items()
    } == before  # the open ones stay


async def test_humidity_care_stays_when_the_heating_season_is_not_known(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    weather = await p1._cold_spell(w)
    pid = await w.new_plant()
    await set_profile(w, pid, humidity_need=HumidityNeed.high)
    await run_job(w)
    humidity = (await chores(w, pid))[TaskKind.humidity_care]
    weather._hours.clear()  # no measured hours now: heating_season raises NotAvailable
    assert (await w.engine.evaluation_state(pid)).heating_season is None
    await reconcile_occurrences(w.container, w.today)
    assert (await w.tasks.get(humidity.id)).state is TaskState.open


async def test_only_the_chores_that_depend_on_the_state_read_it(
    engine_world: EngineWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = engine_world
    pid = await w.new_plant()
    await run_job(w)
    kept = {TaskKind.rotate, TaskKind.clean_leaves}
    for kind, occ in (await chores(w, pid)).items():
        if kind not in kept:
            await w.tasks.cancel(SYSTEM, occ.id, reason="test")
    reads: list[PlantId] = []
    real = type(w.engine).evaluation_state

    async def counting(self: Any, plant_id: PlantId) -> Any:
        reads.append(plant_id)
        return await real(self, plant_id)

    monkeypatch.setattr(type(w.engine), "evaluation_state", counting)
    await Planner(w.container, CareWindowsImpl(w.container)).withdraw_inapplicable()
    assert reads == []  # rotate and cleaning always apply once the class is known


async def test_purging_a_plant_removes_its_cadence_answers(engine_world: EngineWorld) -> None:
    w = engine_world
    pid = await w.new_plant()
    other = await w.new_plant()
    await w.drain()
    for plant in (pid, other):
        await w.engine.set_chore_cadence(
            w.admin, plant, TaskKind.rotate, ChoreCadence.normal
        )  # Keep
    state = w.container.state_for(k.PACKAGE)
    assert set(await state.list(k.CADENCE_CHOSEN_PREFIX)) == {
        f"{k.CADENCE_CHOSEN_PREFIX}{pid}:rotate",
        f"{k.CADENCE_CHOSEN_PREFIX}{other}:rotate",
    }
    await w.inventory.purge(w.admin, pid)
    await w.drain()
    assert set(await state.list(k.CADENCE_CHOSEN_PREFIX)) == {
        f"{k.CADENCE_CHOSEN_PREFIX}{other}:rotate"
    }

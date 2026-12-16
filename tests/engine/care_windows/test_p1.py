"""P1: humidity care only for plants whose humidity need is medium or high (care-rules.md 10, 11 rule 7)."""

from __future__ import annotations

from typing import Any, cast

import pytest

from plantnurse.container import JobRunner
from plantnurse.domain.engine import ExtraTask
from plantnurse.domain.enums import HumidityNeed, TaskKind, TaskOrigin
from plantnurse.domain.light_weather import Weather
from tests.contracts.light_weather import ELEV, LAT, LON, ZONE, measured_hours
from tests.engine.care_windows.conftest import occurrences_of
from tests.engine.care_windows.test_chores import chores, run_job, set_profile
from tests.engine.conftest import EngineWorld, proposal
from tests.fakes.light_weather import FakeWeather


async def _cold_spell(w: EngineWorld) -> FakeWeather:
    """A measured cold spell: the heating season for indoor plants."""
    weather = FakeWeather(w.clock)
    await weather.arrange.set_location(LAT, LON, ELEV, ZONE)
    await weather.arrange.archive_ready()
    w.container.provide(Weather, cast(Any, weather))
    weather.store(measured_hours(w.clock.now(), 120, temperature_c=5.0))
    return weather


@pytest.mark.parametrize(
    ("need", "gets_it"),
    [(HumidityNeed.low, False), (HumidityNeed.medium, True), (HumidityNeed.high, True)],
)
async def test_humidity_care_in_the_heating_season_only_for_medium_and_high_need(
    engine_world: EngineWorld, need: HumidityNeed, gets_it: bool
) -> None:
    w = engine_world
    await _cold_spell(w)
    pid = await w.new_plant()
    await set_profile(w, pid, humidity_need=need)
    await run_job(w)
    assert (await w.engine.evaluation_state(pid)).heating_season is True
    assert (TaskKind.humidity_care in await chores(w, pid)) is gets_it


async def test_the_humidity_need_is_in_the_state_and_never_in_the_input_hash(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    unknown = await w.new_plant(sensitivity=None)
    await set_profile(w, pid, humidity_need=HumidityNeed.high)
    assert (await w.engine.evaluation_state(pid)).humidity_need is HumidityNeed.high
    assert (await w.engine.evaluation_state(unknown)).humidity_need is None  # no class: unknown
    before = await w.engine.input_hash(pid)
    await set_profile(w, pid, humidity_need=HumidityNeed.low)
    assert (await w.engine.evaluation_state(pid)).humidity_need is HumidityNeed.low
    assert await w.engine.input_hash(pid) == before  # the update re-runs no decision


async def test_a_decisions_humidity_extra_task_for_a_low_need_plant_creates_nothing(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    await _cold_spell(w)
    pid = await w.new_plant()
    await set_profile(w, pid, humidity_need=HumidityNeed.low)
    w.advisor.reply = lambda s: proposal(
        s,
        extra_tasks=(ExtraTask(kind=TaskKind.humidity_care, due_in_days=1, note="Mist the air."),),
    )
    await w.container.get(JobRunner).run_now("engine.evaluate", w.clock.now())
    await w.drain()
    stored = (await w.store.for_date(w.today))[0]
    assert [t.kind for t in stored.extra_tasks] == [TaskKind.humidity_care]  # advice is kept
    assert not [o for o in await occurrences_of(w, pid) if o.kind is TaskKind.humidity_care]
    assert not [
        o
        for o in await occurrences_of(w, pid, origin=TaskOrigin.decision)
        if o.kind is TaskKind.humidity_care
    ]

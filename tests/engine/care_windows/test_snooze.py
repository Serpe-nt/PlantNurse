"""Snooze limits (care-rules.md 9.4), through the real Tasks service."""

from __future__ import annotations

from datetime import timedelta

import pytest

from plantnurse.domain.enums import (
    GrowingMedium,
    PlantStatus,
    TaskKind,
    TaskOrigin,
    TaskState,
    WateringSensitivity,
)
from plantnurse.domain.errors import Refused
from tests.engine.care_windows.conftest import WindowsArrange
from tests.engine.conftest import EngineWorld

DAY = timedelta(days=1)
DRY, AVG, WET = (
    WateringSensitivity.drought_tolerant,
    WateringSensitivity.average,
    WateringSensitivity.moisture_loving,
)


async def test_a_cactus_watering_snoozes_up_to_three_days_past_its_latest_day(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    cactus = await w.new_plant(sensitivity=DRY)
    late = (
        await w.engine.window_for(TaskKind.water, TaskOrigin.decision, cactus, w.today)
    ).latest_on
    due = w.today - (late - w.today)  # a window whose latest day is today
    occ = await WindowsArrange(w).occurrence(cactus, TaskKind.water, due)
    assert (await w.tasks.get(occ)).latest_on == w.today
    limit = await w.engine.snooze_limit(occ)
    assert limit == w.today + 3 * DAY  # "Monday's" cactus may wait until Thursday
    with pytest.raises(Refused) as past:
        await w.tasks.snooze(w.admin, occ, limit + DAY)
    assert past.value.code == "past_limit"
    snoozed = await w.tasks.snooze(w.admin, occ, limit)  # the real Tasks service, end to end
    assert snoozed.state is TaskState.snoozed and snoozed.snoozed_until == limit
    assert snoozed.original_latest_on == w.today  # escalation still counts from the original day


async def test_a_second_snooze_cannot_pass_the_first_limit(engine_world: EngineWorld) -> None:
    w = engine_world
    cactus = await w.new_plant(sensitivity=DRY)
    arrange = WindowsArrange(w)
    window = await w.engine.window_for(TaskKind.water, TaskOrigin.decision, cactus, w.today)
    occ = await arrange.occurrence(cactus, TaskKind.water, w.today - (window.latest_on - w.today))
    first_limit = await w.engine.snooze_limit(occ)
    assert first_limit is not None
    await w.tasks.snooze(w.admin, occ, w.today + DAY)  # a short snooze first
    again = await w.engine.snooze_limit(occ)
    assert (
        again == first_limit
    )  # the allowance counts from the original latest day, not the new one
    w.clock.set(w.clock.now() + DAY)
    await w.tasks.snooze(w.admin, occ, first_limit)
    assert (
        await w.tasks.get(occ)
    ).latest_on == first_limit  # the snooze moved the effective window
    w.clock.set(w.clock.now() + DAY)  # the day before the limit
    assert await w.engine.snooze_limit(occ) == first_limit
    w.clock.set(w.clock.now() + DAY)  # on the limit: tomorrow is past it
    assert await w.engine.snooze_limit(occ) is None
    with pytest.raises(Refused) as refused:
        await w.tasks.snooze(w.admin, occ, first_limit + DAY)
    assert refused.value.code == "not_allowed"


async def test_a_fern_watering_never_snoozes_past_its_latest_day(engine_world: EngineWorld) -> None:
    w = engine_world
    fern = await w.new_plant(sensitivity=WET)
    occ = await WindowsArrange(w).occurrence(fern, TaskKind.water, w.today + 3 * DAY)
    latest = (await w.tasks.get(occ)).latest_on
    assert await w.engine.snooze_limit(occ) == latest  # no allowance: up to the latest day itself
    with pytest.raises(Refused):
        await w.tasks.snooze(w.admin, occ, latest + DAY)
    w.clock.set(w.clock.now() + 3 * DAY)  # on its latest day snooze is not offered
    assert await w.engine.snooze_limit(occ) is None
    with pytest.raises(Refused) as refused:
        await w.tasks.snooze(w.admin, occ, w.today + DAY)
    assert refused.value.code == "not_allowed"


async def test_an_unknown_class_gets_the_average_allowance(engine_world: EngineWorld) -> None:
    w = engine_world
    plant = await w.new_plant(sensitivity=None)
    occ = await WindowsArrange(w).occurrence(plant, TaskKind.water, w.today)
    latest = (await w.tasks.get(occ)).latest_on
    assert await w.engine.snooze_limit(occ) == latest + DAY


async def test_snooze_is_refused_for_plants_in_trouble_follow_ups_and_treatment_rounds(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    arrange = WindowsArrange(w)
    stressed = await w.new_plant(sensitivity=DRY, status=PlantStatus.stressed)
    healthy = await w.new_plant(sensitivity=DRY)
    reservoir = await w.new_plant(medium=GrowingMedium.clay_pebbles_reservoir, sensitivity=DRY)
    items = [
        await arrange.occurrence(stressed, TaskKind.water, w.today),
        await arrange.occurrence(
            healthy, TaskKind.follow_up, w.today, origin=TaskOrigin.diagnosis_follow_up
        ),
        await arrange.occurrence(
            healthy, TaskKind.pest_treatment, w.today, origin=TaskOrigin.pest_protocol
        ),
        await arrange.occurrence(healthy, TaskKind.check, w.today),
        await arrange.occurrence(
            reservoir, TaskKind.reservoir_check, w.today, origin=TaskOrigin.decision
        ),
        await arrange.occurrence(
            healthy, TaskKind.photo_request, w.today, origin=TaskOrigin.photo_request
        ),
        await arrange.occurrence(
            healthy, TaskKind.intake_question, w.today, origin=TaskOrigin.intake_question
        ),
    ]
    for occ in items:
        assert await w.engine.snooze_limit(occ) is None
        with pytest.raises(Refused) as refused:
            await w.tasks.snooze(w.admin, occ, w.today + DAY)
        assert refused.value.code == "not_allowed"

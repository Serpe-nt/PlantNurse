"""Snooze limits (care-rules.md 9.4), through the real Tasks service."""

from __future__ import annotations

from datetime import timedelta

import pytest

from plantnurse.domain.enums import (
    DecisionAction,
    GrowingMedium,
    PlantStatus,
    TaskKind,
    TaskOrigin,
    TaskState,
    WateringSensitivity,
)
from plantnurse.domain.errors import Refused
from tests.engine.care_windows.conftest import WindowsArrange, occurrences_of
from tests.engine.conftest import EngineWorld, proposal
from tests.engine.support import past_calibration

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


async def test_a_snoozed_item_is_not_offered_a_snooze_before_its_day(
    engine_world: EngineWorld,
) -> None:
    """Final QA round E5: nothing to put off again until the snoozed day arrives."""
    w = engine_world
    cactus = await w.new_plant(sensitivity=DRY)
    occ = await WindowsArrange(w).occurrence(cactus, TaskKind.water, w.today)
    assert await w.engine.snooze_limit(occ) is not None
    snoozed = await w.tasks.snooze(w.admin, occ, w.today + 2 * DAY)
    assert snoozed.earliest_on == w.today + 2 * DAY
    assert await w.engine.snooze_limit(occ) is None
    w.clock.advance(2 * DAY)
    assert await w.engine.snooze_limit(occ) is not None


async def test_a_reevaluation_after_a_snooze_keeps_the_snooze_and_its_limit(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    cactus = await past_calibration(w, sensitivity=DRY)

    async def evaluate() -> None:
        w.advisor.reply = lambda s: proposal(s, action=DecisionAction.water, due_in_days=0)
        await w.engine.evaluate_now(cactus)
        await w.drain()

    await evaluate()
    (occ,) = await occurrences_of(w, cactus, TaskKind.water)
    snoozed = await w.tasks.snooze(w.admin, occ.id, w.today + DAY)
    assert await w.engine.snooze_limit(occ.id) is None  # before its day nothing to put off again
    w.clock.advance(DAY)  # the snoozed day: a new evaluation still says "water now"
    limit = await w.engine.snooze_limit(occ.id)
    assert limit is not None
    await evaluate()
    after = await w.tasks.get(occ.id)
    assert after.state is TaskState.snoozed and after.snoozed_until == snoozed.snoozed_until
    assert after.original_latest_on == snoozed.original_latest_on
    assert await w.engine.snooze_limit(occ.id) == limit
    assert after.latest_on == snoozed.latest_on


async def test_a_second_snooze_cannot_pass_the_first_limit(engine_world: EngineWorld) -> None:
    w = engine_world
    cactus = await w.new_plant(sensitivity=DRY)
    arrange = WindowsArrange(w)
    window = await w.engine.window_for(TaskKind.water, TaskOrigin.decision, cactus, w.today)
    occ = await arrange.occurrence(cactus, TaskKind.water, w.today - (window.latest_on - w.today))
    first_limit = await w.engine.snooze_limit(occ)
    assert first_limit is not None
    await w.tasks.snooze(w.admin, occ, w.today + DAY)  # a short snooze first
    w.clock.set(w.clock.now() + DAY)  # the snoozed day arrives: only now is a snooze offered again
    again = await w.engine.snooze_limit(occ)
    assert (
        again == first_limit
    )  # the allowance counts from the original latest day, not the new one
    await w.tasks.snooze(w.admin, occ, first_limit)
    assert (
        await w.tasks.get(occ)
    ).latest_on == first_limit  # the snooze moved the effective window
    w.clock.set(w.clock.now() + DAY)  # the day before the limit: snoozed until the limit day
    assert await w.engine.snooze_limit(occ) is None
    w.clock.set(w.clock.now() + DAY)  # on the limit: tomorrow is past it
    assert await w.engine.snooze_limit(occ) is None
    with pytest.raises(Refused) as refused:
        await w.tasks.snooze(w.admin, occ, first_limit + DAY)
    assert refused.value.code == "not_allowed"


async def test_a_fern_watering_never_snoozes_past_its_latest_day(engine_world: EngineWorld) -> None:
    w = engine_world
    fern = await w.new_plant(sensitivity=WET)
    occ = await WindowsArrange(w).occurrence(
        fern, TaskKind.water, w.today + DAY
    )  # window opens today
    latest = (await w.tasks.get(occ)).latest_on
    assert await w.engine.snooze_limit(occ) == latest  # no allowance: up to the latest day itself
    with pytest.raises(Refused):
        await w.tasks.snooze(w.admin, occ, latest + DAY)
    w.clock.set(w.clock.now() + DAY)  # on its latest day snooze is not offered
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

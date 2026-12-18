"""The guard table, readings by class and medium, feeding, overrides and can_complete."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    CheckKind,
    DecisionAction,
    DecisionSource,
    EnvironmentKind,
    FeedAdvice,
    GrowingMedium,
    PlantStatus,
    ReadingLevel,
    StatusSource,
    TaskKind,
    TaskResponse,
    WateringSensitivity,
)
from plantnurse.domain.services import (
    AdviceChanged,
    AlreadyResolved,
    Completed,
    CompletionInput,
    Fine,
)
from plantnurse.engine.guards import rules
from tests.engine.conftest import EngineWorld, proposal
from tests.engine.support import (
    AVG,
    DAY,
    HOUR,
    MIN,
    allowed,
    diagnosis,
    past_calibration,
    read_ago,
)

DRY = WateringSensitivity.drought_tolerant
WET = WateringSensitivity.moisture_loving
FD = CheckKind.finger_depth


async def critical(w: EngineWorld) -> object:
    return await w.new_plant(sensitivity=AVG, status=PlantStatus.critical)


# -- the seven cases of care-rules.md section 4, as one table ----------------------------------

# (reading level, minutes ago) in order; a "water" entry is a watering at that age
SEVEN_CASES = {
    1: ((FD, ReadingLevel.dry, 30),),
    2: ((FD, ReadingLevel.dry, 40), "water@20"),
    3: ((FD, ReadingLevel.dry, 40), (FD, ReadingLevel.moist, 20)),
    4: ((FD, ReadingLevel.dry, 40), (FD, ReadingLevel.wet, 20)),
    5: ((FD, ReadingLevel.wet, 40), (FD, ReadingLevel.dry, 20)),
    6: (),
    7: ("late",),
}


@pytest.mark.parametrize(("case", "expected"), [(1, True)] + [(n, False) for n in range(2, 8)])
async def test_the_seven_cases_for_a_critical_soil_plant(
    bare_world: EngineWorld, case: int, expected: bool
) -> None:
    w = bare_world
    pid = await w.new_plant(sensitivity=AVG, status=PlantStatus.critical)
    base = w.clock.now()
    for step in SEVEN_CASES[case]:
        if step == "late":
            # entered at 21:00 dated 08:00; the 12:30 reading was recorded before it
            w.clock.set(base + 15 * HOUR + MIN)
            await w.reading(
                pid,
                FD,
                ReadingLevel.dry,
                happened_at=base + 6.5 * HOUR,
                recorded_at=base + 6.5 * HOUR,
            )
            await w.watering(pid, happened_at=base + 2 * HOUR, recorded_at=base + 15 * HOUR)
        elif isinstance(step, str):
            at = base - timedelta(minutes=int(step.split("@")[1]))
            await w.watering(pid, happened_at=at, recorded_at=at)
        else:
            kind, level, ago = step
            await read_ago(w, pid, kind, level, timedelta(minutes=ago))
    assert await allowed(w, pid) is expected


# -- readings by class and medium --------------------------------------------------------------


@pytest.mark.parametrize(
    ("medium", "sensitivity", "kind", "level", "expected"),
    [
        (GrowingMedium.soil, WET, CheckKind.top_2cm, ReadingLevel.dry, True),
        (GrowingMedium.soil, WET, CheckKind.top_2cm, ReadingLevel.still_moist, False),
        (GrowingMedium.soil, DRY, CheckKind.whole_pot, ReadingLevel.moist_below, False),
        (GrowingMedium.soil, DRY, CheckKind.whole_pot, ReadingLevel.dry_through, True),
        (GrowingMedium.bark, AVG, CheckKind.bark_weight, ReadingLevel.light_silvery, True),
        (GrowingMedium.bark, AVG, CheckKind.bark_weight, ReadingLevel.heavy_or_green, False),
        (GrowingMedium.clay_pebbles_reservoir, AVG, CheckKind.reservoir, ReadingLevel.low, True),
        (GrowingMedium.clay_pebbles_reservoir, AVG, CheckKind.reservoir, ReadingLevel.fine, False),
    ],
)
async def test_a_two_hour_old_reading_by_class_and_medium(
    bare_world: EngineWorld,
    medium: GrowingMedium,
    sensitivity: WateringSensitivity,
    kind: CheckKind,
    level: ReadingLevel,
    expected: bool,
) -> None:
    w = bare_world
    pid = await w.new_plant(medium=medium, sensitivity=sensitivity, status=PlantStatus.stressed)
    assert (await w.engine.guarded_advice(pid)).check_kind is kind
    await read_ago(w, pid, kind, level, 2 * HOUR)
    assert await allowed(w, pid) is expected


async def test_a_fine_reservoir_blocks_for_24_hours_only(bare_world: EngineWorld) -> None:
    w = bare_world
    pid = await past_calibration(w, medium=GrowingMedium.clay_pebbles_reservoir)
    await read_ago(w, pid, CheckKind.reservoir, ReadingLevel.fine, 2 * HOUR)
    assert not await allowed(w, pid)
    w.clock.set(w.clock.now() + 23 * HOUR)  # the reading is 25 hours old
    assert await allowed(w, pid)


async def test_water_culture_gets_a_change_every_seven_days_and_no_check(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    now = w.clock.now()
    due = await w.new_plant(medium=GrowingMedium.water_culture, sensitivity=AVG)
    await w.watering(due, happened_at=now - 8 * DAY, recorded_at=now - 8 * DAY)
    fresh = await w.new_plant(medium=GrowingMedium.water_culture, sensitivity=AVG)
    await w.watering(fresh, happened_at=now - 3 * DAY, recorded_at=now - 3 * DAY)
    assert (await w.engine.estimate(due)).interval_days == 7
    w.advisor.unavailable = True
    for pid, expected in ((due, DecisionAction.water), (fresh, DecisionAction.skip)):
        advice = await w.engine.guarded_advice(pid)
        assert advice.check_kind is None
        decision = await w.engine.evaluate_now(pid)
        assert decision.source is DecisionSource.fallback
        assert decision.action is expected
        assert decision.action is not DecisionAction.check_first


# -- ages --------------------------------------------------------------------------------------


async def test_a_ready_reading_25_hours_old_is_not_enough_for_a_critical_plant(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    pid = await w.new_plant(sensitivity=AVG, status=PlantStatus.critical)
    await read_ago(w, pid, FD, ReadingLevel.dry, 25 * HOUR)
    assert (await w.engine.guarded_advice(pid)).action is DecisionAction.check_first
    fresh = await w.new_plant(sensitivity=AVG, status=PlantStatus.critical)
    await read_ago(w, fresh, FD, ReadingLevel.dry, 23 * HOUR)
    assert await allowed(w, fresh)


async def test_a_wet_reading_23_hours_old_blocks_a_healthy_plant(bare_world: EngineWorld) -> None:
    w = bare_world
    pid = await past_calibration(w)
    await read_ago(w, pid, FD, ReadingLevel.wet, 23 * HOUR)
    assert not await allowed(w, pid)
    old = await past_calibration(w)
    await read_ago(w, old, FD, ReadingLevel.wet, 25 * HOUR)
    assert await allowed(w, old)


async def test_a_not_ready_reading_2_hours_old_blocks_a_healthy_plant_past_calibration(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    pid = await past_calibration(w)
    assert await allowed(w, pid)  # no reading at all
    await read_ago(w, pid, FD, ReadingLevel.moist, 2 * HOUR)
    advice = await w.engine.guarded_advice(pid)
    assert advice.action is DecisionAction.skip
    assert any(h.kind == "water" for h in advice.holds)


@pytest.mark.parametrize(("hours", "expected"), [(11, False), (13, True)])
async def test_twelve_hours_after_a_watering(
    bare_world: EngineWorld, hours: int, expected: bool
) -> None:
    w = bare_world
    pid = await past_calibration(w, last_hours_ago=hours)
    assert await allowed(w, pid) is expected


# -- new and upgraded plants -------------------------------------------------------------------


async def test_a_new_plant_with_no_advisor_and_no_location_is_check_first(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    w.advisor.unavailable = True
    pid = await w.new_plant(sensitivity=None)
    decision = await w.engine.evaluate_now(pid)
    assert decision.source is DecisionSource.fallback
    assert decision.action is DecisionAction.check_first
    assert (await w.engine.guarded_advice(pid)).action is DecisionAction.check_first


async def test_an_upgraded_plant_stays_check_first_until_its_second_watering(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    pid = await past_calibration(w, last_hours_ago=6 * 24)
    await w.health.set_status(
        w.admin, pid, PlantStatus.stressed, reason="arranged", source=StatusSource.admin
    )
    w.clock.set(w.clock.now() + HOUR)
    await w.health.set_status(
        w.admin, pid, PlantStatus.healthy, reason="better", source=StatusSource.admin
    )
    assert (await w.engine.guarded_advice(pid)).action is DecisionAction.check_first
    for expected in (DecisionAction.check_first, DecisionAction.water):
        w.clock.set(w.clock.now() + 2 * DAY)
        at = w.clock.now()
        await w.watering(pid, happened_at=at, recorded_at=at)
        w.clock.set(at + 3 * DAY)
        assert (await w.engine.guarded_advice(pid)).action is expected


# -- feeding -----------------------------------------------------------------------------------


async def test_feeding_rules(bare_world: EngineWorld) -> None:
    w = bare_world
    # a growing month: the dark months hold all feeding (care-rules.md section 7 rule 7)
    w.clock.set(datetime(2027, 6, 10, 5, 0, tzinfo=UTC))
    healthy = await w.new_plant()
    assert (await w.engine.guarded_advice(healthy)).feed is FeedAdvice.full
    crit = await w.new_plant(status=PlantStatus.critical)
    await w.health.record_diagnosis(SYSTEM, crit, diagnosis(nutrient=True), analysis_id=None)
    assert (await w.engine.guarded_advice(crit)).feed is FeedAdvice.half  # deficiency wins
    plain = await w.new_plant(status=PlantStatus.critical)
    advice = await w.engine.guarded_advice(plain)
    assert advice.feed is FeedAdvice.held
    assert any(h.kind == "feed" for h in advice.holds)
    stressed = await w.new_plant(status=PlantStatus.stressed)
    await w.health.record_diagnosis(SYSTEM, stressed, diagnosis(nutrient=True), analysis_id=None)
    assert (await w.engine.guarded_advice(stressed)).feed is FeedAdvice.half
    rotten = await w.new_plant(status=PlantStatus.stressed)
    await w.health.record_diagnosis(
        SYSTEM, rotten, diagnosis(nutrient=True, rot=True, roots_sound=False), analysis_id=None
    )
    assert (await w.engine.guarded_advice(rotten)).feed is FeedAdvice.held
    unsure = await w.new_plant(status=PlantStatus.stressed)  # rot named, roots not examined
    await w.health.record_diagnosis(
        SYSTEM, unsure, diagnosis(nutrient=True, rot=True, roots_sound=None), analysis_id=None
    )
    assert (await w.engine.guarded_advice(unsure)).feed is FeedAdvice.held
    reservoir = await w.new_plant(
        medium=GrowingMedium.clay_pebbles_reservoir, status=PlantStatus.stressed
    )
    # rule 8 (b): nutrients only with a refill, so no standalone feeding for a restricted reservoir plant
    assert (await w.engine.guarded_advice(reservoir)).feed is FeedAdvice.held


# -- every guard against an advisor that says the opposite -------------------------------------


async def _twelve(w: EngineWorld) -> object:
    return await past_calibration(w, last_hours_ago=5)


async def _veto(w: EngineWorld) -> object:
    pid = await past_calibration(w)
    await read_ago(w, pid, FD, ReadingLevel.wet, 2 * HOUR)
    return pid


async def _no_reading(w: EngineWorld) -> object:
    return await w.new_plant(status=PlantStatus.critical)


async def _latest_not_ready(w: EngineWorld) -> object:
    pid = await w.new_plant(status=PlantStatus.critical)
    await read_ago(w, pid, FD, ReadingLevel.moist, 2 * HOUR)
    return pid


async def _not_ready_recent(w: EngineWorld) -> object:
    pid = await past_calibration(w)
    await read_ago(w, pid, FD, ReadingLevel.moist, 2 * HOUR)
    return pid


async def _rain(w: EngineWorld) -> object:
    pid = await past_calibration(w, outdoor=True, rain_exposed=True)
    now = w.clock.now()
    await w.care.record_environment_event(
        SYSTEM,
        pid,
        EnvironmentKind.rain,
        amount_mm=4.0,
        period_start=now - 3 * HOUR,
        period_end=now - 2 * HOUR,
        dedupe_key="rain-1",
    )
    return pid


GUARD_CASES = [
    (_twelve, rules.G_TWELVE_HOURS, DecisionAction.skip),
    (_veto, rules.G_WET_VETO, DecisionAction.skip),
    (_no_reading, rules.G_CHECK_FIRST, DecisionAction.check_first),
    (_latest_not_ready, rules.G_LATEST_NOT_READY, DecisionAction.skip),
    (_not_ready_recent, rules.G_NOT_READY_RECENT, DecisionAction.skip),
    (_rain, rules.G_RAIN, DecisionAction.check_first),
]


@pytest.mark.parametrize(
    ("arrange", "guard", "action"), GUARD_CASES, ids=[g for _, g, _ in GUARD_CASES]
)
async def test_each_guard_overrides_an_advisor_that_says_water(
    bare_world: EngineWorld, arrange: object, guard: str, action: DecisionAction
) -> None:
    w = bare_world
    pid = await arrange(w)  # type: ignore[operator]
    w.advisor.reply = lambda s: proposal(s, action=DecisionAction.water)
    decision = await w.engine.evaluate_now(pid)
    assert decision.source is DecisionSource.ai
    assert decision.proposed_action is DecisionAction.water
    assert decision.action is action
    override = decision.guard_overrides[0]
    assert (override.guard, override.from_action, override.to_action) == (
        guard,
        DecisionAction.water,
        action,
    )
    assert decision.reason == override.reason  # the displayed reason is the guarded outcome
    assert decision.reason != "Looks dry."
    assert (await w.engine.guarded_advice(pid)).action is action


# -- a wet reading while the advisor is thinking -----------------------------------------------


@pytest.mark.parametrize("fallback", [False, True])
async def test_a_wet_reading_in_flight_never_ends_in_water(
    bare_world: EngineWorld, fallback: bool
) -> None:
    w = bare_world
    pid = await past_calibration(w)

    async def during(_: object) -> None:
        await read_ago(w, pid, FD, ReadingLevel.wet, MIN)

    w.advisor.during = during
    w.advisor.unavailable = fallback
    decision = await w.engine.evaluate_now(pid)
    assert decision.action in (DecisionAction.check_first, DecisionAction.skip)


# -- can_complete through the real services ----------------------------------------------------


async def test_can_complete_after_a_not_ready_reading(bare_world: EngineWorld) -> None:
    w = bare_world
    pid = await past_calibration(w)
    water = await w.occurrence(pid, TaskKind.water, w.today)
    rotate = await w.occurrence(pid, TaskKind.rotate, w.today)
    seen = (await w.engine.guarded_advice(pid)).care_state_revision
    reading = await read_ago(w, pid, FD, ReadingLevel.moist, MIN)
    result = await w.engine.can_complete(water, seen)
    assert isinstance(result, AdviceChanged)
    assert result.current_action is DecisionAction.skip
    assert any(e.record_ref == f"reading:{reading}" for e in result.evidence)
    assert isinstance(await w.engine.can_complete(rotate, seen), Fine)
    who = await w.resolve(rotate)
    done = await w.engine.can_complete(rotate, seen)
    assert isinstance(done, AlreadyResolved)
    assert done.by == who


async def test_real_tasks_complete_through_the_real_guard(bare_world: EngineWorld) -> None:
    w = bare_world
    pid = await w.new_plant(sensitivity=AVG, status=PlantStatus.critical)
    at = w.clock.now() - 30 * MIN
    await w.reading(pid, FD, ReadingLevel.dry, happened_at=at, recorded_at=at)
    water = next(o for o in await w.tasks.open_for_plant(pid) if o.kind is TaskKind.water)
    seen = (await w.engine.guarded_advice(pid)).care_state_revision
    assert isinstance(await w.engine.can_complete(water.id, seen), Fine)
    watered = CompletionInput(response=TaskResponse.watered)
    done = await w.tasks.complete(w.helper, water.id, seen, watered, operation_id="op-1")
    assert isinstance(done, Completed)
    assert len(await w.care.entries(pid)) == 1

    # a wet reading moves the advice: the next watering task is refused with the reading as evidence
    other = await w.new_plant(sensitivity=AVG, status=PlantStatus.critical)
    await w.reading(other, FD, ReadingLevel.dry, happened_at=at, recorded_at=at)
    task = next(o for o in await w.tasks.open_for_plant(other) if o.kind is TaskKind.water)
    seen = (await w.engine.guarded_advice(other)).care_state_revision
    wet = await read_ago(w, other, FD, ReadingLevel.wet, MIN)
    refused = await w.tasks.complete(w.helper, task.id, seen, watered, operation_id="op-2")
    assert isinstance(refused, AdviceChanged)
    assert any(e.record_ref == f"reading:{wet}" for e in refused.evidence)
    assert len(await w.care.entries(other)) == 0

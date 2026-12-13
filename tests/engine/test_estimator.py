"""The estimator: factors, the learned factor derived from history, bounds, rain."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    CheckKind,
    DecisionAction,
    EnvironmentKind,
    GrowingMedium,
    GrowthSeason,
    LightBand,
    PlantStatus,
    ReadingLevel,
    ReadingMeaning,
    WateringSensitivity,
)
from plantnurse.domain.services import UndoTarget
from plantnurse.engine import constants as k
from plantnurse.engine.estimator.model import (
    UnlearnedInputs,
    next_check_days,
    round_half_up,
    unlearned_interval,
)
from tests.engine.conftest import EngineWorld
from tests.engine.support import AVG, DAY, HOUR, past_calibration, read_ago

FD = CheckKind.finger_depth


def inputs(**changes: object) -> UnlearnedInputs:
    base = UnlearnedInputs(
        sensitivity=AVG,
        medium=GrowingMedium.soil,
        season=GrowthSeason.growing,
        light_band=LightBand.good,
        pot_diameter_cm=18.0,
        terracotta=False,
        no_drainage=False,
        heating=False,
        near_radiator=False,
        outdoor=False,
    )
    return UnlearnedInputs(**{**base.__dict__, **changes})


BASE = unlearned_interval(inputs())[0]


async def test_the_rest_interval_starts_two_weeks_before_the_dark_months(
    engine_world: EngineWorld,
) -> None:
    w = engine_world  # dark months October to March (the latitude fallback)
    # the cycle's start day decides: Sep 16 is growing, Sep 17 (14 days before October 1) is rest
    w.clock.set(datetime(2026, 9, 16, 10, 0, tzinfo=UTC))
    early = await past_calibration(w, last_hours_ago=0)
    w.clock.set(datetime(2026, 9, 17, 10, 0, tzinfo=UTC))
    late = await past_calibration(w, last_hours_ago=0)
    before, after = await w.engine.estimate(early), await w.engine.estimate(late)
    assert (before.season, after.season) == (GrowthSeason.growing, GrowthSeason.rest)
    assert after.unlearned_interval_days == before.unlearned_interval_days * 12 / 8
    assert after.factors == before.factors
    assert after.learned_factor == before.learned_factor


def test_the_base_interval_is_the_class_and_season() -> None:
    assert BASE == 8.0
    assert unlearned_interval(inputs(season=GrowthSeason.rest))[0] == 12.0
    assert unlearned_interval(inputs(sensitivity=None))[0] == BASE  # unknown counts as average
    wet = unlearned_interval(inputs(sensitivity=WateringSensitivity.moisture_loving))[0]
    dry = unlearned_interval(inputs(sensitivity=WateringSensitivity.drought_tolerant))[0]
    assert wet < BASE < dry


@pytest.mark.parametrize(
    ("changes", "direction", "name"),
    [
        ({"light_band": LightBand.too_dark}, 1, "light"),
        ({"light_band": LightBand.low}, 1, "light"),
        ({"light_band": LightBand.very_bright}, -1, "light"),
        ({"pot_diameter_cm": 10.0}, -1, "small_pot"),
        ({"pot_diameter_cm": 30.0}, 1, "large_pot"),
        ({"terracotta": True}, -1, "terracotta"),
        ({"no_drainage": True}, 1, "no_drainage"),
        ({"heating": True}, -1, "heating"),
        ({"heating": True, "near_radiator": True}, -1, "radiator"),
        ({"outdoor": True}, -1, "outdoor"),
    ],
)
def test_each_factor_moves_the_estimate_the_documented_way(
    changes: dict[str, object], direction: int, name: str
) -> None:
    interval, factors = unlearned_interval(inputs(**changes))
    assert name in factors
    assert (interval - BASE) * direction > 0


def test_facts_nobody_entered_move_nothing() -> None:
    interval, factors = unlearned_interval(
        inputs(light_band=None, pot_diameter_cm=None, heating=None)
    )
    assert interval == BASE
    assert factors == {}


def test_outdoor_only_counts_in_a_growing_month_and_radiator_only_with_heating() -> None:
    assert "outdoor" not in unlearned_interval(inputs(outdoor=True, season=GrowthSeason.rest))[1]
    assert "radiator" not in unlearned_interval(inputs(near_radiator=True))[1]


def test_water_culture_is_a_seven_day_change() -> None:
    interval, factors = unlearned_interval(inputs(medium=GrowingMedium.water_culture))
    assert interval == k.WATER_CULTURE_INTERVAL_DAYS == 7.0
    assert factors == {}


def test_next_check_bounds() -> None:
    assert next_check_days(1.0, ReadingMeaning.not_ready) >= 1
    assert next_check_days(1.0, ReadingMeaning.veto) >= 2
    assert next_check_days(10.0, ReadingMeaning.not_ready) == 3
    assert next_check_days(10.0, ReadingMeaning.veto) == 5
    assert next_check_days(10.0, ReadingMeaning.ready) == 0


def test_rounding_is_half_up() -> None:
    assert [round_half_up(x) for x in (0.5, 1.5, 2.5, 2.4)] == [1, 2, 3, 2]


async def test_next_check_in_days_on_the_engine(bare_world: EngineWorld) -> None:
    w = bare_world
    pid = await w.new_plant(sensitivity=AVG)
    assert await w.engine.next_check_in_days(pid, ReadingMeaning.not_ready) >= 1
    assert await w.engine.next_check_in_days(pid, ReadingMeaning.veto) >= 2


async def _unlearned(w: EngineWorld, pid: int) -> float:
    return (await w.engine.cycle_estimates(pid, limit=1))[0].interval_days  # type: ignore[arg-type]


async def test_the_learned_factor_moves_down_after_an_early_ready_reading(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    pid = await w.new_plant(sensitivity=AVG)
    start = w.clock.now() - 20 * DAY
    await w.watering(pid, happened_at=start, recorded_at=start)
    assert (await w.engine.estimate(pid)).learned_factor == 1.0
    unlearned = await _unlearned(w, pid)
    at = start + timedelta(days=unlearned / 2)  # day 4 of an 8-day estimate
    await w.reading(pid, FD, ReadingLevel.dry, happened_at=at, recorded_at=at)
    assert (await w.engine.estimate(pid)).learned_factor == pytest.approx(0.5)


async def test_the_learned_factor_moves_up_after_a_late_not_ready_reading(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    pid = await w.new_plant(sensitivity=AVG)
    start = w.clock.now() - 20 * DAY
    await w.watering(pid, happened_at=start, recorded_at=start)
    unlearned = await _unlearned(w, pid)
    at = start + timedelta(days=unlearned + 1)  # day 9 of an 8-day estimate
    await w.reading(pid, FD, ReadingLevel.moist, happened_at=at, recorded_at=at)
    factor = (await w.engine.estimate(pid)).learned_factor
    assert factor == pytest.approx((unlearned + 2) / unlearned)
    assert factor > 1.0


async def test_voiding_the_reading_restores_the_previous_value_exactly(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    pid = await w.new_plant(sensitivity=AVG)
    start = w.clock.now() - 30 * DAY
    await w.watering(pid, happened_at=start, recorded_at=start)
    unlearned = await _unlearned(w, pid)
    first = start + timedelta(days=0.8 * unlearned)
    await w.reading(pid, FD, ReadingLevel.dry, happened_at=first, recorded_at=first)
    second_start = start + timedelta(days=0.8 * unlearned + 1)
    await w.watering(pid, happened_at=second_start, recorded_at=second_start)
    before = await w.engine.estimate(pid)
    assert before.learned_factor == pytest.approx(0.8)
    second = second_start + timedelta(days=0.5 * unlearned)
    moving = await w.reading(pid, FD, ReadingLevel.dry, happened_at=second, recorded_at=second)
    assert (await w.engine.estimate(pid)).learned_factor == pytest.approx((0.8 * 0.5) ** 0.5)
    await w.care.void(w.admin, UndoTarget(kind="reading", id=moving))
    restored = await w.engine.estimate(pid)
    assert restored.learned_factor == before.learned_factor
    assert restored.interval_days == before.interval_days


async def test_the_learned_factor_stays_within_its_bounds(bare_world: EngineWorld) -> None:
    w = bare_world
    low = await w.new_plant(sensitivity=AVG)
    for n in range(10):  # ready an hour after watering: far below any estimate
        at = w.clock.now() - (11 - n) * DAY
        await w.watering(low, happened_at=at, recorded_at=at)
        ready = at + HOUR
        await w.reading(low, FD, ReadingLevel.dry, happened_at=ready, recorded_at=ready)
    assert (await w.engine.estimate(low)).learned_factor == k.LEARNED_FACTOR_MIN
    high = await w.new_plant(sensitivity=AVG)
    for n in range(10):  # still not ready after 59 days
        at = w.clock.now() - (10 - n) * 60 * DAY
        await w.watering(high, happened_at=at, recorded_at=at)
        late = at + 59 * DAY
        await w.reading(high, FD, ReadingLevel.moist, happened_at=late, recorded_at=late)
    assert (await w.engine.estimate(high)).learned_factor == k.LEARNED_FACTOR_MAX


async def test_calibration_count_reaches_three_after_three_completed_cycles(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    pid = await w.new_plant(sensitivity=AVG)
    counts = []
    for back in (30, 22, 14, 6):
        at = w.clock.now() - back * DAY
        await w.watering(pid, happened_at=at, recorded_at=at)
        counts.append((await w.engine.estimate(pid)).calibration_cycles_completed)
    assert counts == [0, 1, 2, 3]


async def test_inferred_rain_postpones_an_outdoor_watering_and_teaches_nothing(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    pid = await past_calibration(w, outdoor=True, rain_exposed=True)
    before = await w.engine.estimate(pid)
    assert await _allowed(w, pid)
    now = w.clock.now()
    await w.care.record_environment_event(
        SYSTEM,
        pid,
        EnvironmentKind.rain,
        amount_mm=5.0,
        period_start=now - 4 * HOUR,
        period_end=now - 3 * HOUR,
        dedupe_key="rain-1",
    )
    advice = await w.engine.guarded_advice(pid)
    assert advice.action is DecisionAction.check_first
    assert advice.check_kind is FD
    assert (await w.engine.estimate(pid)).learned_factor == before.learned_factor
    assert all(r.check_kind is not None for r in await w.care.readings(pid))
    assert await w.care.readings(pid) == ()  # a rain event is no reading
    assert (await w.care.care_cycle(pid)).started_by is not None
    after = await w.care.entries(pid)
    assert len(after) == 4  # and no care entry


async def _allowed(w: EngineWorld, pid: int) -> bool:
    return (await w.engine.guarded_advice(pid)).action is DecisionAction.water  # type: ignore[arg-type]


async def test_an_old_not_ready_reading_is_not_a_veto_and_ready_needs_no_status(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    pid = await past_calibration(w, status=PlantStatus.healthy)
    await read_ago(w, pid, FD, ReadingLevel.moist, 30 * HOUR)
    assert await _allowed(w, pid)

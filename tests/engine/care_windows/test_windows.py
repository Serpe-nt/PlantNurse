"""The window table (care-rules.md section 6): every row, pure and through the real Engine."""

from __future__ import annotations

import pytest

from plantnurse.domain.enums import (
    GrowingMedium,
    PlantStatus,
    TaskKind,
    TaskOrigin,
    WateringSensitivity,
)
from plantnurse.engine.care_windows.windows import drought_late_days, window_offsets
from tests.engine.conftest import EngineWorld

H, S, C = PlantStatus.healthy, PlantStatus.stressed, PlantStatus.critical
DRY, AVG, WET = (
    WateringSensitivity.drought_tolerant,
    WateringSensitivity.average,
    WateringSensitivity.moisture_loving,
)
K, TO = TaskKind, TaskOrigin

# (kind, origin, status, class, interval in days) -> (days early, days late)
TABLE = [
    (K.water, TO.ready_reading, H, DRY, 28.0, (0, 0)),  # row 1
    (K.water, TO.ready_reading, C, AVG, 8.0, (0, 0)),
    (K.follow_up, TO.diagnosis_follow_up, H, AVG, 8.0, (0, 1)),  # row 2
    (K.rescue_checkpoint, TO.rescue_checkpoint, S, AVG, 8.0, (0, 1)),
    (K.pest_treatment, TO.pest_protocol, S, DRY, 8.0, (0, 1)),
    (K.isolate, TO.pest_protocol, H, AVG, 8.0, (0, 1)),
    (K.pest_inspection, TO.pest_protocol, H, AVG, 8.0, (0, 1)),
    (K.set_traps, TO.pest_protocol, C, AVG, 8.0, (0, 1)),
    (K.water, TO.decision, S, AVG, 8.0, (0, 0)),  # row 3
    (K.check, TO.decision, C, DRY, 28.0, (0, 0)),
    (K.check, TO.calibration, S, AVG, 8.0, (0, 0)),
    (K.check, TO.first_check, C, AVG, 8.0, (0, 0)),
    (K.water, TO.decision, H, DRY, 10.0, (0, 3)),  # row 4: late by 3 ...
    (K.water, TO.decision, H, DRY, 30.0, (0, 6)),  # ... or 20% of a 30-day interval
    (K.water, TO.decision, H, DRY, 17.5, (0, 4)),  # 3.5 rounds half up
    (K.water, TO.decision, H, AVG, 8.0, (-1, 1)),  # row 5
    (K.water, TO.decision, H, None, 8.0, (-1, 1)),  # unknown class counts as average
    (K.water, TO.decision, H, WET, 5.0, (-1, 0)),  # row 6
    (K.reservoir_check, TO.decision, H, AVG, 8.0, (-1, 1)),  # row 7 ...
    (K.reservoir_check, TO.decision, C, AVG, 8.0, (-1, 1)),  # ... also for a plant in trouble
    (K.refill, TO.decision, S, AVG, 8.0, (-1, 1)),
    (K.water_change, TO.recurrence, H, None, 7.0, (-1, 1)),
    (K.flush, TO.recurrence, H, AVG, 8.0, (-1, 1)),
    (K.check, TO.calibration, H, DRY, 28.0, (0, 1)),  # row 8
    (K.check, TO.first_check, H, WET, 5.0, (0, 1)),  # row 9
    (K.check, TO.decision, H, DRY, 10.0, (0, 3)),  # row 10: the class's watering row
    (K.check, TO.decision, H, WET, 5.0, (-1, 0)),
    (K.rotate, TO.recurrence, H, AVG, 8.0, (-7, 7)),  # row 11, for every plant
    (K.rotate, TO.recurrence, C, AVG, 8.0, (-7, 7)),
    (K.clean_leaves, TO.recurrence, S, AVG, 8.0, (-7, 7)),
    (K.feed, TO.recurrence, H, AVG, 8.0, (-3, 7)),
    (K.pest_check, TO.recurrence, C, AVG, 8.0, (-5, 5)),
    (K.pest_check, TO.pest_protocol, H, AVG, 8.0, (-5, 5)),  # a pest watch is a chore
    (K.repot_check, TO.recurrence, H, AVG, 8.0, (-14, 14)),
    (K.intake_question, TO.intake_question, H, AVG, 8.0, (0, 14)),
    (K.mist, TO.recurrence, H, AVG, 8.0, (-3, 3)),  # row 12, starting values
    (K.humidity_care, TO.recurrence, S, AVG, 8.0, (-3, 3)),
    (K.risk_fix, TO.risk_fix, H, AVG, 8.0, (0, 6)),
    (K.seasonal_advice, TO.seasonal_advice, H, AVG, 8.0, (0, 6)),
    (K.photo_request, TO.photo_request, C, AVG, 8.0, (0, 6)),
]


@pytest.mark.parametrize(("kind", "origin", "status", "sens", "interval", "expected"), TABLE)
def test_every_row_of_the_window_table(
    kind: TaskKind,
    origin: TaskOrigin,
    status: PlantStatus,
    sens: WateringSensitivity | None,
    interval: float,
    expected: tuple[int, int],
) -> None:
    assert window_offsets(kind, origin, status, sens, interval) == expected


def test_drought_tolerant_lateness_is_the_larger_of_three_days_and_a_fifth() -> None:
    assert [drought_late_days(x) for x in (5, 10, 15, 16, 17.5, 30, 28)] == [3, 3, 3, 3, 4, 6, 6]


async def test_the_real_engine_reads_the_estimated_interval_for_a_drought_tolerant_plant(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    plant = await w.new_plant(sensitivity=DRY)
    interval = (await w.engine.estimate(plant)).interval_days
    window = await w.engine.window_for(K.water, TO.decision, plant, w.today)
    assert (window.earliest_on, (window.latest_on - w.today).days) == (
        w.today,
        drought_late_days(interval),
    )
    assert interval > 15  # the rest months: a long interval, so more than the three-day minimum


async def test_a_stressed_plant_keeps_the_reservoir_row_and_ordinary_chore_windows(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    plant = await w.new_plant(
        medium=GrowingMedium.clay_pebbles_reservoir, sensitivity=AVG, status=S
    )
    reservoir = await w.engine.window_for(K.reservoir_check, TO.decision, plant, w.today)
    assert ((reservoir.earliest_on - w.today).days, (reservoir.latest_on - w.today).days) == (-1, 1)
    rotate = await w.engine.window_for(K.rotate, TO.recurrence, plant, w.today)
    assert (rotate.latest_on - rotate.earliest_on).days == 14

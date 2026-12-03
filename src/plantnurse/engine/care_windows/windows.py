"""The window table of care-rules.md section 6 and the snooze rules of section 9.4, as pure functions."""

from __future__ import annotations

from plantnurse.config import DEFAULTS
from plantnurse.domain.enums import PlantStatus, TaskKind, TaskOrigin, WateringSensitivity
from plantnurse.engine.care_windows import constants as k
from plantnurse.engine.estimator.model import round_half_up

PEST_PROTOCOL_KINDS = frozenset(
    {TaskKind.isolate, TaskKind.pest_treatment, TaskKind.pest_inspection, TaskKind.set_traps}
)
ROW_2_KINDS = PEST_PROTOCOL_KINDS | {TaskKind.follow_up, TaskKind.rescue_checkpoint}
RESERVOIR_KINDS = frozenset(
    {TaskKind.reservoir_check, TaskKind.refill, TaskKind.water_change, TaskKind.flush}
)
# Never snoozed (care-rules.md 9.4): checks, reservoir checks, photo requests, intake questions, plus row 2.
NO_SNOOZE_KINDS = ROW_2_KINDS | {
    TaskKind.check,
    TaskKind.reservoir_check,
    TaskKind.photo_request,
    TaskKind.intake_question,
}
WATERING_ROW_KINDS = frozenset({TaskKind.water, TaskKind.check})


def drought_late_days(interval_days: float) -> int:
    """Row 4: late by the larger of 3 days or 20% of the estimated interval, rounded half up."""
    return max(k.DROUGHT_LATE_MIN_DAYS, round_half_up(k.DROUGHT_LATE_SHARE * interval_days))


def class_window(sensitivity: WateringSensitivity | None, interval_days: float) -> tuple[int, int]:
    """Rows 4 to 6 (an unknown class is average)."""
    if sensitivity is WateringSensitivity.drought_tolerant:
        return (0, drought_late_days(interval_days))
    if sensitivity is WateringSensitivity.moisture_loving:
        return k.MOISTURE_WINDOW
    return k.AVERAGE_WINDOW


def window_offsets(
    kind: TaskKind,
    origin: TaskOrigin,
    status: PlantStatus,
    sensitivity: WateringSensitivity | None,
    interval_days: float,
) -> tuple[int, int]:
    """(days early, days late) of the first row that matches; interval_days matters for row 4 only."""
    trouble = status is not PlantStatus.healthy
    if origin is TaskOrigin.ready_reading:  # row 1
        return k.TROUBLE_WINDOW
    if kind in ROW_2_KINDS:  # row 2
        return k.ONE_DAY_LATE_WINDOW
    if kind in WATERING_ROW_KINDS and trouble:  # row 3
        return k.TROUBLE_WINDOW
    if kind is TaskKind.water:  # rows 4 to 6
        return class_window(sensitivity, interval_days)
    if kind in RESERVOIR_KINDS:  # row 7
        return k.RESERVOIR_WINDOW
    if origin is TaskOrigin.calibration:  # row 8
        return k.CALIBRATION_WINDOW
    if origin is TaskOrigin.first_check:  # row 9
        return k.FIRST_CHECK_WINDOW
    if kind is TaskKind.check:  # row 10
        return class_window(sensitivity, interval_days)
    if (chore := DEFAULTS.chore_windows_days.get(kind.value)) is not None:  # row 11
        return chore
    return k.MIST_WINDOWS[kind]  # row 12


def needs_interval(kind: TaskKind, origin: TaskOrigin, status: PlantStatus) -> bool:
    """Only a healthy drought-tolerant watering or check reads the estimated interval (row 4)."""
    return (
        kind in WATERING_ROW_KINDS
        and status is PlantStatus.healthy
        and origin not in (TaskOrigin.ready_reading, TaskOrigin.calibration, TaskOrigin.first_check)
    )


def snooze_allowance(sensitivity: WateringSensitivity | None) -> int:
    """Days a snooze may reach past the latest day, by watering class (unknown: average)."""
    return DEFAULTS.snooze_allowance_days[(sensitivity or WateringSensitivity.average).value]

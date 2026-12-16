"""The estimator as pure functions (engine.md section 7): days until ready, derived from history."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from plantnurse.domain.enums import (
    GrowingMedium,
    GrowthSeason,
    LightBand,
    ReadingMeaning,
    WateringSensitivity,
)
from plantnurse.domain.services import CycleHistory
from plantnurse.engine import constants as k


def round_half_up(value: float) -> int:
    return math.floor(value + 0.5)


@dataclass(frozen=True)
class UnlearnedInputs:
    """Every fact the base estimate reads; None or False means nobody entered it."""

    sensitivity: WateringSensitivity | None  # None: the unknown class, treated as average
    medium: GrowingMedium
    season: GrowthSeason
    light_band: LightBand | None
    pot_diameter_cm: float | None
    terracotta: bool
    no_drainage: bool
    heating: bool | None
    near_radiator: bool
    outdoor: bool


def unlearned_interval(i: UnlearnedInputs) -> tuple[float, dict[str, float]]:
    """Base interval for the class and season times the factors; the factors that applied."""
    if i.medium is GrowingMedium.water_culture:
        return k.WATER_CULTURE_INTERVAL_DAYS, {}  # no drying rate: a water change on an interval
    growing, rest = k.BASE_INTERVAL_DAYS[i.sensitivity or WateringSensitivity.average]
    interval = growing if i.season is GrowthSeason.growing else rest
    factors: dict[str, float] = {}
    if i.light_band is not None:
        factors["light"] = k.LIGHT_FACTOR[i.light_band]
    if i.pot_diameter_cm is not None and i.pot_diameter_cm < k.POT_SMALL_CM:
        factors["small_pot"] = k.POT_SMALL_FACTOR
    elif i.pot_diameter_cm is not None and i.pot_diameter_cm > k.POT_LARGE_CM:
        factors["large_pot"] = k.POT_LARGE_FACTOR
    if i.terracotta:
        factors["terracotta"] = k.TERRACOTTA_FACTOR
    if i.no_drainage:
        factors["no_drainage"] = k.NO_DRAINAGE_FACTOR
    if i.heating:
        factors["heating"] = k.HEATING_FACTOR
        if i.near_radiator:
            factors["radiator"] = k.RADIATOR_FACTOR
    if i.outdoor and i.season is GrowthSeason.growing:
        factors["outdoor"] = k.OUTDOOR_GROWING_FACTOR
    for value in factors.values():
        interval *= value
    return interval, factors


def observation(cycle: CycleHistory, unlearned_days: float) -> float | None:
    """What one cycle says about the plant: the days it took divided by the unlearned estimate.

    A ready reading counts at its first one. Without one, a not-ready reading (never a veto) at or after
    the estimate counts at its latest, plus a day. Otherwise the cycle says nothing."""
    start = cycle.watering.happened_at

    def days(at: datetime) -> float:
        return (at - start).total_seconds() / 86400

    ready = [r for r in cycle.readings if r.meaning is ReadingMeaning.ready]
    if ready:
        return days(ready[0].happened_at) / unlearned_days
    late = [
        r
        for r in cycle.readings
        if r.meaning is ReadingMeaning.not_ready and days(r.happened_at) >= unlearned_days
    ]
    if late:
        return (days(late[-1].happened_at) + k.OVERDUE_NOT_READY_EXTRA_DAYS) / unlearned_days
    return None


def learned_factor(
    cycles_oldest_first: Sequence[CycleHistory], unlearned_of: Callable[[CycleHistory], float]
) -> float:
    """The geometric mean of the last five observations, clamped; 1.0 with none. Never stored."""
    seen = [
        obs for c in cycles_oldest_first if (obs := observation(c, unlearned_of(c))) is not None
    ]
    recent = seen[-k.LEARNED_CYCLES :]
    if not recent:
        return 1.0
    mean = math.exp(sum(math.log(max(o, 1e-6)) for o in recent) / len(recent))
    return min(k.LEARNED_FACTOR_MAX, max(k.LEARNED_FACTOR_MIN, mean))


def ready_on(started_on: date, interval_days: float) -> date:
    return started_on + timedelta(days=round_half_up(interval_days))


def next_check_days(interval_days: float, meaning: ReadingMeaning) -> int:
    """Days to the next check after a reading (starting values); 0 after a ready one."""
    if meaning is ReadingMeaning.not_ready:
        share, floor = k.NOT_READY_NEXT_CHECK
    elif meaning is ReadingMeaning.veto:
        share, floor = k.VETO_NEXT_CHECK
    else:
        return 0
    return max(floor, round_half_up(share * interval_days))

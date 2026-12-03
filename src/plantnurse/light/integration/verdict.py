"""Light classes, the verdict, the scorch flag and spot comparison. Pure functions over plain data."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from plantnurse.config import DEFAULTS
from plantnurse.domain.enums import LightBand, LightClass, ScorchTrigger, SunTolerance
from plantnurse.domain.light_weather import ClassThresholds, light_band
from plantnurse.light.integration import constants as K
from plantnurse.light.integration.daily import Exceedance, MonthMeans


def class_thresholds(light_class: LightClass) -> ClassThresholds:
    """Thresholds of a class on the level plane, mol/m2/day, from the shared defaults."""
    survival, good = DEFAULTS.light_class_thresholds[light_class.value]
    return ClassThresholds(
        light_class=light_class,
        survival_min=survival,
        good_growth_min=good,
        very_bright_from=DEFAULTS.very_bright_factor * good,
    )


class VerdictReason(StrEnum):
    BELOW_SURVIVAL = "below_survival"
    BELOW_GOOD_GROWTH = "below_good_growth"
    WITHIN_GOOD_RANGE = "within_good_range"
    AT_OR_ABOVE_VERY_BRIGHT = "at_or_above_very_bright"


_REASON = {
    LightBand.too_dark: VerdictReason.BELOW_SURVIVAL,
    LightBand.low: VerdictReason.BELOW_GOOD_GROWTH,
    LightBand.good: VerdictReason.WITHIN_GOOD_RANGE,
    LightBand.very_bright: VerdictReason.AT_OR_ABOVE_VERY_BRIGHT,
}


def brightest_months(dli_level: Mapping[int, float]) -> tuple[int, ...]:
    """The six months with the largest level-plane DLI (ties: the lower month), ascending."""
    ranked = sorted(dli_level, key=lambda m: (-dli_level[m], m))
    return tuple(sorted(ranked[: K.GROWING_SEASON_MONTHS]))


@dataclass(frozen=True)
class GrowingSeason:
    months: tuple[int, ...]
    dli_level: float  # the measure the verdict uses: mean level-plane DLI of those months
    dli_tilted: float  # extra information only
    sun_hours: float


def growing_season(profile: Mapping[int, MonthMeans]) -> GrowingSeason:
    """Growing-season measure of a monthly profile (six brightest months, or all there are)."""
    if not profile:
        raise ValueError("a monthly profile needs at least one month")
    months = brightest_months({m: v.dli_level for m, v in profile.items()})
    n = len(months)
    return GrowingSeason(
        months=months,
        dli_level=sum(profile[m].dli_level for m in months) / n,
        dli_tilted=sum(profile[m].dli_tilted for m in months) / n,
        sun_hours=sum(profile[m].sun_hours for m in months) / n,
    )


@dataclass(frozen=True)
class Verdict:
    band: LightBand
    reason: VerdictReason  # machine-readable; surfaces write the words
    growing_season_dli: float
    growing_season_tilted_dli: float
    brightest_months: tuple[int, ...]
    survival_min: float
    good_growth_min: float
    very_bright_from: float
    current_month: int
    current_month_dli: float
    current_month_tilted_dli: float


def verdict(
    profile: Mapping[int, MonthMeans], light_class: LightClass, current_month: int
) -> Verdict:
    """Band of the growing-season measure on the level plane. Never the current month, never the
    tilted plane, never the sun tolerance."""
    season = growing_season(profile)
    t = class_thresholds(light_class)
    band = light_band(season.dli_level, t)
    now = profile.get(current_month)
    return Verdict(
        band=band,
        reason=_REASON[band],
        growing_season_dli=season.dli_level,
        growing_season_tilted_dli=season.dli_tilted,
        brightest_months=season.months,
        survival_min=t.survival_min,
        good_growth_min=t.good_growth_min,
        very_bright_from=t.very_bright_from,
        current_month=current_month,
        current_month_dli=now.dli_level if now else 0.0,
        current_month_tilted_dli=now.dli_tilted if now else 0.0,
    )


# --- scorch ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Scorch:
    risk: bool
    trigger: ScorchTrigger | None  # None exactly when risk is False
    threshold_umol: float | None  # None for SunTolerance.high
    current_exceedance_hours: float | None  # this month at that threshold; None for high


def exceedance_at(exceedance: Exceedance, tolerance: SunTolerance) -> float | None:
    """Exceedance hours at the tolerance's threshold; None for high (never flagged)."""
    threshold = K.SCORCH_THRESHOLD_UMOL.get(tolerance.value)
    if threshold is None:
        return None
    return exceedance[K.EXCEEDANCE_THRESHOLDS_UMOL.index(threshold)]


def scorch(
    tolerance: SunTolerance,
    this_month: Exceedance,
    *,
    last_month: Exceedance | None = None,
    days_since_move: int | None = None,
    previous_spot_this_month: Exceedance | None = None,
) -> Scorch:
    """Scorch flag from exceedance hours of level-plane beam (never a band).

    Needs intensity (this month at the threshold at least 1.0 h/day) and a step change: a move within
    the last 21 days to a spot with more exceedance hours than the previous one (`move`, reported
    first), or a spring rise (last month under 0.5 h/day at this geometry). Unknown inputs
    (None) never create a step change."""
    now = exceedance_at(this_month, tolerance)
    threshold = K.SCORCH_THRESHOLD_UMOL.get(tolerance.value)
    if now is None or threshold is None:
        return Scorch(False, None, None, None)
    trigger: ScorchTrigger | None = None
    if now >= K.SCORCH_MIN_EXCEEDANCE_H:
        before = (
            exceedance_at(previous_spot_this_month, tolerance) if previous_spot_this_month else None
        )
        last = exceedance_at(last_month, tolerance) if last_month else None
        if (
            days_since_move is not None
            and 0 <= days_since_move <= K.SCORCH_MOVE_WINDOW_DAYS
            and before is not None
            and now > before
        ):
            trigger = ScorchTrigger.move
        elif last is not None and last < K.SCORCH_SPRING_PREVIOUS_MAX_H:
            trigger = ScorchTrigger.spring_rise
    return Scorch(trigger is not None, trigger, threshold, now)


# --- spot comparison ------------------------------------------------------------------------


@dataclass(frozen=True)
class SpotCandidate:
    key: str  # the caller's name for the spot
    growing_season_dli: float


@dataclass(frozen=True)
class SpotRanking:
    ranked: tuple[SpotCandidate, ...]  # brightest first; ties keep the input order
    any_reaches_survival: bool
    any_reaches_good_growth: bool
    brightest: SpotCandidate | None


def compare_spots(candidates: Sequence[SpotCandidate], light_class: LightClass) -> SpotRanking:
    """Rank spots by growing-season measure and say whether any reaches the class minima."""
    t = class_thresholds(light_class)
    ranked = tuple(sorted(candidates, key=lambda c: -c.growing_season_dli))
    return SpotRanking(
        ranked=ranked,
        any_reaches_survival=any(c.growing_season_dli >= t.survival_min for c in ranked),
        any_reaches_good_growth=any(c.growing_season_dli >= t.good_growth_min for c in ranked),
        brightest=ranked[0] if ranked else None,
    )

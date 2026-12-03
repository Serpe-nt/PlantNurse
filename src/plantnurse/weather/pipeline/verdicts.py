"""Verdicts, the light basis for standing risks, the outlook and spot rating: pure functions over
profile data. The thresholds, bands and scorch rule come from T15; nothing here reads a species."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date

from plantnurse.domain.enums import (
    HeightSource,
    LightBand,
    LightClass,
    StandingRiskKind,
    SunTolerance,
)
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.light_weather import (
    ClassThresholds,
    HeatmapSpot,
    LightOutlook,
    LightRiskBasis,
    LightVerdict,
    OutlookMonth,
    RatedSpot,
    light_band,
)
from plantnurse.light import integration as li
from plantnurse.light.integration import constants as integration_constants
from plantnurse.weather.pipeline import constants as K


def previous_month(month: int) -> int:
    return (month - 2) % 12 + 1


def verdict_dto(
    plant_id: PlantId,
    light_class: LightClass,
    tolerance: SunTolerance,
    by_month: Mapping[int, li.MonthMeans],
    current_month: int,
    scorch: li.Scorch,
    height_source: HeightSource,
) -> LightVerdict:
    """The band is T15's verdict on the growing-season measure of the level plane: never the current
    month, never the tilted plane, never the sun tolerance."""
    v = li.verdict(by_month, light_class, current_month)
    season = li.growing_season(by_month)
    now = by_month[current_month]
    return LightVerdict(
        plant_id=plant_id,
        light_class=light_class,
        sun_tolerance=tolerance,
        band=v.band,
        thresholds=li.class_thresholds(light_class),
        growing_season_dli=v.growing_season_dli,
        growing_season_tilted_dli=v.growing_season_tilted_dli,
        growing_season_sun_hours=season.sun_hours,
        brightest_months=v.brightest_months,
        current_month=current_month,
        current_month_dli=now.dli_level,
        current_month_tilted_dli=now.dli_tilted,
        current_month_sun_hours=now.sun_hours,
        scorch_risk=scorch.risk,
        scorch_trigger=scorch.trigger,
        scorch_threshold_umol=scorch.threshold_umol,
        current_exceedance_hours=scorch.current_exceedance_hours,
        height_source=height_source,
    )


def risk_basis(v: LightVerdict) -> LightRiskBasis:
    """Standing risks are opened on the growing-season measure and the scorch flag only."""
    risks: list[StandingRiskKind] = []
    if v.band is LightBand.too_dark:
        risks.append(StandingRiskKind.too_dark)
    if v.scorch_risk:
        risks.append(StandingRiskKind.scorch_risk)
    return LightRiskBasis(
        plant_id=v.plant_id,
        risks=tuple(risks),
        growing_season_dli=v.growing_season_dli,
        survival_min=v.thresholds.survival_min,
        scorch_trigger=v.scorch_trigger,
        current_exceedance_hours=v.current_exceedance_hours,
    )


def spring_rise(by_month: Mapping[int, li.MonthMeans], month: int, tolerance: SunTolerance) -> bool:
    """A month at or above 1.0 h/day of exceedance at the tolerance's threshold after a month under
    0.5 h/day (light-weather.md 3.6). Never for `high`."""
    this = li.exceedance_at(by_month[month].exceedance, tolerance)
    before = li.exceedance_at(by_month[previous_month(month)].exceedance, tolerance)
    if this is None or before is None:
        return False
    return (
        this >= integration_constants.SCORCH_MIN_EXCEEDANCE_H
        and before < integration_constants.SCORCH_SPRING_PREVIOUS_MAX_H
    )


def outlook_dto(
    plant_id: PlantId,
    light_class: LightClass,
    tolerance: SunTolerance,
    by_month: Mapping[int, li.MonthMeans],
    today: date,
) -> LightOutlook:
    """Twelve months from the current household month, from the monthly profile only."""
    t = li.class_thresholds(light_class)
    months = []
    for i in range(K.MONTHS_IN_OUTLOOK):
        index = today.month - 1 + i
        month = index % 12 + 1
        m = by_month[month]
        months.append(
            OutlookMonth(
                year=today.year + index // 12,
                month=month,
                dli_level=m.dli_level,
                month_band=light_band(m.dli_level, t),
                sun_hours=m.sun_hours,
                spring_rise_scorch=spring_rise(by_month, month, tolerance),
            )
        )
    return LightOutlook(
        plant_id=plant_id,
        light_class=light_class,
        sun_tolerance=tolerance,
        months=tuple(months),
    )


def rate_spot(
    room_id: RoomId,
    spot: HeatmapSpot,
    thresholds: ClassThresholds,
    tolerance: SunTolerance | None,
    current_month: int,
) -> RatedSpot:
    """A heatmap spot against a class: the growing-season measure is the mean of its six brightest
    months; scorch is the candidate-spot rule (this month's exceedance at the threshold, 1.0 h/day)."""
    dli = {m.month: m.dli_level for m in spot.months}
    months = li.brightest_months(dli)
    measure = sum(dli[m] for m in months) / len(months)
    band = light_band(measure, thresholds)
    scorch: bool | None = None
    if tolerance is not None:
        this = spot.months[current_month - 1].exceedance
        hours = li.exceedance_at((this.above_300, this.above_500, this.above_800), tolerance)
        scorch = hours is not None and hours >= integration_constants.SCORCH_MIN_EXCEEDANCE_H
    return RatedSpot(
        room_id=room_id,
        spot=spot,
        growing_season_dli=measure,
        band=band,
        month_bands=tuple(light_band(m.dli_level, thresholds) for m in spot.months),
        current_month_dli=spot.months[current_month - 1].dli_level,
        suits=band in (LightBand.good, LightBand.very_bright),
        scorch_risk=scorch,
    )

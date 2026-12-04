"""Scripted stand-ins for the protocols the care package reads but does not own.

The shared fakes are bound to their own stores and plant IDs, so these small stubs answer from a script keyed by the
real plant IDs: light and weather, the intelligence protocol (rescue plan and second opinion) and the urgent-alert
entry point. Each records its calls so tests can count them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

from plantnurse.clock import Clock
from plantnurse.domain.actor import SYSTEM, Actor
from plantnurse.domain.ai import RescuePlanResult, RescueUnavailable, SecondOpinionResult
from plantnurse.domain.enums import (
    HeatmapSpotKind,
    HeightSource,
    LightBand,
    LightClass,
    PlanKind,
    ScorchTrigger,
    SecondOpinionReason,
    StandingRiskKind,
    SunTolerance,
    UnavailableReason,
    UrgentAlertKind,
)
from plantnurse.domain.errors import AIUnavailable, NotAvailable
from plantnurse.domain.ids import PlantId, ProtocolId, RoomId, WindowId
from plantnurse.domain.light_weather import (
    ClassThresholds,
    HeatingSeason,
    HeatmapSpot,
    LightOutlook,
    LightRiskBasis,
    LightVerdict,
    OutdoorAlert,
    OutlookMonth,
    RatedSpot,
    SpotComparison,
    WeatherHour,
    light_band,
)
from plantnurse.domain.nudges import AlertPayload
from plantnurse.domain.services import Health, PlanStage, SecondOpinion, StagedPlan

TABLE = {
    LightClass.low_light: (0.5, 1.5),
    LightClass.medium: (1.0, 3.0),
    LightClass.bright_indirect: (2.0, 5.0),
    LightClass.some_direct_sun: (4.0, 8.0),
    LightClass.full_sun: (8.0, 15.0),
}


def thresholds(light_class: LightClass) -> ClassThresholds:
    survival, good = TABLE[light_class]
    return ClassThresholds(
        light_class=light_class,
        survival_min=survival,
        good_growth_min=good,
        very_bright_from=3 * good,
    )


def rated(
    room_id: int,
    x: float,
    y: float,
    dli: float,
    *,
    light_class: LightClass = LightClass.medium,
    kind: HeatmapSpotKind = HeatmapSpotKind.sill,
    height: float = 0.8,
    window_id: int | None = None,
    scorch: bool = False,
) -> RatedSpot:
    band = light_band(dli, thresholds(light_class))
    return RatedSpot(
        room_id=RoomId(room_id),
        spot=HeatmapSpot(
            kind=kind, x_m=x, y_m=y, height_m=height,
            window_id=WindowId(window_id) if window_id else None,
            window_facing=None, window_distance_m=None, plant_id=None, months=(),
        ),
        growing_season_dli=dli,
        band=band,
        month_bands=(),
        current_month_dli=dli,
        suits=band in (LightBand.good, LightBand.very_bright),
        scorch_risk=scorch,
    )  # fmt: skip


@dataclass
class LightScript:
    dli: float  # growing-season light at the plant's own spot
    scorch: bool = False
    month_dli: dict[int, float] = field(default_factory=dict)  # per month; the rest use dli
    spring_scorch: frozenset[int] = frozenset()
    candidates: list[RatedSpot] = field(default_factory=list)


class StubLight:
    def __init__(self, clock: Clock, zone: str = "Europe/Berlin") -> None:
        self.clock = clock
        self.zone = ZoneInfo(zone)
        self.scripts: dict[int, LightScript] = {}
        self.calls = 0

    def _script(self, plant_id: PlantId) -> LightScript:
        self.calls += 1
        try:
            return self.scripts[plant_id]
        except KeyError:
            raise NotAvailable(UnavailableReason.no_location) from None

    def thresholds(self, light_class: LightClass) -> ClassThresholds:
        return thresholds(light_class)

    async def light_risk_basis(
        self, plant_id: PlantId, light_class: LightClass, sun_tolerance: SunTolerance
    ) -> LightRiskBasis:
        script = self._script(plant_id)
        th = thresholds(light_class)
        risks = tuple(
            kind
            for kind, on in (
                (StandingRiskKind.too_dark, script.dli < th.survival_min),
                (StandingRiskKind.scorch_risk, script.scorch),
            )
            if on
        )
        return LightRiskBasis(
            plant_id=plant_id, risks=risks, growing_season_dli=script.dli, survival_min=th.survival_min,
            scorch_trigger=ScorchTrigger.move if script.scorch else None, current_exceedance_hours=None,
        )  # fmt: skip

    async def light_verdict(
        self, plant_id: PlantId, light_class: LightClass, sun_tolerance: SunTolerance
    ) -> LightVerdict:
        script = self._script(plant_id)
        th = thresholds(light_class)
        month = self.clock.now().astimezone(self.zone).month
        current = script.month_dli.get(month, script.dli)
        return LightVerdict(
            plant_id=plant_id, light_class=light_class, sun_tolerance=sun_tolerance,
            band=light_band(script.dli, th), thresholds=th, growing_season_dli=script.dli,
            growing_season_tilted_dli=script.dli, growing_season_sun_hours=1.0, brightest_months=(5, 6, 7, 8, 9, 4),
            current_month=month, current_month_dli=current, current_month_tilted_dli=current,
            current_month_sun_hours=1.0, scorch_risk=script.scorch,
            scorch_trigger=ScorchTrigger.move if script.scorch else None, scorch_threshold_umol=None,
            current_exceedance_hours=None, height_source=HeightSource.preset,
        )  # fmt: skip

    async def outlook(
        self, plant_id: PlantId, light_class: LightClass, sun_tolerance: SunTolerance
    ) -> LightOutlook:
        script = self._script(plant_id)
        th = thresholds(light_class)
        now = self.clock.now().astimezone(self.zone)
        months = []
        for i in range(12):
            index = now.month - 1 + i
            year, month = now.year + index // 12, index % 12 + 1
            dli = script.month_dli.get(month, script.dli)
            months.append(
                OutlookMonth(
                    year=year, month=month, dli_level=dli, month_band=light_band(dli, th),
                    sun_hours=1.0, spring_rise_scorch=month in script.spring_scorch,
                )
            )  # fmt: skip
        return LightOutlook(
            plant_id=plant_id,
            light_class=light_class,
            sun_tolerance=sun_tolerance,
            months=tuple(months),
        )

    async def compare_spots(
        self,
        plant_id: PlantId,
        light_class: LightClass,
        *,
        sun_tolerance: SunTolerance | None = None,
    ) -> SpotComparison:
        script = self._script(plant_id)
        th = thresholds(light_class)
        ranked = tuple(sorted(script.candidates, key=lambda c: -c.growing_season_dli))
        best = max((c.growing_season_dli for c in ranked), default=0.0)
        return SpotComparison(
            plant_id=plant_id, thresholds=th, current_dli=script.dli, ranked=ranked,
            current_is_brightest=script.dli >= best,
            any_reaches_survival=any(c.growing_season_dli >= th.survival_min for c in ranked),
            any_reaches_good_growth=any(c.growing_season_dli >= th.good_growth_min for c in ranked),
            rooms_without_heatmap=(),
        )  # fmt: skip


class StubWeather:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.heating: bool | None = None  # None: not available
        self.forecast_min: float | None = None  # None: no forecast
        self.dark: tuple[int, ...] = (1, 2, 3, 10, 11, 12)
        self.alerts: list[OutdoorAlert] = []

    async def heating_season(self) -> HeatingSeason:
        if self.heating is None:
            raise NotAvailable(UnavailableReason.no_location)
        now = self.clock.now()
        return HeatingSeason(on=self.heating, mean_temperature_c=5.0, until=now)

    async def forecast(self, hours: int = 36) -> tuple[WeatherHour, ...]:
        if self.forecast_min is None:
            raise NotAvailable(UnavailableReason.no_location)
        now = self.clock.now()
        return tuple(
            WeatherHour(
                hour_end=now + timedelta(hours=i + 1), is_forecast=True, fetched_at=now,
                temperature_c=self.forecast_min if i == 20 else self.forecast_min + 5.0,
                relative_humidity=None, precipitation_mm=None, cloud_cover=None, wind_speed_ms=None,
                wind_gusts_ms=None, snow_depth_m=None, direct_radiation=None,
                direct_normal_irradiance=None, diffuse_radiation=None, shortwave_radiation=None,
            )
            for i in range(hours)
        )  # fmt: skip

    async def dark_months(self) -> tuple[int, ...]:
        return self.dark

    async def outdoor_alerts(
        self, plant_id: PlantId, min_temperature_c: float
    ) -> tuple[OutdoorAlert, ...]:
        return tuple(a for a in self.alerts if a.plant_id == plant_id)


def plan_of(*stages: tuple[Any, ...]) -> StagedPlan:
    """Stages as (day offset, action, wording[, observation])."""
    return StagedPlan(
        stages=tuple(
            PlanStage(
                day_offset=s[0], action=s[1], wording=s[2], observation=s[3] if len(s) > 3 else None
            )
            for s in stages
        ),
        standing_instructions="Keep it calm.",
    )


class StubIntelligence:
    """The rescue plan and the second opinion, recorded through Health as the AI package does."""

    def __init__(self, health: Health) -> None:
        self.health = health
        self.rescue_calls: list[tuple[PlantId, ProtocolId]] = []
        self.opinion_calls: list[tuple[PlantId, SecondOpinionReason]] = []
        self.rescue_script: StagedPlan | None = None
        self.opinion_script: StagedPlan | None = None
        self.unavailable = False  # raise AIUnavailable
        self.refuses = False  # answer RescueUnavailable, the non-model path

    @property
    def calls(self) -> int:
        return len(self.rescue_calls) + len(self.opinion_calls)

    async def rescue_plan(
        self, plant_id: PlantId, episode_id: ProtocolId, actor: Actor
    ) -> RescuePlanResult | RescueUnavailable:
        assert actor == SYSTEM
        self.rescue_calls.append((plant_id, episode_id))
        if self.unavailable:
            raise AIUnavailable()
        if self.refuses:
            return RescueUnavailable(kind="unavailable", plant_id=plant_id, reason="refused")
        plan = self.rescue_script
        assert plan is not None
        entry = await self.health.record_plan(
            SYSTEM, plant_id, PlanKind.rescue, plan, protocol_id=episode_id
        )
        return RescuePlanResult(
            kind="rescue_plan", plant_id=plant_id, episode_id=episode_id, summary="Rescue.", plan=plan,
            health_log_id=entry.id, superseded=False, from_cache=False, served_model="test",
        )  # fmt: skip

    async def second_opinion(
        self, plant_id: PlantId, reason: SecondOpinionReason, actor: Actor
    ) -> SecondOpinionResult | RescueUnavailable:
        assert actor == SYSTEM
        self.opinion_calls.append((plant_id, reason))
        if self.unavailable:
            raise AIUnavailable()
        if self.refuses:
            return RescueUnavailable(kind="unavailable", plant_id=plant_id, reason="refused")
        opinion = SecondOpinion(
            diagnosis_holds=self.opinion_script is None, revised_cause=None,
            revised_plan=self.opinion_script, notes="Second look.",
        )  # fmt: skip
        entry = await self.health.record_plan(SYSTEM, plant_id, PlanKind.second_opinion, opinion)
        return SecondOpinionResult(
            kind="second_opinion", plant_id=plant_id, reason=reason, opinion=opinion,
            health_log_id=entry.id, superseded=False, from_cache=False, served_model="test",
        )  # fmt: skip


class StubAlerts:
    def __init__(self) -> None:
        self.raised: dict[str, tuple[UrgentAlertKind, tuple[PlantId, ...], AlertPayload]] = {}
        self.calls = 0

    async def raise_alert(
        self, key: str, kind: UrgentAlertKind, plant_ids: tuple[PlantId, ...], payload: AlertPayload
    ) -> Any:
        self.calls += 1
        self.raised.setdefault(
            key, (kind, plant_ids, payload)
        )  # one alert per key, a repeat adds nothing

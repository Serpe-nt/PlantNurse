"""The estimator over a plant's facts: light, heating, season and history in, EstimatorOutput out."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from plantnurse.clock import local_date
from plantnurse.domain.engine import CycleEstimate, EstimatorOutput, LightSummary
from plantnurse.domain.enums import (
    GrowingMedium,
    GrowthSeason,
    LightBand,
    PotMaterial,
    ReadingMeaning,
    UnavailableReason,
)
from plantnurse.domain.errors import NotAvailable
from plantnurse.domain.light_weather import Light, Weather, fallback_dark_months, is_rest_day
from plantnurse.domain.presets import POT_DIAMETER_CM
from plantnurse.domain.services import CycleHistory, Household
from plantnurse.engine.estimator.model import (
    UnlearnedInputs,
    learned_factor,
    ready_on,
    unlearned_interval,
)
from plantnurse.engine.guards.facts import Deps, Facts


class EstimatorService:
    def __init__(self, deps: Deps) -> None:
        self._d = deps

    async def dark_months(self) -> tuple[int, ...]:
        """The months the weather queries mark dark, else the latitude fallback (an estimate)."""
        weather = self._d.opt(Weather)
        if weather is not None:
            try:
                return await weather.dark_months()
            except NotAvailable:
                pass
        household = self._d.opt(Household)
        location = await household.location() if household is not None else None
        return fallback_dark_months(location.latitude if location else None)

    async def heating(self) -> bool | None:
        weather = self._d.opt(Weather)
        if weather is None:
            return None
        try:
            return (await weather.heating_season()).on
        except NotAvailable:
            return None

    async def light_summary(self, facts: Facts) -> LightSummary:
        """The light verdict for the plant's species class, or why there is none."""
        light = self._d.opt(Light)
        profile = facts.profile
        if light is None or profile is None:
            return _no_light(UnavailableReason.not_computed)
        try:
            v = await light.light_verdict(
                facts.plant.id, profile.light_class, profile.sun_tolerance
            )
        except NotAvailable as exc:
            return _no_light(exc.reason)
        return LightSummary(
            band=v.band,
            growing_season_dli=v.growing_season_dli,
            survival_min=v.thresholds.survival_min,
            good_growth_min=v.thresholds.good_growth_min,
            direct_sun_hours=v.current_month_sun_hours,
            scorch=v.scorch_risk,
            unavailable_reason=None,
        )

    def _inputs(
        self, facts: Facts, band: LightBand | None, heating: bool | None, season: GrowthSeason
    ) -> UnlearnedInputs:
        plant = facts.plant
        return UnlearnedInputs(
            sensitivity=facts.sensitivity,
            medium=plant.medium,
            season=season,
            light_band=band,
            pot_diameter_cm=plant.pot_diameter_cm or POT_DIAMETER_CM.get(plant.pot_size),
            terracotta=plant.pot_material is PotMaterial.terracotta,
            no_drainage=plant.drainage.value == "no",
            heating=heating,
            near_radiator=plant.near_radiator,
            outdoor=plant.outdoor,
        )

    @staticmethod
    def _season(at: datetime, facts: Facts, dark: tuple[int, ...]) -> GrowthSeason:
        # rest from two weeks before the dark months (light-weather.md section 2.12)
        rest = is_rest_day(local_date(at, facts.zone), dark)
        return GrowthSeason.rest if rest else GrowthSeason.growing

    async def estimate(self, facts: Facts, light: LightSummary | None = None) -> EstimatorOutput:
        dark = await self.dark_months()
        light = light or await self.light_summary(facts)
        base = self._inputs(facts, light.band, await self.heating(), GrowthSeason.growing)
        seed = facts.start or facts.intake  # an intake watering seeds a plant with no cycle
        # the cycle's start day decides rest or growing, as in cycle_estimates (engine.md rule 7)
        season = self._season(seed.happened_at if seed else facts.now, facts, dark)
        interval, factors = unlearned_interval(replace(base, season=season))
        learned = 1.0
        if facts.plant.medium is not GrowingMedium.water_culture:
            learned = learned_factor(
                tuple(reversed(facts.cycles)),
                lambda c: unlearned_interval(
                    replace(base, season=self._season(c.watering.happened_at, facts, dark))
                )[0],
            )
        current = interval * learned
        ready = (
            None
            if facts.plant.medium is GrowingMedium.water_culture or seed is None
            else ready_on(local_date(seed.happened_at, facts.zone), current)
        )
        return EstimatorOutput(
            interval_days=current,
            unlearned_interval_days=interval,
            ready_on=ready,
            learned_factor=learned,
            factors=factors,
            season=season,
            calibration_cycles_completed=facts.completed_cycles,
            no_cycle_yet=facts.start is None,
            is_estimate=True,
        )

    async def cycle_estimates(self, facts: Facts, limit: int) -> tuple[CycleEstimate, ...]:
        """One per cycle-starting watering, newest first, from the history before that cycle."""
        dark = await self.dark_months()
        light = await self.light_summary(facts)
        base = self._inputs(facts, light.band, await self.heating(), GrowthSeason.growing)
        culture = facts.plant.medium is GrowingMedium.water_culture

        def unlearned_of(c: CycleHistory) -> float:
            season = self._season(c.watering.happened_at, facts, dark)
            return unlearned_interval(replace(base, season=season))[0]

        oldest_first = tuple(reversed(facts.cycles))
        out: list[CycleEstimate] = []
        for index, cycle in enumerate(oldest_first):
            before = learned_factor(oldest_first[:index], unlearned_of) if not culture else 1.0
            interval = unlearned_of(cycle) * before
            due = ready_on(local_date(cycle.watering.happened_at, facts.zone), interval)
            first_ready = next(
                (r for r in cycle.readings if r.meaning is ReadingMeaning.ready), None
            )
            on_due = [r for r in cycle.readings if local_date(r.happened_at, facts.zone) == due]
            out.append(
                CycleEstimate(
                    watering_id=cycle.watering.id,
                    cycle_started_at=cycle.watering.happened_at,
                    estimated_ready_on=due,
                    interval_days=interval,
                    first_ready_reading_at=first_ready.happened_at if first_ready else None,
                    reading_at_due=on_due[-1].meaning if on_due else None,
                )
            )
        return tuple(reversed(out))[:limit]


def _no_light(reason: UnavailableReason) -> LightSummary:
    return LightSummary(
        band=None,
        growing_season_dli=None,
        survival_min=None,
        good_growth_min=None,
        direct_sun_hours=None,
        scorch=False,
        unavailable_reason=reason,
    )

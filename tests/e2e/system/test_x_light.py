"""Scenario X (L1, L4, L6; release item 13): light, through the real weather and light packages.

The canonical living room (5 x 4 m, rotation 0: wall C faces south, wall B east) with recorded Open-Meteo
archive years for Berlin. Verdicts are asked with explicit light classes, so no species data decides them.
"""

from __future__ import annotations

from datetime import date, timedelta
from zoneinfo import ZoneInfo

from plantnurse.domain.ai import SpeciesKnowledge
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.enums import (
    BestSpotOutcome,
    GlazingPreset,
    HeightPreset,
    LightBand,
    LightClass,
    RoomKind,
    StandingRiskKind,
    SunTolerance,
    Wall,
    WallReflectance,
)
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.light_weather import Light, Weather
from plantnurse.domain.services import ObstructionProfile, RoomGeometry, WindowInput
from tests.e2e.system.helpers_2 import HarnessFactory, add_plant, script_species, traffic_hash

BERLIN = ZoneInfo("Europe/Berlin")


def west_room() -> RoomGeometry:
    """The living room's east window turned to the west: the one case the canonical rooms lack."""
    window = WindowInput(
        wall=Wall.D,
        offset_m=1.5,
        width_m=1.0,
        height_m=1.5,
        sill_m=0.8,
        reveal_depth_m=0.2,
        glazing=GlazingPreset.double,
        glazed_fraction=0.75,
        opens_for_airing=False,
        obstruction=ObstructionProfile(elevations_deg=(0.0,) * 24),
    )
    return RoomGeometry(
        name="West room",
        kind=RoomKind.indoor,
        width_m=5.0,
        depth_m=4.0,
        height_m=2.6,
        rotation_deg=0.0,
        wall_reflectance=WallReflectance.light,
        windows=(window,),
    )


async def test_light(e2e_factory: HarnessFactory) -> None:
    async with e2e_factory(load=False) as h:
        # species: a low-light plant profile, so the growing-season light decides the verdict
        script_species(h, light_class=LightClass.low_light, sun_tolerance=SunTolerance.low)
        ids = await h.load_household(only=["monstera", "fern", "aloe"])
        light, weather = h.container.get(Light), h.container.get(Weather)
        advisor = h.container.get(CareAdvisor)
        living = RoomId(ids["living_room"])
        await (
            h.tick()
        )  # the first tick: the weather archive (three recorded years) and the forecast
        assert h.weather.requests.count("archive") == 3
        assert 12 in await weather.dark_months()  # December is a dark month in the archive

        # 1. A spot with no beam at all still gets light: reflected room light is an additive term
        since = h.clock.now() - timedelta(days=10)
        corner = await add_plant(
            h, "Corner", "living_room", 0.3, 0.0, HeightPreset.floor, since=since
        )
        today = h.clock.now().astimezone(BERLIN).date()
        day = today - timedelta(days=2)
        run = await light.compute_light(day)
        assert corner in run.written
        recent = await light.recent_light(corner, LightClass.low_light, days=7)
        mine = next(d for d in recent.days if d.local_date == day)
        assert (
            mine.beam == 0.0 and mine.direct_sun_hours == 0.0
        )  # no direct sun in the corner in December
        assert mine.reflected > 0.0 and mine.dli_level > 0.0  # but the lit room still lights it
        verdict = await light.light_verdict(corner, LightClass.low_light, SunTolerance.low)
        assert (
            verdict.band is not LightBand.too_dark
        )  # a lit room is never too dark for a low-light plant
        assert verdict.growing_season_dli >= verdict.thresholds.survival_min > 0

        # 2. Direct-sun hours need the beam to reach the plant and DNI of at least 120 W/m2
        window_plant = await add_plant(h, "By the window", "living_room", 4.8, 2.0, since=since)
        clear, overcast = (
            date(2026, 11, 28),
            date(2026, 11, 29),
        )  # cloud 0 and 100 % in the recording
        await light.compute_light(clear)
        await light.compute_light(overcast)
        days = {
            d.local_date: d
            for d in (await light.recent_light(window_plant, LightClass.low_light, 7)).days
        }
        reach_clear = await light.evaluate_spot(living, 4.8, 2.0, 0.8, 11, on=clear)
        reach_overcast = await light.evaluate_spot(living, 4.8, 2.0, 0.8, 11, on=overcast)
        assert (
            reach_clear.beam_substeps > 0 and reach_overcast.beam_substeps > 0
        )  # the beam geometry is the same
        assert days[clear].direct_sun_hours > 0.0  # a clear day: sun hours
        assert (
            days[overcast].direct_sun_hours == 0.0
        )  # an overcast day: DNI under the threshold, none
        assert days[overcast].beam == 0.0 < days[clear].beam

        # 3. The east window's direct-sun hours all fall before solar noon; a west-facing case's after
        west = await h.services.inventory.create_room(await h.admin_actor(), west_room())
        for the_day in (date(2026, 5, 10), date(2026, 6, 21), date(2026, 8, 1)):
            for x, y in ((4.8, 2.0), (4.5, 1.5), (4.8, 2.6)):
                east_spot = await light.evaluate_spot(living, x, y, 0.8, the_day.month, on=the_day)
                assert east_spot.first_sun_utc is not None and east_spot.last_sun_utc is not None
                assert east_spot.last_sun_utc <= east_spot.solar_noon_utc, (the_day, x, y)
            for x, y in ((0.2, 2.0), (0.5, 1.5), (0.2, 2.6)):
                west_spot = await light.evaluate_spot(west.id, x, y, 0.8, the_day.month, on=the_day)
                assert west_spot.first_sun_utc is not None and west_spot.last_sun_utc is not None
                assert west_spot.first_sun_utc >= west_spot.solar_noon_utc, (the_day, x, y)

        # 4. December: nothing adequate over the growing season opens a low-light risk; advice compares spots
        species = h.container.get(SpeciesKnowledge)
        for p in await h.services.inventory.plants():
            if p.species_name:
                await species.get_or_create(
                    p.species_name
                )  # the scripted low-light profile, stored
        monstera = PlantId(ids["monstera"])
        verdict = await light.light_verdict(monstera, LightClass.low_light, SunTolerance.low)
        assert verdict.current_month == 12
        assert (
            verdict.growing_season_dli >= verdict.thresholds.survival_min
        )  # adequate over the season
        assert (
            verdict.current_month_dli < verdict.thresholds.survival_min
        )  # but December alone is below it
        assert verdict.band is not LightBand.too_dark
        basis = await light.light_risk_basis(monstera, LightClass.low_light, SunTolerance.low)
        assert StandingRiskKind.too_dark not in basis.risks
        kinds = {r.kind for r in await advisor.evaluate_risks(monstera)}
        assert StandingRiskKind.too_dark not in kinds
        compared: list[BestSpotOutcome] = []
        for key in ("monstera", "fern", "aloe"):
            plant = PlantId(ids[key])
            advice = await advisor.best_spot(plant)
            compared.append(advice.outcome)
            assert advice.outcome not in (BestSpotOutcome.move, BestSpotOutcome.no_adequate_spot)
            if advice.outcome is BestSpotOutcome.compare_only:
                assert advice.spots and all(o.place.band is None for o in advice.spots)
                assert advice.text == "Brighter spots you have:"
            if advice.outcome is BestSpotOutcome.brightest_already:
                assert advice.text == "This is the brightest spot you have." and not advice.spots
        assert set(compared) & {BestSpotOutcome.compare_only, BestSpotOutcome.brightest_already}, (
            compared
        )
        # a plant below its class minimum over the season is told so in a dark month by comparison only
        dark = await light.light_verdict(
            PlantId(ids["aloe"]), LightClass.low_light, SunTolerance.low
        )
        assert dark.band is LightBand.too_dark
        assert (await advisor.best_spot(PlantId(ids["aloe"]))).outcome in (
            BestSpotOutcome.compare_only,
            BestSpotOutcome.brightest_already,
        )
        print("TRAFFIC X", traffic_hash(h))

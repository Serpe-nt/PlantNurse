"""The optional dependencies, through their fakes and stubs: weather, light, care advisor."""

from __future__ import annotations

from typing import Any, cast

import pytest

from plantnurse.domain.care_advisor import CareAdvisor, PestProtocolView, Technique
from plantnurse.domain.enums import (
    CheckKind,
    DecisionAction,
    EstimateFlag,
    GrowthSeason,
    Language,
    LightBand,
    PestPhase,
    PestType,
    PlantStatus,
    ReadingLevel,
    UnavailableReason,
    WateringMethod,
)
from plantnurse.domain.ids import PlantId, ProtocolId
from plantnurse.domain.light_weather import Light, Weather
from plantnurse.engine import constants as k
from tests.contracts.light_weather import ELEV, LAT, LON, ROOM, SOUTH_WINDOW, ZONE, measured_hours
from tests.engine.conftest import EngineWorld, proposal
from tests.engine.support import AVG, MIN, read_ago
from tests.fakes.light_weather import FakeLight, FakeWeather

FD = CheckKind.finger_depth


@pytest.fixture
async def weather(bare_world: EngineWorld) -> FakeWeather:
    w = bare_world
    fake = FakeWeather(w.clock)
    await fake.arrange.set_location(LAT, LON, ELEV, ZONE)
    await fake.arrange.archive_ready()
    w.container.provide(Weather, cast(Any, fake))
    return fake


@pytest.fixture
async def light(bare_world: EngineWorld, weather: FakeWeather) -> FakeLight:
    fake = FakeLight(bare_world.clock, weather)
    await fake.arrange.weather_ready()
    bare_world.container.provide(Light, cast(Any, fake))
    return fake


# -- weather -----------------------------------------------------------------------------------


async def test_dark_months_decide_the_season_interval(
    bare_world: EngineWorld, weather: FakeWeather
) -> None:
    w = bare_world
    pid = await w.new_plant(sensitivity=AVG)
    weather.set_dark_months((12,))  # the clock is in December
    rest = await w.engine.estimate(pid)
    assert (rest.season, rest.unlearned_interval_days) == (GrowthSeason.rest, 12.0)
    weather.set_dark_months((6,))
    growing = await w.engine.estimate(pid)
    assert (growing.season, growing.unlearned_interval_days) == (GrowthSeason.growing, 8.0)
    assert growing.factors == {}


async def test_heating_and_outdoor_factors_apply_with_weather(
    bare_world: EngineWorld, weather: FakeWeather
) -> None:
    w = bare_world
    weather.set_dark_months((6,))
    indoor = await w.new_plant(sensitivity=AVG)
    radiator = await w.new_plant(sensitivity=AVG, near_radiator=True)
    outdoor = await w.new_plant(sensitivity=AVG, outdoor=True)
    warm = await w.engine.estimate(indoor)
    assert "heating" not in warm.factors
    weather.store(measured_hours(w.clock.now(), 120, temperature_c=5.0))  # a cold five days
    cold = await w.engine.estimate(indoor)
    assert cold.factors == {"heating": k.HEATING_FACTOR}
    assert cold.unlearned_interval_days == pytest.approx(8.0 * k.HEATING_FACTOR)
    near = await w.engine.estimate(radiator)
    assert near.factors == {"heating": k.HEATING_FACTOR, "radiator": k.RADIATOR_FACTOR}
    out = await w.engine.estimate(outdoor)
    assert out.factors == {"heating": k.HEATING_FACTOR, "outdoor": k.OUTDOOR_GROWING_FACTOR}
    weather.set_dark_months((12,))  # a rest month: no outdoor factor
    assert "outdoor" not in (await w.engine.estimate(outdoor)).factors
    state = await w.engine.evaluation_state(indoor)
    assert state.heating_season is True


# -- light -------------------------------------------------------------------------------------


async def _lit(
    w: EngineWorld, light: FakeLight, pid: PlantId, *, dli: float | None, placed: bool = True
) -> None:
    room = await light.arrange.room(ROOM, [SOUTH_WINDOW])
    await light.arrange.plant(
        room,
        1.0 if placed else None,
        1.0 if placed else None,
        0.8,
        monthly_dli=None if dli is None else [dli] * 12,
        plant_id=pid,
    )


@pytest.mark.parametrize(
    ("dli", "band", "factor"),
    [(0.1, LightBand.too_dark, 1.3), (200.0, LightBand.very_bright, 0.85)],
)
async def test_a_light_verdict_fills_the_summary_and_moves_the_estimate(
    bare_world: EngineWorld,
    weather: FakeWeather,
    light: FakeLight,
    dli: float,
    band: LightBand,
    factor: float,
) -> None:
    w = bare_world
    weather.set_dark_months((6,))
    pid = await w.new_plant(sensitivity=AVG)
    await _lit(w, light, pid, dli=dli)
    est = await w.engine.estimate(pid)
    assert est.factors["light"] == factor
    assert est.unlearned_interval_days == pytest.approx(8.0 * factor)
    summary = (await w.engine.evaluation_state(pid)).light
    assert summary.band is band
    assert summary.unavailable_reason is None
    assert summary.growing_season_dli == pytest.approx(dli)
    assert summary.survival_min is not None and summary.good_growth_min is not None


async def test_no_light_verdict_means_no_light_factor_and_a_flag(
    bare_world: EngineWorld, weather: FakeWeather, light: FakeLight
) -> None:
    w = bare_world
    weather.set_dark_months((6,))
    pid = await w.new_plant(sensitivity=AVG)
    await _lit(w, light, pid, dli=None, placed=False)  # not placed: nothing to compute
    assert "light" not in (await w.engine.estimate(pid)).factors
    state = await w.engine.evaluation_state(pid)
    assert state.light.band is None
    assert state.light.unavailable_reason is UnavailableReason.no_placement
    assert EstimateFlag.light_unavailable in state.guards.estimate_flags


# -- care advisor ------------------------------------------------------------------------------


class StubCareAdvisor:
    """Only what guarded_advice reads: the pest protocol and the technique."""

    def __init__(self) -> None:
        self.pest: PestProtocolView | None = None
        self.amounts: tuple[int, int] = (400, 650)

    async def standing_risks(self, plant_id: PlantId) -> tuple[object, ...]:
        return ()

    async def active_pest_protocol(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> PestProtocolView | None:
        return self.pest

    async def technique_for(self, plant_id: PlantId, *, lang: Language = Language.en) -> Technique:
        low, high = self.amounts
        return Technique(
            plant_id=plant_id,
            method=WateringMethod.soak_and_drain,
            key="technique.soak_and_drain",
            amount_min_ml=low,
            amount_max_ml=high,
            amount_is_estimate=False,
            empty_saucer=True,
            text=f"About {low}-{high} ml, soak and drain.",
            notes=(),
        )


@pytest.fixture
def care_advisor(bare_world: EngineWorld) -> StubCareAdvisor:
    stub = StubCareAdvisor()
    bare_world.container.provide(CareAdvisor, cast(Any, stub))
    return stub


async def test_a_pest_alert_stands_beside_check_first_with_technique_and_range(
    bare_world: EngineWorld, care_advisor: StubCareAdvisor
) -> None:
    w = bare_world
    pid = await w.new_plant(sensitivity=AVG, status=PlantStatus.critical)
    quiet = await w.engine.guarded_advice(pid)
    assert quiet.alerts == ()
    care_advisor.pest = PestProtocolView(
        protocol_id=ProtocolId(1),
        plant_id=pid,
        pest_type=PestType.spider_mites,
        started_at=w.clock.now(),
        phase=PestPhase.rounds,
        rounds_total=3,
        rounds_done=1,
        next_due_on=w.today,
        clean_inspections=0,
        key="pest.spider_mites",
        text="Spider mites: treatment round 2 of 3 due today.",
    )
    advice = await w.engine.guarded_advice(pid)
    assert advice.action is DecisionAction.check_first
    assert [(a.kind, a.summary) for a in advice.alerts] == [
        ("pest", "Spider mites: treatment round 2 of 3 due today.")
    ]
    assert advice.technique == "About 400-650 ml, soak and drain."
    assert advice.amount_range_ml == (400, 650)
    assert (await w.engine.evaluation_state(pid)).amount_range_ml == (400, 650)


@pytest.mark.parametrize(
    ("asked", "stored", "clamped"),
    [(100, 200, True), (2000, 975, True), (500, 500, False), (200, 200, False), (975, 975, False)],
)
async def test_the_amount_is_clamped_to_half_to_one_and_a_half_times_the_range(
    bare_world: EngineWorld,
    care_advisor: StubCareAdvisor,
    asked: int,
    stored: int,
    clamped: bool,
) -> None:
    w = bare_world
    pid = await w.new_plant(sensitivity=AVG, status=PlantStatus.critical)
    await read_ago(w, pid, FD, ReadingLevel.dry, 30 * MIN)
    w.advisor.reply = lambda s: proposal(s, action=DecisionAction.water, amount_ml=asked)
    decision = await w.engine.evaluate_now(pid)
    assert decision.action is DecisionAction.water
    assert decision.amount_ml == stored
    assert ("amount_ml" in decision.clamped_fields) is clamped
    assert decision.technique_hint == "About 400-650 ml, soak and drain."

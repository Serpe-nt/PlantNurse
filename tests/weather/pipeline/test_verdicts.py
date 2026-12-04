"""Acceptance 6, 7, 10 and 11: verdicts, scorch, the outlook, and answers without a location."""

from __future__ import annotations

from datetime import timedelta

import pytest

from plantnurse.domain.enums import (
    LightBand,
    LightClass,
    ScorchTrigger,
    StandingRiskKind,
    SunTolerance,
    UnavailableReason,
    Wall,
)
from plantnurse.domain.errors import NotAvailable
from plantnurse.domain.light_weather import WindowFrame
from tests.weather.pipeline.support import Lab, quick_room_frame, utc

SOUTH = WindowFrame(wall=Wall.C, offset_m=0.8, width_m=1.6, height_m=1.2, sill_m=0.9)
NONE, LOW, HIGH = SunTolerance.none, SunTolerance.low, SunTolerance.high


async def ready(lab: Lab) -> tuple[object, object]:
    await lab.location()
    await lab.weather_ready()
    return await lab.room(quick_room_frame(), [SOUTH]), None


def seasonal(s: float, december: float) -> list[float]:
    """Twelve monthly values: the six brightest (April to September) well above survival `s`."""
    return [0.8 * s, 1.0 * s, 1.1 * s, 1.5 * s, 1.7 * s, 1.9 * s, 2.0 * s, 1.8 * s, 1.6 * s,
            1.2 * s, 0.9 * s, december]  # fmt: skip


async def test_winter_dark_does_not_make_a_plant_too_dark_but_a_dark_season_does(lab: Lab) -> None:
    """Acceptance 6: the verdict reads the six brightest months, never the month we are in."""
    room, _ = await ready(lab)
    s = lab.svc.thresholds(LightClass.medium).survival_min
    assert lab.today().month == 12
    bright = await lab.plant(room, 2.0, 1.0, 0.8, since=utc(2026, 11, 1))  # type: ignore[arg-type]
    dim = await lab.plant(room, 2.0, 3.5, 0.8, since=utc(2026, 11, 1))  # type: ignore[arg-type]
    await lab.script_profile(bright.id, seasonal(s, december=0.3 * s))
    await lab.script_profile(dim.id, [0.5 * s] * 6 + [0.45 * s] * 6)

    verdict = await lab.svc.light_verdict(bright.id, LightClass.medium, NONE)
    assert verdict.current_month == 12 and verdict.current_month_dli < s  # December is below
    assert verdict.growing_season_dli > s
    assert verdict.band is not LightBand.too_dark
    assert (
        StandingRiskKind.too_dark
        not in (await lab.svc.light_risk_basis(bright.id, LightClass.medium, NONE)).risks
    )

    dark = await lab.svc.light_verdict(dim.id, LightClass.medium, NONE)
    assert dark.growing_season_dli < s
    assert dark.band is LightBand.too_dark
    basis = await lab.svc.light_risk_basis(dim.id, LightClass.medium, NONE)
    assert StandingRiskKind.too_dark in basis.risks
    assert basis.growing_season_dli == pytest.approx(dark.growing_season_dli)
    assert basis.survival_min == s


async def test_the_verdict_does_not_move_with_the_tolerance_or_the_tilted_plane(lab: Lab) -> None:
    room, _ = await ready(lab)
    s = lab.svc.thresholds(LightClass.medium).survival_min
    plant = await lab.plant(room, 2.0, 1.0, 0.8, since=utc(2026, 11, 1))  # type: ignore[arg-type]
    await lab.script_profile(plant.id, seasonal(s, 0.5 * s))
    seen = {
        t: await lab.svc.light_verdict(plant.id, LightClass.medium, t)
        for t in (NONE, LOW, SunTolerance.medium, HIGH)
    }
    assert len({(v.band, v.growing_season_dli) for v in seen.values()}) == 1
    assert seen[HIGH].scorch_threshold_umol is None and seen[HIGH].current_exceedance_hours is None
    assert seen[NONE].scorch_threshold_umol == 300.0
    assert seen[LOW].scorch_threshold_umol == 500.0
    assert seen[SunTolerance.medium].scorch_threshold_umol == 800.0


async def test_scorch_needs_intensity_and_a_step_change(lab: Lab) -> None:
    """Acceptance 7."""
    room, _ = await ready(lab)
    s = lab.svc.thresholds(LightClass.medium).survival_min
    dli = seasonal(s, s)
    steady = {11: (1.5, 0.0, 0.0)}  # last month already had sun

    async def scorch(plant_id: object, tolerance: SunTolerance = NONE) -> tuple[bool, object]:
        v = await lab.svc.light_verdict(plant_id, LightClass.medium, tolerance)  # type: ignore[arg-type]
        return v.scorch_risk, v.scorch_trigger

    # a move 10 days ago to a spot with more exceedance, 2.0 h/day now
    plant = await lab.plant(room, 2.0, 3.5, 0.8, since=utc(2026, 10, 1))  # type: ignore[arg-type]
    old = (await lab.svc._ctx(plant.id)).geo
    await lab.script_profile(plant.id, dli, exceed={**steady, 12: (0.4, 0.0, 0.0)})
    await lab.move(plant.id, 2.0, 1.0, 0.8, at=lab.clock.now() - timedelta(days=10))
    await lab.script_profile(plant.id, dli, exceed={**steady, 12: (2.0, 0.0, 0.0)})
    assert await scorch(plant.id) == (True, ScorchTrigger.move)
    assert old.hash != (await lab.svc._ctx(plant.id)).geo.hash
    assert (await scorch(plant.id, HIGH))[0] is False  # high is never flagged
    assert (await scorch(plant.id, LOW))[0] is False  # no hour above 500 umol

    # the same exceedance with no move and no spring rise
    still = await lab.plant(room, 1.0, 1.0, 0.8, since=utc(2026, 10, 1))  # type: ignore[arg-type]
    await lab.script_profile(still.id, dli, exceed={**steady, 12: (2.0, 0.0, 0.0)})
    assert await scorch(still.id) == (False, None)

    # a move to a spot with less exceedance, a move too long ago, and too little exceedance
    calm = await lab.plant(room, 3.0, 1.0, 0.8, since=utc(2026, 10, 1))  # type: ignore[arg-type]
    await lab.script_profile(calm.id, dli, exceed={**steady, 12: (3.0, 0.0, 0.0)})
    await lab.move(calm.id, 3.0, 3.0, 0.8, at=lab.clock.now() - timedelta(days=10))
    await lab.script_profile(calm.id, dli, exceed={**steady, 12: (2.0, 0.0, 0.0)})
    assert await scorch(calm.id) == (False, None)

    late = await lab.plant(room, 1.0, 3.0, 0.8, since=utc(2026, 9, 1))  # type: ignore[arg-type]
    await lab.script_profile(late.id, dli, exceed={**steady, 12: (0.4, 0.0, 0.0)})
    await lab.move(late.id, 1.0, 2.0, 0.8, at=lab.clock.now() - timedelta(days=30))
    await lab.script_profile(late.id, dli, exceed={**steady, 12: (2.0, 0.0, 0.0)})
    assert await scorch(late.id) == (False, None)

    weak = await lab.plant(room, 2.5, 2.0, 0.8, since=utc(2026, 10, 1))  # type: ignore[arg-type]
    await lab.script_profile(weak.id, dli, exceed={11: (0.0, 0.0, 0.0), 12: (0.9, 0.0, 0.0)})
    assert await scorch(weak.id) == (False, None)  # a spring rise, but under 1 h/day

    # a spring rise: last month under half an hour a day, this month over an hour
    rising = await lab.plant(room, 0.5, 0.5, 0.8, since=utc(2026, 10, 1))  # type: ignore[arg-type]
    await lab.script_profile(rising.id, dli, exceed={11: (0.2, 0.0, 0.0), 12: (1.4, 0.0, 0.0)})
    assert await scorch(rising.id) == (True, ScorchTrigger.spring_rise)
    basis = await lab.svc.light_risk_basis(rising.id, LightClass.medium, NONE)
    assert StandingRiskKind.scorch_risk in basis.risks
    assert basis.scorch_trigger is ScorchTrigger.spring_rise


async def test_the_outlook_marks_the_spring_rise_and_ignores_the_forecast(lab: Lab) -> None:
    """Acceptance 10: a south-facing plant at 50 degrees north."""
    room, _ = await ready(lab)
    plant = await lab.plant(room, 2.0, 0.8, 0.8, since=utc(2026, 11, 1))  # type: ignore[arg-type]
    outlook = await lab.svc.outlook(plant.id, LightClass.medium, NONE)
    profile = await lab.svc.monthly_profile(plant.id)
    assert [m.month for m in outlook.months] == [12, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]
    assert [m.year for m in outlook.months][:2] == [2026, 2027]
    by_month = {m.month: m for m in profile.months}
    expected = {
        m: by_month[(m - 2) % 12 + 1].exceedance.above_300 < 0.5
        and by_month[m].exceedance.above_300 >= 1.0
        for m in by_month
    }
    assert any(expected.values())  # the fixture has a spring rise to find
    assert {m.month: m.spring_rise_scorch for m in outlook.months} == expected
    for month in outlook.months:
        assert month.dli_level == pytest.approx(by_month[month.month].dli_level)
    high = await lab.svc.outlook(plant.id, LightClass.medium, HIGH)
    assert not any(m.spring_rise_scorch for m in high.months)

    # a changed forecast changes nothing: the outlook is the archive's
    day = lab.today()
    await lab.measured_days(day, day + timedelta(days=3), cloud=0.0)
    assert await lab.svc.outlook(plant.id, LightClass.medium, NONE) == outlook


async def test_without_a_location_every_query_is_not_available(lab: Lab) -> None:
    """Acceptance 11."""
    room = await lab.room(quick_room_frame(), [SOUTH])
    plant = await lab.plant(room, 2.0, 1.0, 0.8, since=utc(2026, 11, 1))
    day = lab.today() - timedelta(days=1)
    calls = {
        "monthly_profile": lab.svc.monthly_profile(plant.id),
        "light_verdict": lab.svc.light_verdict(plant.id, LightClass.medium, NONE),
        "light_risk_basis": lab.svc.light_risk_basis(plant.id, LightClass.medium, NONE),
        "outlook": lab.svc.outlook(plant.id, LightClass.medium, NONE),
        "recent_light": lab.svc.recent_light(plant.id, LightClass.medium, 7),
        "request_heatmap": lab.svc.request_heatmap(room.id),
        "suitable_spots": lab.svc.suitable_spots(room.id, LightClass.medium),
        "compare_spots": lab.svc.compare_spots(plant.id, LightClass.medium),
        "evaluate_spot": lab.svc.evaluate_spot(room.id, 1.0, 1.0, 0.8, 6),
        "sun_path": lab.svc.sun_path(day),
    }
    for name, call in calls.items():
        with pytest.raises(NotAvailable) as err:
            await call
        assert err.value.reason is UnavailableReason.no_location, name
    view = await lab.svc.heatmap(room.id)
    assert view.state == "not_available" and view.reason is UnavailableReason.no_location
    assert (await lab.svc.compute_light(day)).written == ()
    assert await lab.svc.compute_yesterday() == ()

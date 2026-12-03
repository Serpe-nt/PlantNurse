"""Criteria 4, 5, 10-13, 16a: daily light over synthetic and clear-sky days."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from plantnurse.domain.enums import Wall
from plantnurse.light import (
    Plane,
    PlantPosition,
    PlantTable,
    RoomTable,
    build_outdoor_table,
    build_plant_table,
    build_room_table,
    point_irradiance,
)
from plantnurse.light.integration import (
    GeometryInterval,
    HourInput,
    SubstepRadiation,
    daily_light,
    model_key,
    monthly_light,
    substep_light,
    substep_radiation,
)
from plantnurse.light.outdoor import OutdoorPoint

from .._helpers import room, win
from ._data import BERLIN, LOC_50N, LOC_78N, clear_day, clear_sky_hours, hour_ends, utc
from ._synth import fixed_sun, fixed_sun_sub, synth_plant

OPEN_SKY = OutdoorPoint(
    facing_deg=180.0, horizon_deg=(0.0,) * 24, distance_m=0.5, canopy_height_m=1.0
)


def whole(plant: PlantTable, room_table: RoomTable | None = None) -> list[GeometryInterval]:
    return [GeometryInterval(utc(2000, 1, 1), utc(2100, 1, 1), plant, room_table)]


# --- 4: daylight-saving days ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("day", "hours"), [(date(2026, 3, 29), 23), (date(2026, 10, 25), 25), (date(2026, 6, 1), 24)]
)
def test_daylight_saving_days_have_23_or_25_hours(day: date, hours: int) -> None:
    start = utc(day.year, day.month, day.day) - timedelta(days=3) + timedelta(hours=1)
    ends = hour_ends(start, 24 * 7)
    sub = fixed_sun_sub(ends, 180.0, 30.0, 100.0)
    days = daily_light(sub, whole(synth_plant([(0, 180, 30, 1.0)])), BERLIN)
    d = {x.local_date: x for x in days}[day]
    assert d.substeps == 12 * hours and d.complete
    # no gap, no duplicate: consecutive dates, and every sub-step lands on exactly one date
    dates = [x.local_date for x in days]
    assert dates == [dates[0] + timedelta(days=i) for i in range(len(dates))]
    assert sum(x.substeps for x in days) == 12 * len(ends)
    ordinary = next(x for x in days if x.substeps == 288 and x.complete)
    assert d.dli_level == pytest.approx(ordinary.dli_level * hours / 24)  # constant sun and beam


def test_incomplete_edge_days_are_flagged() -> None:
    ends = hour_ends(utc(2026, 6, 1, 6), 48)
    days = daily_light(fixed_sun_sub(ends, 180, 30, 100), whole(synth_plant()), BERLIN)
    assert [d.complete for d in days] == [False, True, False]


# --- 5: sun hours -----------------------------------------------------------------------------


def minutes_of_sun(dni: float, lit_samples: int) -> float:
    el = 30.0
    sub = fixed_sun_sub([utc(2026, 6, 21, 12)], 180.0, el, dni * np.sin(np.radians(el)))
    plant = synth_plant([(s, 180, 30, 1.0) for s in range(lit_samples)], samples=5)
    (d,) = daily_light(sub, whole(plant), "UTC")
    return d.direct_sun_hours * 60.0


def test_sun_hour_threshold_and_sample_share() -> None:
    assert minutes_of_sun(121.0, 5) == pytest.approx(60.0)  # 12 sub-steps of 5 minutes each count
    assert minutes_of_sun(119.0, 5) == 0.0
    assert minutes_of_sun(121.0, 2) == pytest.approx(60.0 * 2 / 5)  # 2 of 5 samples lit: 2 of 5 min
    assert minutes_of_sun(120.0, 5) == pytest.approx(60.0)  # at the threshold counts


# --- 10: weather is never averaged before the tables ------------------------------------------


@pytest.mark.parametrize(("sun_day", "share"), [(1, 0.25), (2, 0.0)])
def test_two_dates_are_averaged_after_the_tables(sun_day: int, share: float) -> None:
    el = 45.0
    ends = [utc(2026, 6, 10, 12), utc(2026, 6, 11, 12)]
    hours = [
        HourInput(e, 600.0 * np.sin(np.radians(el)) if i + 1 == sun_day else 0.0, 0.0, 0.0)
        for i, e in enumerate(ends)
    ]
    sub = substep_radiation(hours, fixed_sun(2, 180.0, el))
    iv = [  # a window passing half the beam on date 1 and none on date 2
        GeometryInterval(
            utc(2026, 6, 10), utc(2026, 6, 11), synth_plant([(0, 180, 45, 0.5)], name="d1"), None
        ),
        GeometryInterval(utc(2026, 6, 11), utc(2026, 6, 12), synth_plant([], name="d2"), None),
    ]
    month = monthly_light(sub, iv, "UTC", require_complete=False)[6]
    full = 2.0 * 600.0 * np.sin(np.radians(el)) * 3600 / 1e6  # one hour of unobstructed beam
    # 600 W/m2 of beam on one date: mean 150 at the plant when the sun is on date 1, else 0
    assert month.dli_level == pytest.approx(share * full, abs=1e-12)
    # averaging the weather first (300) with the mean transmission (0.25) gives 75, a quarter of
    # the beam in both cases: that is what the helper must not do
    averaged_first = 0.5 * 0.25 * full
    assert month.dli_level != pytest.approx(averaged_first, rel=0.05)


# --- 11, 12: outdoors --------------------------------------------------------------------------


def day_totals(location, day: date) -> tuple[float, SubstepRadiation, list[HourInput]]:  # type: ignore[no-untyped-def]
    sub, hours = clear_day(location, day)
    start = datetime(day.year, day.month, day.day, tzinfo=ZoneInfo("UTC"))
    inside = [h for h in hours if start < h.hour_end <= start + timedelta(days=1)]
    energy = sum(2.0 * h.beam_horizontal + 2.35 * h.diffuse_horizontal for h in inside) * 3600 / 1e6
    return energy, sub, inside


def test_open_sky_outdoor_point_recovers_the_photon_energy() -> None:
    day = date(2026, 6, 21)
    energy, sub, _ = day_totals(LOC_50N, day)
    table = build_outdoor_table(OPEN_SKY)
    by_date = {d.local_date: d for d in daily_light(sub, whole(table), "UTC")}
    assert by_date[day].dli_level == pytest.approx(energy, rel=0.01)
    assert by_date[day].complete


def test_polar_night_is_dark_and_finite() -> None:
    day = date(2026, 12, 21)
    sub, _ = clear_day(LOC_78N, day)
    d = {x.local_date: x for x in daily_light(sub, whole(build_outdoor_table(OPEN_SKY)), "UTC")}[
        day
    ]
    assert d.dli_level == 0.0 and d.direct_sun_hours == 0.0 and d.peak_umol == 0.0
    assert d.exceedance == (0.0, 0.0, 0.0)
    assert np.isfinite([d.dli_level, d.dli_tilted, d.beam, d.sky, d.ground, d.reflected]).all()


def test_midnight_sun_has_the_sun_up_in_every_sub_step() -> None:
    day = date(2026, 6, 21)
    sub, _ = clear_day(LOC_78N, day)
    mid = sub.midpoints_ns().reshape(-1)
    start = int(utc(2026, 6, 21).timestamp()) * 10**9
    today = (mid >= start) & (mid < start + 86400 * 10**9)
    assert today.sum() == 288 and (sub.elevation_deg.reshape(-1)[today] > 0).all()
    d = {x.local_date: x for x in daily_light(sub, whole(build_outdoor_table(OPEN_SKY)), "UTC")}[
        day
    ]
    assert np.isfinite(d.dli_level) and d.dli_level > 0.0 and d.complete


# --- 13: a move in the middle of the day ------------------------------------------------------


def test_move_at_noon_switches_geometry_exactly_there() -> None:
    day = date(2026, 6, 21)
    sub, _ = clear_day(LOC_50N, day)
    south = build_outdoor_table(OPEN_SKY)
    east_wall = build_outdoor_table(
        OutdoorPoint(
            facing_deg=90.0,
            horizon_deg=tuple(90.0 if 4 < i < 20 else 0.0 for i in range(24)),
            distance_m=0.5,
            canopy_height_m=1.0,
        )
    )
    assert south.geometry_hash != east_wall.geometry_hash
    noon = datetime(2026, 6, 21, 12, tzinfo=ZoneInfo(BERLIN)).astimezone(ZoneInfo("UTC"))
    lo, hi = utc(2026, 6, 20), utc(2026, 6, 23)
    old = GeometryInterval(lo, noon, south, None)
    new = GeometryInterval(noon, hi, east_wall, None)

    def of(ivs: list[GeometryInterval]):  # type: ignore[no-untyped-def]
        return {d.local_date: d for d in daily_light(sub, ivs, BERLIN)}[day]

    both, before, after = of([old, new]), of([old]), of([new])
    assert both.geometry_hashes == (south.geometry_hash, east_wall.geometry_hash)
    assert before.geometry_hashes == (south.geometry_hash,) and after.geometry_hashes == (
        east_wall.geometry_hash,
    )
    for name in ("dli_level", "dli_tilted", "beam", "sky", "ground", "direct_sun_hours"):
        assert getattr(both, name) == pytest.approx(getattr(before, name) + getattr(after, name))
    assert both.peak_umol == max(before.peak_umol, after.peak_umol)
    assert both.substeps == before.substeps + after.substeps == 288
    assert both.model_key == model_key() and model_key().endswith(".i1")


def test_overlapping_or_backwards_intervals_are_refused() -> None:
    sub = fixed_sun_sub([utc(2026, 6, 21, 12)], 180, 30, 10)
    p = synth_plant()
    with pytest.raises(ValueError, match="overlap"):
        daily_light(sub, [GeometryInterval(utc(2026, 6, 21), utc(2026, 6, 22), p, None)] * 2, "UTC")
    with pytest.raises(ValueError, match="after it starts"):
        daily_light(sub, [GeometryInterval(utc(2026, 6, 22), utc(2026, 6, 21), p, None)], "UTC")


# --- 16a: peak and exceedance are the beam alone ----------------------------------------------


def test_peak_and_exceedance_use_the_beam_alone() -> None:
    n = 1
    ends = [utc(2026, 6, 21, 12)]
    zeros = np.zeros((n, 12))
    one = np.ones((n, 12))
    sub = SubstepRadiation(
        hour_ends=tuple(ends),
        azimuth_deg=180.0 * one,
        elevation_deg=90.0 * one,
        e0n=1361.0 * one,
        dni=125.0 * one,
        dhi=zeros,
        anisotropy=zeros,
        beam_normal_photon=250.0 * one,  # 250 on the level plane at the zenith
        sky_horizontal_photon=60.0 * one,
        ground_radiance_photon=40.0 / np.pi * one,  # x pi x ground factor 1 = 40
    )
    plant = synth_plant([(0, 180, 89, 1.0)], sky=1.0, ground=1.0)
    (d,) = daily_light(sub, whole(plant), "UTC")
    assert d.peak_umol == pytest.approx(250.0, rel=1e-3)
    assert d.exceedance == (0.0, 0.0, 0.0)  # the level plane holds 350, the beam alone 250
    assert d.dli_level == pytest.approx(350.0 * 3600 / 1e6, rel=1e-3)
    assert d.beam == pytest.approx(250.0 * 3600 / 1e6, rel=1e-3)


# --- the vectorised form equals T11's point_irradiance ------------------------------------------


def test_substep_light_equals_point_irradiance() -> None:
    rm = room(
        [win(Wall.C, 1.4, 1.2, 1.4, 0.9, 0.2), win(Wall.B, 1.0, 1.2, 1.4, 0.9, 0.2)], rotation=20.0
    )
    plant = build_plant_table(rm, PlantPosition(2.0, 0.8, 1.0, 0.7))  # five canopy samples
    rt = build_room_table(rm)
    sub, _ = clear_day(LOC_50N, date(2026, 6, 21))
    light = substep_light(sub, whole(plant, rt))
    az, el = sub.azimuth_deg.reshape(-1), sub.elevation_deg.reshape(-1)
    bn, sk = sub.beam_normal_photon.reshape(-1), sub.sky_horizontal_photon.reshape(-1)
    gr = sub.ground_radiance_photon.reshape(-1)
    checked = 0
    for k in range(0, az.size, 3):
        rows = [
            point_irradiance(plant, rt, s, pl, (az[k], el[k]), bn[k], sk[k], gr[k])
            for pl in (Plane.LEVEL, Plane.TILTED)
            for s in range(len(plant.samples))
        ]
        n = len(plant.samples)
        level, tilted = rows[:n], rows[n:]
        assert light.level[k] == pytest.approx(
            np.mean([r.total for r in level]), rel=1e-9, abs=1e-9
        )
        assert light.tilted[k] == pytest.approx(
            np.mean([r.total for r in tilted]), rel=1e-9, abs=1e-9
        )
        assert light.peak_beam[k] == pytest.approx(max(r.direct for r in level), rel=1e-9, abs=1e-9)
        checked += 1
    assert checked > 90 and light.beam.max() > 0


def test_clear_day_totals_are_plausible() -> None:
    day = date(2026, 6, 21)
    hours, sun = clear_sky_hours(LOC_50N, hour_ends(utc(2026, 6, 20, 1), 72))
    d = {
        x.local_date: x
        for x in daily_light(
            substep_radiation(hours, sun), whole(build_outdoor_table(OPEN_SKY)), BERLIN
        )
    }[day]
    assert 40.0 < d.dli_level < 75.0  # an open mid-June day at 50 N, in mol/m2/day
    assert d.dli_level == pytest.approx(d.beam + d.sky + d.ground + d.reflected)

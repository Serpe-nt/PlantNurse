"""Criteria 6-9: a sill at 50 N and 50 S, against a brute-force ray test."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from plantnurse.domain.enums import GlazingPreset, Wall
from plantnurse.light import (
    Location,
    PlantPosition,
    beam_transmittance,
    build_plant_table,
    build_room_table,
    solar_positions,
)
from plantnurse.light.integration import (
    GeometryInterval,
    SubstepRadiation,
    daily_light,
    substep_light,
)

from .._helpers import room, win
from ._data import BERLIN, LOC_50N, LOC_50S, clear_day, utc

# Room 4 x 5 m, rotation 0: wall A faces north, wall C south. The window is 1.2 m wide, 1.4 m tall,
# its sill 0.9 m up; the receiver sits 0.1 m inside, centred, at 1.0 m.
WIN = {"offset": 1.4, "width": 1.2, "height": 1.4, "sill": 0.9}
X0 = 2.0


def sill_case(wall: Wall, reveal: float):  # type: ignore[no-untyped-def]
    rm = room([win(wall, WIN["offset"], WIN["width"], WIN["height"], WIN["sill"], reveal)])
    y = 0.1 if wall is Wall.C else 4.9
    return rm, PlantPosition(X0, y, 1.0, 0.0)


def day_result(location: Location, day: date, wall: Wall, reveal: float):  # type: ignore[no-untyped-def]
    rm, pos = sill_case(wall, reveal)
    plant, rt = build_plant_table(rm, pos), build_room_table(rm)
    sub, _ = clear_day(location, day)
    iv = [GeometryInterval(utc(2000, 1, 1), utc(2100, 1, 1), plant, rt)]
    return {d.local_date: d for d in daily_light(sub, iv, BERLIN)}[day], sub, iv


def test_south_window_gives_long_sun_north_none_and_a_reveal_cuts_it() -> None:
    june, dec = date(2026, 6, 21), date(2026, 12, 21)
    south, _, _ = day_result(LOC_50N, june, Wall.C, 0.0)
    north, _, _ = day_result(LOC_50N, dec, Wall.A, 0.0)
    south_reveal, _, _ = day_result(LOC_50N, june, Wall.C, 0.2)
    assert south.direct_sun_hours > 6.0
    assert north.direct_sun_hours == 0.0 and north.beam == 0.0
    assert south_reveal.direct_sun_hours < south.direct_sun_hours
    assert south.complete


def test_southern_hemisphere_mirrors_the_fixture() -> None:
    north_window, _, _ = day_result(LOC_50S, date(2026, 12, 21), Wall.A, 0.0)
    south_window, _, _ = day_result(LOC_50S, date(2026, 6, 21), Wall.C, 0.0)
    assert north_window.direct_sun_hours > 6.0
    assert south_window.direct_sun_hours == 0.0


# --- the brute-force ray test: wall C, rotation 0, no tables, plain geometry ----------------------


@dataclass(frozen=True)
class Ray:
    x0: float = X0
    y0: float = 0.1
    z0: float = 1.0
    reveal: float = 0.0

    def lit(self, az_deg: float, el_deg: float) -> bool:
        """The ray to the sun leaves through wall C (the plane y = 0, outward normal -y)."""
        a, e = np.radians(az_deg), np.radians(el_deg)
        sx, sy, sz = np.sin(a) * np.cos(e), np.cos(a) * np.cos(e), np.sin(e)  # east, north, up
        if el_deg <= 0.0 or sy >= -1e-9:
            return False
        for depth in (self.y0, self.y0 + self.reveal):  # inner face, then outer face
            t = depth / -sy
            u, z = self.x0 + t * sx, self.z0 + t * sz
            if not (WIN["offset"] <= u <= WIN["offset"] + WIN["width"]):
                return False
            if not (WIN["sill"] <= z <= WIN["sill"] + WIN["height"]):
                return False
        return True


def midpoints(sub: SubstepRadiation) -> list[datetime]:
    return [datetime.fromtimestamp(ns / 1e9, UTC) for ns in sub.midpoints_ns().reshape(-1)]


def brute_minutes(day: date, ray: Ray) -> list[datetime]:
    start = utc(day.year, day.month, day.day) - timedelta(hours=1)
    times = [start + timedelta(minutes=m) for m in range(26 * 60)]
    sp = solar_positions(LOC_50N, times)
    return [
        t
        for t, az, el in zip(times, sp.azimuth_deg, sp.apparent_elevation_deg, strict=True)
        if ray.lit(float(az), float(el))
    ]


@pytest.mark.parametrize("reveal", [0.0, 0.2])
def test_first_and_last_minute_of_sun_match_the_brute_force(reveal: float) -> None:
    day = date(2026, 6, 21)
    _, sub, iv = day_result(LOC_50N, day, Wall.C, reveal)
    light = substep_light(sub, iv)
    brute = brute_minutes(day, Ray(reveal=reveal))
    lit = [
        m for m, v in zip(midpoints(sub), light.visible, strict=True) if v > 0 and m.date() == day
    ]
    assert lit and brute
    step = timedelta(minutes=5)
    assert abs(lit[0] - brute[0]) <= step and abs(lit[-1] - brute[-1]) <= step


def test_table_pipeline_reproduces_a_brute_force_day() -> None:
    day = date(2026, 6, 21)
    reveal = 0.2
    d, sub, iv = day_result(LOC_50N, day, Wall.C, reveal)
    light = substep_light(sub, iv)
    ray = Ray(reveal=reveal)
    az, el = sub.azimuth_deg.reshape(-1), sub.elevation_deg.reshape(-1)
    bn = sub.beam_normal_photon.reshape(-1)
    brute_beam = np.zeros(az.size)
    for k in range(az.size):
        if ray.lit(az[k], el[k]):
            cos_inc = -np.cos(np.radians(az[k])) * np.cos(
                np.radians(el[k])
            )  # to the outward normal
            tau = float(
                beam_transmittance(GlazingPreset.double, 0.75, np.degrees(np.arccos(cos_inc)))
            )
            brute_beam[k] = bn[k] * tau * np.sin(np.radians(el[k]))
    local = np.array([m.astimezone(ZoneInfo(BERLIN)).date() == day for m in midpoints(sub)])
    brute_dli = (
        (brute_beam[local] + light.sky[local] + light.ground[local] + light.reflected[local]).sum()
        * 300
        / 1e6
    )
    assert d.dli_level == pytest.approx(brute_dli, rel=0.03)
    assert d.beam == pytest.approx(brute_beam[local].sum() * 300 / 1e6, rel=0.03)

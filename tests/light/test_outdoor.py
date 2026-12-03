"""Criteria 16 and 17: the outdoor point and the chat-answer mapping."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from plantnurse.domain.enums import Compass8, Railing
from plantnurse.light import (
    OutdoorPoint,
    OutdoorRailing,
    OutdoorSlab,
    Plane,
    build_outdoor_table,
    outdoor_point_from_answers,
    outdoor_visibility,
    point_irradiance,
)
from plantnurse.light.outdoor import building_mask

FREE = OutdoorPoint(facing_deg=0.0, horizon_deg=(0.0,) * 24, distance_m=0.8, canopy_height_m=0.5)


@pytest.mark.parametrize("el", [10.0, 30.0, 60.0])
def test_unobstructed_level_plane_is_beam_plus_sky(el: float) -> None:
    table = build_outdoor_table(FREE)
    bn, sky = 700.0, 90.0
    got = point_irradiance(table, None, 0, Plane.LEVEL, (123.0, el), bn, sky, 0.0)
    assert got.total == pytest.approx(bn * math.sin(math.radians(el)) + sky, rel=0.01)
    assert got.reflected == 0.0


def test_unobstructed_sky_factor_is_one_and_energy_is_conserved() -> None:
    t = build_outdoor_table(FREE)
    assert t.sky[0, 0] == pytest.approx(1.0, rel=2e-3)
    assert t.ground[0, 0] == pytest.approx(0.0, abs=1e-9)
    # a building behind: sky turns into ground, nothing is lost
    walled = build_outdoor_table(replace(FREE, horizon_deg=building_mask(0.0)))
    assert walled.sky[0, 0] < 0.55
    assert walled.sky[0, 0] + walled.ground[0, 0] == pytest.approx(1.0, rel=2e-3)


def test_solid_railing_blocks_low_sun_in_front_and_building_blocks_behind() -> None:
    p = OutdoorPoint(
        facing_deg=0.0,
        horizon_deg=building_mask(0.0),
        distance_m=0.5,
        canopy_height_m=0.5,
        railing=OutdoorRailing(distance_m=1.5, top_above_canopy_m=0.5, transmittance=0.0),
    )
    assert float(outdoor_visibility(p, 0.0, 20.0)) == 0.0  # crosses at 0.36 m < 0.5 m top
    assert float(outdoor_visibility(p, 0.0, 60.0)) == 1.0  # crosses at 1.7 m: over the top
    assert float(outdoor_visibility(p, 180.0, 45.0)) == 0.0  # behind the building
    glass = replace(p, railing=OutdoorRailing(1.5, 0.5, 0.8))
    assert float(outdoor_visibility(glass, 0.0, 20.0)) == pytest.approx(0.8)
    t = build_outdoor_table(p)
    assert t.direct[0, 0, 20] == 0 and t.direct[0, 0, 60] == 1


def test_slab_shades_high_sun_near_the_wall() -> None:
    p = replace(FREE, horizon_deg=building_mask(0.0), slab=OutdoorSlab(2.0, 1.5))
    assert float(outdoor_visibility(p, 0.0, 80.0)) == 0.0  # straight up: under the slab
    assert float(outdoor_visibility(p, 0.0, 25.0)) == 1.0  # low enough to reach past its edge


def _mask(facing: float) -> tuple[float, ...]:
    return tuple(
        90.0 if abs((15.0 * i - facing + 180.0) % 360.0 - 180.0) > 90.0 else 0.0 for i in range(24)
    )


def test_answer_mapping_sw_slab_glass() -> None:
    got = outdoor_point_from_answers(Compass8.sw, True, Railing.glass)
    assert got == OutdoorPoint(
        facing_deg=225.0,
        horizon_deg=_mask(225.0),
        distance_m=0.8,
        canopy_height_m=0.5,
        slab=OutdoorSlab(height_above_canopy_m=2.0, depth_m=1.5),
        railing=OutdoorRailing(distance_m=1.5, top_above_canopy_m=0.5, transmittance=0.8),
    )
    assert got.horizon_deg.count(90.0) == 11  # sectors strictly more than 90 degrees away


def test_answer_mapping_north_bare_and_other_railings() -> None:
    got = outdoor_point_from_answers(Compass8.n, False, Railing.none)
    assert got == OutdoorPoint(0.0, _mask(0.0), 0.8, 0.5, None, None)
    assert outdoor_point_from_answers(Compass8.e, False, Railing.solid).railing == OutdoorRailing(
        1.5, 0.5, 0.0
    )
    assert outdoor_point_from_answers(Compass8.e, False, Railing.open).railing == OutdoorRailing(
        1.5, 0.5, 0.75
    )


def test_override_replaces_only_that_field() -> None:
    base = outdoor_point_from_answers(Compass8.sw, True, Railing.glass)
    got = outdoor_point_from_answers(Compass8.sw, True, Railing.glass, distance_m=1.1)
    assert got == replace(base, distance_m=1.1)
    none = outdoor_point_from_answers(Compass8.sw, True, Railing.glass, slab=None)
    assert none == replace(base, slab=None)
    with pytest.raises(TypeError):
        outdoor_point_from_answers(Compass8.sw, True, Railing.glass, colour="red")

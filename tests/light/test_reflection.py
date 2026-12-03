"""Criterion 15: the room-wide reflected term."""

from __future__ import annotations

import pytest

from plantnurse.domain.enums import Wall, WallReflectance
from plantnurse.light import (
    Plane,
    PlantPosition,
    PlantTable,
    PointIrradiance,
    Room,
    build_plant_table,
    build_room_table,
    point_irradiance,
)

from ._helpers import room, win

SUN = (180.0, 40.0)  # a south sun
BN, SKY, GROUND = 800.0, 120.0, 25.0


def _south_room(walls: WallReflectance = WallReflectance.medium, with_window: bool = True) -> Room:
    windows = [win(Wall.C, offset=1.0, width=1.2, height=1.4, sill=0.85)] if with_window else []
    return room(windows, walls=walls)


def _blind_spot(rm: Room) -> PlantTable:
    # on the window's own wall line, beside the opening: the window is seen edge-on
    return build_plant_table(rm, PlantPosition(0.3, 0.0, 1.0, 0.2))


def _eval(rm: Room) -> PointIrradiance:
    return point_irradiance(
        _blind_spot(rm), build_room_table(rm), 0, Plane.LEVEL, SUN, BN, SKY, GROUND
    )


def test_spot_without_view_still_gets_reflected_light_equal_to_split_flux() -> None:
    rm = _south_room()
    got = _eval(rm)
    assert got.direct == 0.0 and got.sky == 0.0 and got.ground == 0.0
    assert got.reflected > 0.0
    import math

    t = build_room_table(rm)
    i, j = int(SUN[0]), int(SUN[1])
    phi_b = BN * float(t.beam_area[i, j])
    phi_s = SKY * t.sky_area
    phi_g = math.pi * GROUND * t.ground_area
    f = t.flux
    expect = (phi_b * f.r_fw + phi_s * f.r_fw + phi_g * f.r_cw) / (f.surface_m2 * (1 - f.r_mean))
    assert phi_b > 0
    assert got.reflected == pytest.approx(expect, abs=1e-6)


def test_no_window_no_reflected_light() -> None:
    assert _eval(_south_room(with_window=False)).total == 0.0


def test_lighter_walls_reflect_more_and_it_is_the_same_on_both_planes() -> None:
    dark = _eval(_south_room(WallReflectance.dark)).reflected
    light = _eval(_south_room(WallReflectance.light)).reflected
    assert light > dark > 0
    rm = _south_room()
    plant, table = build_plant_table(rm, PlantPosition(2.0, 3.0, 0.8, 0.7)), build_room_table(rm)
    a = point_irradiance(plant, table, 0, Plane.LEVEL, SUN, BN, SKY, GROUND).reflected
    b = point_irradiance(plant, table, 3, Plane.TILTED, SUN, BN, SKY, GROUND).reflected
    assert a == pytest.approx(b, rel=1e-12)


def test_absorbed_flux_never_exceeds_flux_entering() -> None:
    """Steady state: what the surfaces absorb, E x S x (1 - mean reflectance), is at most what came in."""
    import math

    rm = _south_room(WallReflectance.light)
    t, got = build_room_table(rm), _eval(rm)
    entering = (
        BN * float(t.beam_area[180, 40]) + SKY * t.sky_area + math.pi * GROUND * t.ground_area
    )
    assert 0 < got.reflected * t.flux.surface_m2 * (1 - t.flux.r_mean) <= entering
    assert 0 < t.flux.r_mean < 1 and 0 < t.flux.r_fw < 1 and 0 < t.flux.r_cw < 1

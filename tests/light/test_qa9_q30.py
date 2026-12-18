"""QA round 9, batch Q30: model key bump after the canopy rounding fix, and overflow-safe mm."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from plantnurse.domain.enums import Wall
from plantnurse.light import OutdoorPoint, Plane, build_outdoor_table, point_irradiance
from plantnurse.light import constants as C
from plantnurse.light.frame import PlantPosition, Window, make_room
from plantnurse.light.keys import plant_hash, to_mm
from plantnurse.light.outdoor import building_mask, outdoor_hash
from plantnurse.light.tables import build_plant_table, canopy_samples


def test_model_key_is_not_the_one_1_0_0_stored_tables_under() -> None:
    # 1.1.0 changed the canopy sample rule; tables 1.0.0 saved under "m1.c1" must be rebuilt.
    assert C.model_key() != "m1.c1"


def test_to_mm_keeps_the_contract_rounding_for_ordinary_values() -> None:
    assert to_mm(0.2996) == 300
    assert to_mm(0.0005) == 0 and to_mm(0.0015) == 2  # half to even on the float product
    assert to_mm(2.5) == 2500


@pytest.mark.parametrize("width", [1e306, 1.7e308])
def test_huge_finite_canopy_width_builds_a_table_and_a_hash(width: float) -> None:
    room = make_room(3.0, 3.0, 2.5, 0.0, [])
    position = PlantPosition(x_m=1.0, y_m=1.0, canopy_height_m=0.5, canopy_width_m=width)
    table = build_plant_table(room, position)
    assert len(table.samples) == 5
    assert table.geometry_hash == plant_hash(room, position)
    assert (table.samples[:, 0] >= 0).all() and (table.samples[:, 0] <= room.width_m).all()


def test_huge_canopy_width_with_a_window_and_its_hash_is_stable() -> None:
    win = Window(wall=Wall.A, offset_m=0.5, width_m=1.0, height_m=1.2, sill_m=0.8)
    room = make_room(3.0, 3.0, 2.5, 0.0, [win])
    position = PlantPosition(x_m=1.0, y_m=1.0, canopy_height_m=0.5, canopy_width_m=1e306)
    assert len(canopy_samples(room, position, 0)) == 5
    assert plant_hash(room, position) == plant_hash(room, replace(position))
    assert plant_hash(room, position) != plant_hash(room, replace(position, canopy_width_m=1e305))


def test_non_finite_width_still_fails_loudly() -> None:
    with pytest.raises(OverflowError):
        to_mm(math.inf)


def test_outdoor_hash_survives_a_huge_distance() -> None:
    point = OutdoorPoint(0.0, (0.0,) * 24, distance_m=1e306, canopy_height_m=0.5)
    assert len(outdoor_hash(point)) == 64


def test_level_plane_gets_no_ground_light_from_below_the_horizon() -> None:
    # Closed form: a horizontal upward plane has ground view factor (1 - cos 0) / 2 = 0 over flat
    # ground, so only an obstruction above the horizon (the facade) reflects ground light onto it.
    # QA9 M059 asked for the lower hemisphere to count; that is a downward-facing plane's view.
    free = OutdoorPoint(0.0, (0.0,) * 24, 0.8, 0.5)
    got = point_irradiance(build_outdoor_table(free), None, 0, Plane.LEVEL, (123, 30), 0, 0, 100)
    assert got.ground == pytest.approx(0.0, abs=1e-6)
    walled = build_outdoor_table(replace(free, horizon_deg=building_mask(0.0)))
    assert walled.sky[0, 0] + walled.ground[0, 0] == pytest.approx(1.0, rel=2e-3)

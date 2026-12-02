"""Presets and the obstruction profile."""

from __future__ import annotations

import pytest

from plantnurse.domain.enums import (
    Compass8,
    ObstructionPreset,
    RoomSizePreset,
    SpotDistance,
    Wall,
    WindowSizePreset,
)
from plantnurse.domain.presets import (
    COMPASS8_AZIMUTH,
    GLAZING_TRANSMITTANCE,
    ROOM_SIZES,
    SPOT_DISTANCE_M,
    WINDOW_SIZES,
    obstruction_profile,
)


def test_tables_hold_the_contract_values() -> None:
    assert tuple(ROOM_SIZES[RoomSizePreset.large]) == (5.0, 6.0, 2.6)
    assert tuple(WINDOW_SIZES[WindowSizePreset.balcony_door]) == (0.9, 2.1, 0.0)
    assert SPOT_DISTANCE_M[SpotDistance.over_3m] == 3.5
    assert COMPASS8_AZIMUTH[Compass8.nw] == 315.0
    assert len(GLAZING_TRANSMITTANCE) == 5


def test_open_sky_is_all_zeros() -> None:
    assert obstruction_profile(ObstructionPreset.open_sky, 123.0, Wall.B) == (0.0,) * 24


def test_facing_north_blocks_the_northern_half() -> None:
    profile = obstruction_profile(ObstructionPreset.partly_blocked, 0.0, Wall.A)
    assert len(profile) == 24
    blocked = [i for i, v in enumerate(profile) if v]
    # sector centres within 90 degrees of north, the boundary sectors (90 and 270) included
    assert blocked == [*range(0, 7), *range(18, 24)]
    assert set(profile) == {0.0, 20.0}


def test_wall_and_rotation_set_the_outward_azimuth() -> None:
    # wall C of an unrotated room faces south: sectors 6..18 (centres 90..270)
    south = obstruction_profile(ObstructionPreset.heavily_blocked, 0.0, Wall.C)
    assert [i for i, v in enumerate(south) if v] == list(range(6, 19))
    # wall A of a room turned 180 degrees faces south as well
    assert obstruction_profile(ObstructionPreset.heavily_blocked, 180.0, Wall.A) == south
    # B of a room turned 90 degrees faces south
    assert obstruction_profile(ObstructionPreset.heavily_blocked, 90.0, Wall.B) == south
    assert set(south) == {0.0, 40.0}


@pytest.mark.parametrize("rotation", [0.0, 7.4, 90.0, 200.5, 359.9])
@pytest.mark.parametrize("wall", list(Wall))
def test_a_preset_always_fills_about_half_the_sky(rotation: float, wall: Wall) -> None:
    filled = sum(
        1 for v in obstruction_profile(ObstructionPreset.partly_blocked, rotation, wall) if v
    )
    assert filled in (12, 13)

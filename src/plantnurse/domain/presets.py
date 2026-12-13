"""Presets (domain.md section 5). Every number is a starting value."""

from __future__ import annotations

from types import MappingProxyType
from typing import NamedTuple

from plantnurse.domain.enums import (
    Compass8,
    GlazingPreset,
    HeightPreset,
    ObstructionPreset,
    PotSize,
    Railing,
    RoomSizePreset,
    SpotDistance,
    Wall,
    WallReflectance,
    WindowSizePreset,
)


class RoomSize(NamedTuple):
    width_m: float
    depth_m: float
    height_m: float


class WindowSize(NamedTuple):
    width_m: float
    height_m: float
    sill_m: float


ROOM_SIZES = MappingProxyType(
    {
        RoomSizePreset.small: RoomSize(3.0, 3.0, 2.6),
        RoomSizePreset.medium: RoomSize(4.0, 4.0, 2.6),
        RoomSizePreset.large: RoomSize(5.0, 6.0, 2.6),
    }
)
WINDOW_SIZES = MappingProxyType(
    {
        WindowSizePreset.small: WindowSize(0.8, 1.0, 0.9),
        WindowSizePreset.medium: WindowSize(1.2, 1.4, 0.85),
        WindowSizePreset.large: WindowSize(1.8, 1.5, 0.8),
        WindowSizePreset.balcony_door: WindowSize(0.9, 2.1, 0.0),
    }
)
# Elevation (degrees) over the 180 degrees in front of the window, centred on its outward normal.
OBSTRUCTION_ELEVATION_DEG = MappingProxyType(
    {
        ObstructionPreset.open_sky: 0.0,
        ObstructionPreset.partly_blocked: 20.0,
        ObstructionPreset.heavily_blocked: 40.0,
    }
)
OBSTRUCTION_SECTORS = 24  # sectors of 15 degrees, sector i centred on azimuth 15 * i
WALL_OUTWARD_OFFSET_DEG = MappingProxyType(
    {Wall.A: 0.0, Wall.B: 90.0, Wall.C: 180.0, Wall.D: 270.0}
)

# Canopy height above the floor; `sill` is the nearest window's sill plus SILL_PRESET_ABOVE_SILL_M.
HEIGHT_PRESET_M = MappingProxyType(
    {HeightPreset.floor: 0.4, HeightPreset.table: 0.9, HeightPreset.shelf: 1.2}
)
SILL_PRESET_ABOVE_SILL_M = 0.2
# Stand surface above the floor, used when the plant's height is known (owner decision 2026-12-13);
# `sill` is the nearest window's sill itself (SILL_PRESET_NO_WINDOW_SILL_M with no window).
STAND_SURFACE_M = MappingProxyType(
    {HeightPreset.floor: 0.0, HeightPreset.table: 0.75, HeightPreset.shelf: 1.0}
)
DEFAULT_POT_HEIGHT_CM = 15.0  # pot height when neither pot dimension nor pot size is known
SILL_PRESET_NO_WINDOW_SILL_M = 0.9  # the sill assumed when the room has no window
DEFAULT_CANOPY_HEIGHT_M = 0.8  # when nobody entered one: HeightSource.default, an estimate
DEFAULT_CANOPY_WIDTH_M = 0.3  # when unknown: an estimate

# Distance of the canopy centre from the window's wall; clamped to stay 0.1 m inside the floor.
SPOT_DISTANCE_M = MappingProxyType(
    {
        SpotDistance.sill: 0.15,
        SpotDistance.under_1m: 0.5,
        SpotDistance.between_1_2m: 1.5,
        SpotDistance.between_2_3m: 2.5,
        SpotDistance.over_3m: 3.5,
    }
)
SPOT_FLOOR_MARGIN_M = 0.1
SPOT_SIDE_EXTRA_M = 0.3  # left and right sit half the window width plus this from its centre

POT_DIAMETER_CM = MappingProxyType(
    {PotSize.small: 10.0, PotSize.medium: 15.0, PotSize.large: 22.0, PotSize.extra_large: 30.0}
)
GLAZING_TRANSMITTANCE = MappingProxyType(  # normal incidence
    {
        GlazingPreset.single: 0.88,
        GlazingPreset.double: 0.78,
        GlazingPreset.low_e_double: 0.70,
        GlazingPreset.triple: 0.62,
        GlazingPreset.unglazed: 1.0,
    }
)
WALL_REFLECTANCE = MappingProxyType(
    {WallReflectance.light: 0.6, WallReflectance.medium: 0.4, WallReflectance.dark: 0.2}
)
RAILING_TRANSMITTANCE = MappingProxyType(
    {Railing.none: 1.0, Railing.solid: 0.0, Railing.glass: 0.8, Railing.open: 0.75}
)
COMPASS8_AZIMUTH = MappingProxyType(
    {
        Compass8.n: 0.0,
        Compass8.ne: 45.0,
        Compass8.e: 90.0,
        Compass8.se: 135.0,
        Compass8.s: 180.0,
        Compass8.sw: 225.0,
        Compass8.w: 270.0,
        Compass8.nw: 315.0,
    }
)

# Window defaults
WINDOW_REVEAL_DEPTH_M = 0.2
WINDOW_GLAZING = GlazingPreset.double
WINDOW_GLAZED_FRACTION = 0.75
WINDOW_OPENS_FOR_AIRING = False
WINDOW_OBSTRUCTION = ObstructionPreset.open_sky  # and no overhang

# Outdoor defaults (an outdoor room)
OUTDOOR_SLAB_HEIGHT_M = 2.5
OUTDOOR_SLAB_DEPTH_M = 1.5
OUTDOOR_RAILING_HEIGHT_M = 1.0
OUTDOOR_RAILING_DISTANCE_M = 1.5  # from the facade
OUTDOOR_FIRST_PLACEMENT_Y_M = 0.8  # from the facade; x is half the room width
OUTDOOR_FIRST_PLACEMENT_CANOPY_M = 0.5
QUICK_OUTDOOR_SIZE = RoomSize(4.0, 6.0, 3.0)  # width along the facade, depth, height


def obstruction_profile(
    preset: ObstructionPreset, room_rotation_deg: float, wall: Wall
) -> tuple[float, ...]:
    """24 sector elevations (absolute compass azimuths): the preset's elevation for sectors whose
    centre lies at most 90 degrees from the window's outward azimuth, 0 elsewhere."""
    outward = (room_rotation_deg + WALL_OUTWARD_OFFSET_DEG[wall]) % 360.0
    elevation = OBSTRUCTION_ELEVATION_DEG[preset]
    sectors = []
    for i in range(OBSTRUCTION_SECTORS):
        gap = abs((15.0 * i - outward + 180.0) % 360.0 - 180.0)
        sectors.append(elevation if gap <= 90.0 + 1e-9 else 0.0)
    return tuple(sectors)

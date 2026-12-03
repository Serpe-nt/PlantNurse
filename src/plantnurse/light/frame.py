"""Room frame and plain geometry data. The frame helpers themselves live in
`plantnurse.domain.light_weather` (contract 2.12); this module re-uses them and adds the
numpy forms, the window and room data classes and the fit validation."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import ArrayLike, NDArray

from plantnurse.domain.enums import GlazingPreset, RoomKind, Wall, WallReflectance
from plantnurse.domain.light_weather import (
    RoomFrame,
    WindowFrame,
    enu_to_room,
    outward_normal,
    room_to_enu,
    sun_vector_room,
    validate_position,
    validate_room_geometry,
    vector_azimuth,
    wall_azimuth,
    wall_length,
    window_span,
)
from plantnurse.domain.services import WindowSpec
from plantnurse.light import constants as C

__all__ = [
    "Overhang",
    "PlantPosition",
    "Room",
    "Window",
    "compass_azimuth",
    "enu_to_room",
    "make_room",
    "obstruction_at",
    "outward_normal",
    "room_to_enu",
    "sun_vector",
    "sun_vector_room",
    "validate_position",
    "vector_azimuth",
    "wall_azimuth",
    "wall_length",
    "window_from_spec",
    "window_span",
]

Arr = NDArray[np.float64]
NO_OBSTRUCTION: tuple[float, ...] = (0.0,) * 24


@dataclass(frozen=True)
class Overhang:
    """Horizontal slab `height_m` above the floor reaching `depth_m` out from the wall line."""

    depth_m: float
    height_m: float


@dataclass(frozen=True)
class Window:
    wall: Wall
    offset_m: float
    width_m: float
    height_m: float
    sill_m: float
    reveal_m: float = C.REVEAL_DEPTH_DEFAULT_M
    glazing: GlazingPreset = GlazingPreset.double
    glazed_fraction: float = C.GLAZED_FRACTION_DEFAULT
    obstruction_deg: tuple[float, ...] = NO_OBSTRUCTION  # 24 sectors of 15 degrees, compass
    overhang: Overhang | None = None

    @property
    def area(self) -> float:
        return self.width_m * self.height_m

    @property
    def normal(self) -> tuple[float, float]:
        return outward_normal(self.wall)

    @property
    def along(self) -> tuple[float, float]:
        """Unit vector along the wall in the direction of increasing offset (room x or y)."""
        return (1.0, 0.0) if self.wall in (Wall.A, Wall.C) else (0.0, 1.0)

    @property
    def u_range(self) -> tuple[float, float]:
        return self.offset_m, self.offset_m + self.width_m

    @property
    def z_range(self) -> tuple[float, float]:
        return self.sill_m, self.sill_m + self.height_m


@dataclass(frozen=True)
class Room:
    width_m: float
    depth_m: float
    height_m: float
    rotation_deg: float
    wall_reflectance: float
    windows: tuple[Window, ...] = field(default=())

    @property
    def frame(self) -> RoomFrame:
        return RoomFrame(
            width_m=self.width_m,
            depth_m=self.depth_m,
            height_m=self.height_m,
            rotation_deg=self.rotation_deg,
        )


@dataclass(frozen=True)
class PlantPosition:
    x_m: float
    y_m: float
    canopy_height_m: float
    canopy_width_m: float


def _frame_of(window: Window) -> WindowFrame:
    return WindowFrame(
        wall=window.wall,
        offset_m=window.offset_m,
        width_m=window.width_m,
        height_m=window.height_m,
        sill_m=window.sill_m,
        reveal_depth_m=window.reveal_m,
    )


def make_room(
    width_m: float,
    depth_m: float,
    height_m: float,
    rotation_deg: float,
    windows: Sequence[Window] = (),
    wall_reflectance: WallReflectance | float = WallReflectance.medium,
) -> Room:
    """Validate (contract 2.11, raises ValidationFailed) and build a room.

    Windows are sorted into a canonical order so the tables do not depend on input order."""
    frame = RoomFrame(
        width_m=width_m, depth_m=depth_m, height_m=height_m, rotation_deg=rotation_deg
    )
    validate_room_geometry(frame, RoomKind.indoor, [_frame_of(w) for w in windows])
    for w in windows:
        if len(w.obstruction_deg) != 24:
            raise ValueError("obstruction profile needs 24 sectors")
    rho = (
        C.WALL_REFLECTANCE[wall_reflectance.value]
        if isinstance(wall_reflectance, WallReflectance)
        else float(wall_reflectance)
    )
    ordered = tuple(sorted(windows, key=_window_sort_key))
    return Room(width_m, depth_m, height_m, rotation_deg, rho, ordered)


def _window_sort_key(w: Window) -> tuple[object, ...]:
    """Total order over every field that enters the hash: geometry (rounded as the hash rounds
    it) first, then the glass and the obstruction, then the raw values as the last tie-break."""
    over = (w.overhang.depth_m, w.overhang.height_m) if w.overhang else (-1.0, -1.0)
    rounded = tuple(
        round(v * 1000) for v in (w.offset_m, w.width_m, w.sill_m, w.height_m, w.reveal_m)
    )
    return (
        w.wall.value,
        rounded,
        round(over[0] * 1000),
        round(over[1] * 1000),
        w.glazing.value,
        round(w.glazed_fraction * 1000),
        tuple(round(e * 100) for e in w.obstruction_deg),
        (
            w.offset_m,
            w.width_m,
            w.sill_m,
            w.height_m,
            w.reveal_m,
            w.glazed_fraction,
            w.obstruction_deg,
            over,
        ),
    )


def window_from_spec(spec: WindowSpec) -> Window:
    """Plain window from the Inventory DTO (`services.md`)."""
    over = spec.overhang
    return Window(
        wall=spec.wall,
        offset_m=spec.offset_m,
        width_m=spec.width_m,
        height_m=spec.height_m,
        sill_m=spec.sill_m,
        reveal_m=spec.reveal_depth_m,
        glazing=spec.glazing,
        glazed_fraction=spec.glazed_fraction,
        obstruction_deg=tuple(spec.obstruction.elevations_deg),
        overhang=Overhang(over.depth_m, over.height_m) if over else None,
    )


# --- numpy forms of the contract formulas ------------------------------------------------------


def sun_vector(azimuth_deg: ArrayLike, elevation_deg: ArrayLike, rotation_deg: float) -> Arr:
    """Room-frame unit sun vectors, last axis (x, y, z) (contract 2.5)."""
    a = np.radians(np.asarray(azimuth_deg, dtype=float) - rotation_deg)
    e = np.radians(np.asarray(elevation_deg, dtype=float))
    a, e = np.broadcast_arrays(a, e)
    return np.stack([np.sin(a) * np.cos(e), np.cos(a) * np.cos(e), np.sin(e)], axis=-1)


def compass_azimuth(rotation_deg: float, vx: ArrayLike, vy: ArrayLike) -> Arr:
    """Compass azimuth of room-frame horizontal vectors (contract 2.4)."""
    return np.asarray(
        (rotation_deg + np.degrees(np.arctan2(np.asarray(vx, float), np.asarray(vy, float))))
        % 360.0
    )


def obstruction_at(elevations_deg: Sequence[float], azimuth_deg: ArrayLike) -> Arr:
    """Obstruction elevation of the 15 degree sector holding each compass azimuth."""
    sector = (
        np.floor(((np.asarray(azimuth_deg, dtype=float) + 7.5) % 360.0) / 15.0).astype(int) % 24
    )
    return np.asarray(np.asarray(elevations_deg, dtype=float)[sector])

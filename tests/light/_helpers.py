"""Small builders shared by the light tests."""

from __future__ import annotations

from collections.abc import Sequence

from plantnurse.domain.enums import GlazingPreset, Wall, WallReflectance
from plantnurse.light import Overhang, Room, Window, make_room


def win(
    wall: Wall = Wall.A,
    offset: float = 1.0,
    width: float = 1.0,
    height: float = 1.0,
    sill: float = 1.0,
    reveal: float = 0.2,
    glazing: GlazingPreset = GlazingPreset.double,
    glazed_fraction: float = 0.75,
    obstruction: float = 0.0,
    overhang: Overhang | None = None,
) -> Window:
    return Window(
        wall=wall,
        offset_m=offset,
        width_m=width,
        height_m=height,
        sill_m=sill,
        reveal_m=reveal,
        glazing=glazing,
        glazed_fraction=glazed_fraction,
        obstruction_deg=(obstruction,) * 24,
        overhang=overhang,
    )


def clear_win(
    wall: Wall = Wall.A,
    offset: float = 1.0,
    width: float = 1.0,
    height: float = 1.0,
    sill: float = 1.0,
    reveal: float = 0.2,
) -> Window:
    """Unglazed, unobstructed window: transmittance 1 everywhere."""
    return win(wall, offset, width, height, sill, reveal, GlazingPreset.unglazed, 1.0)


def room(
    windows: Sequence[Window] = (),
    width: float = 4.0,
    depth: float = 5.0,
    height: float = 2.6,
    rotation: float = 0.0,
    walls: WallReflectance | float = WallReflectance.medium,
) -> Room:
    return make_room(width, depth, height, rotation, windows, walls)

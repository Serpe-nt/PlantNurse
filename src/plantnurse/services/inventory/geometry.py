"""Room geometry rules, spot positions and the plant geometry hash (services.md Inventory rules 1, 5)."""

from __future__ import annotations

import math
from collections.abc import Collection
from typing import Protocol

from plantnurse.domain.canonical import content_hash
from plantnurse.domain.enums import (
    HeightPreset,
    HeightSource,
    PotSize,
    RoomKind,
    SpotDistance,
    SpotSide,
)
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import WindowId
from plantnurse.domain.light_weather import (
    RoomFrame,
    WindowFrame,
    right_when_facing,
    validate_room_geometry,
    window_span,
)
from plantnurse.domain.presets import (
    DEFAULT_POT_HEIGHT_CM,
    HEIGHT_PRESET_M,
    POT_DIAMETER_CM,
    SILL_PRESET_ABOVE_SILL_M,
    SILL_PRESET_NO_WINDOW_SILL_M,
    SPOT_DISTANCE_M,
    SPOT_FLOOR_MARGIN_M,
    SPOT_SIDE_EXTRA_M,
    STAND_SURFACE_M,
)
from plantnurse.domain.services import Placement, Room, RoomGeometry, Window, WindowInput


class PlantSizes(Protocol):
    plant_height_cm: float | None
    pot_height_cm: float | None
    pot_diameter_cm: float | None
    pot_size: PotSize


def frame_of(room: Room | RoomGeometry) -> RoomFrame:
    return RoomFrame(
        width_m=room.width_m,
        depth_m=room.depth_m,
        height_m=room.height_m,
        rotation_deg=room.rotation_deg,
    )


def window_frame(w: WindowInput | Window) -> WindowFrame:
    return WindowFrame(
        wall=w.wall,
        offset_m=w.offset_m,
        width_m=w.width_m,
        height_m=w.height_m,
        sill_m=w.sill_m,
        reveal_depth_m=w.reveal_depth_m,
    )


def check_geometry(g: RoomGeometry, known_windows: Collection[WindowId]) -> None:
    """The fit rule first (light-weather.md section 2.11), then the fields it leaves to Inventory."""
    validate_room_geometry(frame_of(g), g.kind, [window_frame(w) for w in g.windows])
    if g.kind is RoomKind.outdoor and g.outdoor is None:
        raise ValidationFailed("outdoor", "required")
    if g.kind is RoomKind.indoor and g.outdoor is not None:
        raise ValidationFailed("outdoor", "not_allowed")
    for i, w in enumerate(g.windows):
        if not 0 < w.glazed_fraction <= 1:
            raise ValidationFailed(f"windows[{i}].glazed_fraction", "out_of_range")
        elevations = w.obstruction.elevations_deg
        if len(elevations) != 24:
            raise ValidationFailed(f"windows[{i}].obstruction", "wrong_length")
        if any(not 0 <= e <= 90 for e in elevations):
            raise ValidationFailed(f"windows[{i}].obstruction", "out_of_range")
        if w.overhang is not None:
            if w.overhang.depth_m <= 0:
                raise ValidationFailed(f"windows[{i}].overhang.depth_m", "out_of_range")
            if not 0 < w.overhang.height_m <= g.height_m:
                raise ValidationFailed(f"windows[{i}].overhang.height_m", "out_of_range")
    if g.outdoor is not None:
        for name in ("slab_height_m", "slab_depth_m", "railing_height_m", "railing_distance_m"):
            if getattr(g.outdoor, name) <= 0:
                raise ValidationFailed(f"outdoor.{name}", "out_of_range")
    seen: set[WindowId] = set()
    for i, w in enumerate(g.windows):
        if w.id is not None and w.id not in known_windows:
            raise ValidationFailed(f"windows[{i}].id", "unknown_window")
        if w.id is not None and w.id in seen:  # each id names one window (web-api 10.8 rule 3)
            raise ValidationFailed(f"windows[{i}].id", "duplicate_window")
        if w.id is not None:
            seen.add(w.id)


def spot_position(
    room: Room, window: Window, distance: SpotDistance, side: SpotSide
) -> tuple[float, float]:
    """Canopy centre for a window preset: along the inward normal by the distance, sideways by the
    side (right is right_when_facing the window), kept 0.1 m inside the floor."""
    span = window_span(frame_of(room), window_frame(window))
    mid_x = (span.start[0] + span.end[0]) / 2
    mid_y = (span.start[1] + span.end[1]) / 2
    nx, ny = span.outward_normal
    rx, ry = right_when_facing(window.wall)
    lateral = {SpotSide.left: -1.0, SpotSide.centre: 0.0, SpotSide.right: 1.0}[side] * (
        window.width_m / 2 + SPOT_SIDE_EXTRA_M
    )
    d = SPOT_DISTANCE_M[distance]
    m = SPOT_FLOOR_MARGIN_M
    x = min(max(mid_x - nx * d + rx * lateral, m), room.width_m - m)
    y = min(max(mid_y - ny * d + ry * lateral, m), room.depth_m - m)
    return round(x, 3), round(y, 3)


def distance_to_window(room: Room, window: Window, x: float, y: float) -> float:
    """Horizontal distance from a point to the nearest point of the opening."""
    span = window_span(frame_of(room), window_frame(window))
    ax, ay = span.start
    bx, by = span.end
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / length2))
    return float(((x - ax - t * dx) ** 2 + (y - ay - t * dy) ** 2) ** 0.5)


def preset_height(
    room: Room,
    preset: HeightPreset,
    exact_m: float | None,
    *,
    field: str,
    window: Window | None = None,
    position: tuple[float, float] | None = None,
) -> float:
    """Canopy height in metres for a preset. `sill` is the sill of the window the plant stands at
    (the nearest one when only the position is known, else the lowest) plus 0.2 m."""
    if preset is HeightPreset.exact:
        if exact_m is None or not (exact_m > 0 and math.isfinite(exact_m)):
            raise ValidationFailed(field, "out_of_range")
        return exact_m
    if preset is HeightPreset.sill:
        return _sill_m(room, window, position) + SILL_PRESET_ABOVE_SILL_M
    return HEIGHT_PRESET_M[preset]


def _sill_m(room: Room, window: Window | None, position: tuple[float, float] | None) -> float:
    if window is None and room.windows:
        if position is not None:
            window = min(room.windows, key=lambda w: (distance_to_window(room, w, *position), w.id))
        else:
            window = min(room.windows, key=lambda w: (w.sill_m, w.id))
    return window.sill_m if window is not None else SILL_PRESET_NO_WINDOW_SILL_M


def stand_height(
    room: Room,
    plant: PlantSizes,
    preset: HeightPreset,
    source: HeightSource,
    *,
    window: Window | None = None,
    position: tuple[float, float] | None = None,
) -> float | None:
    """Canopy height from the plant's own height (services.md Inventory rule 5): stand surface +
    pot height + half the plant height, in metres, rounded to 0.01 and capped at the room height.
    None when the rule does not apply: no plant height, preset exact, or an unentered default."""
    if (
        plant.plant_height_cm is None
        or preset is HeightPreset.exact
        or source is HeightSource.default
    ):
        return None
    surface = (
        _sill_m(room, window, position) if preset is HeightPreset.sill else STAND_SURFACE_M[preset]
    )
    pot_cm = (
        plant.pot_height_cm
        or plant.pot_diameter_cm
        or POT_DIAMETER_CM.get(plant.pot_size, DEFAULT_POT_HEIGHT_CM)
    )
    return min(round(surface + pot_cm / 100 + plant.plant_height_cm / 200, 2), room.height_m)


def geometry_hash(room: Room, placement: Placement) -> str:
    """SHA-256 of the canonical JSON of the plant's room, that room's windows and its placement.

    Only what the light model reads goes in (names, revisions, IDs and timestamps do not), so
    renaming a room changes nothing and moving a plant or editing a window does."""
    ordered = sorted(room.windows, key=lambda w: (w.wall.value, w.offset_m, w.sill_m))
    windows = [
        {
            "wall": w.wall,
            "offset_m": w.offset_m,
            "width_m": w.width_m,
            "height_m": w.height_m,
            "sill_m": w.sill_m,
            "reveal_depth_m": w.reveal_depth_m,
            "glazing": w.glazing,
            "glazed_fraction": w.glazed_fraction,
            "obstruction": w.obstruction.elevations_deg,
            "overhang": w.overhang,
        }
        for w in ordered
    ]
    return content_hash(
        {
            "room": {
                "kind": room.kind,
                "width_m": room.width_m,
                "depth_m": room.depth_m,
                "height_m": room.height_m,
                "rotation_deg": room.rotation_deg,
                "wall_reflectance": room.wall_reflectance,
                "outdoor": room.outdoor,
            },
            "windows": windows,
            "placement": {
                "x_m": placement.x_m,
                "y_m": placement.y_m,
                "canopy_height_m": placement.canopy_height_m,
                "canopy_width_m": placement.canopy_width_m,
            },
        }
    )

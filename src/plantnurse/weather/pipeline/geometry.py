"""Pure geometry for the pipeline: Inventory rooms and placements to the light library's plain data,
content keys, and the heatmap candidate spots. No database, no clock, no network."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from types import SimpleNamespace
from typing import cast

from plantnurse import light
from plantnurse.domain.canonical import content_hash
from plantnurse.domain.enums import Compass8, HeatmapSpotKind, RoomKind, Wall
from plantnurse.domain.ids import PlantId, WindowId
from plantnurse.domain.light_weather import (
    RoomFrame,
    WindowFrame,
    compass8,
    wall_azimuth,
    window_span,
)
from plantnurse.domain.services import Location, Placement, Room, Window
from plantnurse.light.outdoor import OutdoorPoint, outdoor_hash
from plantnurse.weather.outdoor import outdoor_point_of
from plantnurse.weather.pipeline import constants as K


@dataclass(frozen=True)
class PlantGeometry:
    """What the light tables of one plant depend on: indoor (room and position) or outdoor (point)."""

    hash: str  # plant geometry hash (T11); the key of the plant table and the monthly profile
    room_hash: str | None  # indoor only: the key of the room table
    room: light.Room | None
    position: light.PlantPosition | None
    point: OutdoorPoint | None


def room_frame(room: Room) -> RoomFrame:
    return RoomFrame(
        width_m=room.width_m,
        depth_m=room.depth_m,
        height_m=room.height_m,
        rotation_deg=room.rotation_deg,
    )


def window_frame(w: Window) -> WindowFrame:
    return WindowFrame(
        wall=w.wall,
        offset_m=w.offset_m,
        width_m=w.width_m,
        height_m=w.height_m,
        sill_m=w.sill_m,
        reveal_depth_m=w.reveal_depth_m,
    )


def light_room(room: Room) -> light.Room:
    """T11's room (windows in its canonical order). Raises ValidationFailed for an invalid room."""
    return light.make_room(
        room.width_m,
        room.depth_m,
        room.height_m,
        room.rotation_deg,
        [light.window_from_spec(w) for w in room.windows],
        room.wall_reflectance,
    )


def plant_geometry(room: Room, placement: Placement) -> PlantGeometry | None:
    """None when the placement has no position (the room is known, the spot is not)."""
    if placement.x_m is None or placement.y_m is None:
        return None
    if room.kind is RoomKind.outdoor:
        point = outdoor_point_of(room, placement)
        if point is None:
            return None
        return PlantGeometry(outdoor_hash(point), None, None, None, point)
    lr = light_room(room)
    width = placement.canopy_width_m or K.CANOPY_WIDTH_DEFAULT_M
    position = light.PlantPosition(placement.x_m, placement.y_m, placement.canopy_height_m, width)
    return PlantGeometry(light.plant_hash(lr, position), light.room_hash(lr), lr, position, None)


def outdoor_spot_point(room: Room, y_m: float, canopy_height_m: float) -> OutdoorPoint | None:
    """The outdoor point of a bare coordinate pair (spot evaluation): only y and the height matter."""
    stand_in = cast(Placement, SimpleNamespace(y_m=y_m, canopy_height_m=canopy_height_m))
    return outdoor_point_of(room, stand_in)


def window_index(room: light.Room, windows: Sequence[Window]) -> dict[WindowId, int]:
    """Index of each Inventory window in T11's canonical window order. Two windows of one room never
    overlap, so equal plain windows are one window and the match is exact."""
    plain = {w.id: light.window_from_spec(w) for w in windows}
    return {wid: room.windows.index(p) for wid, p in plain.items()}


def mm(value: float) -> int:
    return round(value * 1000)


def heatmap_key(
    room: Room,
    room_geometry_hash: str,
    plants: Sequence[tuple[PlantId, float, float]],
    location: Location,
    archive_revision: int | None,
    model_key: str,
) -> str:
    """Content hash of everything a room's heatmap depends on (light-weather.md rule 13). The
    archive revision is None while the archive is incomplete."""
    return content_hash(
        {
            "room": room_geometry_hash,
            "windows": sorted(int(w.id) for w in room.windows),
            "plants": sorted([int(p), mm(x), mm(y)] for p, x, y in plants),
            "location": [
                int(location.id),
                round(location.latitude, 2),
                round(location.longitude, 2),
                round(location.elevation_m),
                location.time_zone,
            ],
            "archive_revision": archive_revision,
            "model_key": model_key,
        }
    )


# --- heatmap candidates --------------------------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    kind: HeatmapSpotKind
    x_m: float
    y_m: float
    height_m: float
    window_id: WindowId | None
    window_facing: Compass8 | None
    window_distance_m: float | None
    plant_id: PlantId | None


def _r(value: float) -> float:
    return round(value, K.SPOT_ROUND_DECIMALS)


def wall_distance(room: Room, wall: Wall, x: float, y: float) -> float:
    """Distance of a room point from a wall line along the inward normal."""
    return _r(
        {
            Wall.A: room.depth_m - y,
            Wall.B: room.width_m - x,
            Wall.C: y,
            Wall.D: x,
        }[wall]
    )


def _sill_points(room: Room, w: Window) -> list[tuple[float, float]]:
    """Along-wall positions offset + (k + 0.5) * width / n, inset from the inner face."""
    n = max(1, round(w.width_m * 1000) // round(K.HEATMAP_GRID_M * 1000))
    inset = K.SILL_SPOT_INSET_M
    out = []
    for k in range(n):
        u = w.offset_m + (k + 0.5) * w.width_m / n
        out.append(
            {
                Wall.A: (u, room.depth_m - inset),
                Wall.B: (room.width_m - inset, u),
                Wall.C: (u, inset),
                Wall.D: (inset, u),
            }[w.wall]
        )
    return out


def candidate_spots(
    room: Room, plants: Sequence[tuple[PlantId, float, float]]
) -> tuple[Candidate, ...]:
    """Sill spots by window id and position, then wall-band spots, then plant spots (rule 3.7)."""
    frame = room_frame(room)
    windows = sorted(room.windows, key=lambda w: w.id)
    centres = []
    for w in windows:
        span = window_span(frame, window_frame(w))
        centres.append(((span.start[0] + span.end[0]) / 2, (span.start[1] + span.end[1]) / 2))
    heights = tuple(h for h in K.HEATMAP_HEIGHTS_M if h <= room.height_m)

    def nearest(x: float, y: float) -> tuple[WindowId | None, Compass8 | None, float | None]:
        if not windows:
            return None, None, None
        best = min(
            range(len(windows)),
            key=lambda i: (math.hypot(x - centres[i][0], y - centres[i][1]), windows[i].id),
        )
        w = windows[best]
        facing = compass8(wall_azimuth(room.rotation_deg, w.wall))
        return w.id, facing, wall_distance(room, w.wall, x, y)

    out: list[Candidate] = []
    for w in windows:
        own = compass8(wall_azimuth(room.rotation_deg, w.wall))
        z = min(w.sill_m + K.SILL_SPOT_ABOVE_SILL_M, room.height_m)
        for x, y in _sill_points(room, w):
            out.append(
                Candidate(
                    HeatmapSpotKind.sill,
                    _r(x),
                    _r(y),
                    z,
                    w.id,
                    own,
                    wall_distance(room, w.wall, x, y),
                    None,
                )
            )
    grid = K.HEATMAP_GRID_M
    i = 0
    while grid / 2 + grid * i < room.width_m:
        x = grid / 2 + grid * i
        j = 0
        while grid / 2 + grid * j < room.depth_m:
            y = grid / 2 + grid * j
            if min(x, room.width_m - x, y, room.depth_m - y) <= K.HEATMAP_BAND_M:
                wid, facing_w, dist = nearest(x, y)
                out.extend(
                    Candidate(HeatmapSpotKind.wall_band, _r(x), _r(y), z, wid, facing_w, dist, None)
                    for z in heights
                )
            j += 1
        i += 1
    for pid, x, y in sorted(plants):
        wid, facing_p, dist = nearest(x, y)
        out.extend(
            Candidate(HeatmapSpotKind.plant, _r(x), _r(y), z, wid, facing_p, dist, pid)
            for z in heights
        )
    return tuple(out)

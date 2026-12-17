"""Per-plant and per-room light tables, and the instantaneous evaluation."""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import numpy as np
from numpy.typing import NDArray

from plantnurse.light import constants as C
from plantnurse.light.frame import (
    PlantPosition,
    Room,
    obstruction_at,
    sun_vector,
    validate_position,
)
from plantnurse.light.glazing import beam_transmittance, diffuse_transmittance
from plantnurse.light.keys import plant_hash, room_hash, table_key
from plantnurse.light.reflection import SplitFlux, reflected_irradiance, split_flux_coefficients
from plantnurse.light.viewfactor import diffuse_areas, window_view_factors
from plantnurse.light.visibility import (
    beam_visible,
    incidence_cos,
    lit_areas,
    sun_grid_centres,
)

Arr = NDArray[np.float64]
UP = (0.0, 0.0, 1.0)


class Plane(StrEnum):
    LEVEL = "level"  # horizontal at canopy height; species thresholds refer to this plane
    TILTED = "tilted"  # toward the dominant window; extra information only


PLANE_INDEX = {Plane.LEVEL: 0, Plane.TILTED: 1}


@dataclass(frozen=True, eq=False)
class PlantTable:
    """Everything about one plant's receiving points that does not depend on the weather."""

    geometry_hash: str
    model_key: str
    rotation_deg: float  # of the frame the sun is expressed in (room rotation, or outdoor facing)
    samples: Arr  # (S, 3) canopy sample points in the room frame
    direct: NDArray[np.float16]  # (S, 360, 90): sum over windows of visibility x beam transmittance
    sky: Arr  # (S, 2) sky factor per sample and plane (level, tilted), incl. transmittance
    ground: Arr  # (S, 2) ground factor, same layout
    tilt_normal: tuple[float, float, float]
    dominant_window: int  # index in the room's window order, -1 when there is none

    def normal(self, plane: Plane) -> tuple[float, float, float]:
        return UP if plane is Plane.LEVEL else self.tilt_normal

    def to_bytes(self) -> bytes:
        return _pack(
            {
                "kind": "plant",
                "geometry_hash": self.geometry_hash,
                "model_key": self.model_key,
                "rotation_deg": self.rotation_deg,
                "tilt_normal": list(self.tilt_normal),
                "dominant_window": self.dominant_window,
            },
            [
                ("samples", self.samples, "<f8"),
                ("direct", self.direct, "<f2"),
                ("sky", self.sky, "<f8"),
                ("ground", self.ground, "<f8"),
            ],
        )

    @classmethod
    def from_bytes(cls, blob: bytes) -> PlantTable:
        head, arrays = _unpack(blob)
        return cls(
            geometry_hash=head["geometry_hash"],
            model_key=head["model_key"],
            rotation_deg=head["rotation_deg"],
            samples=arrays["samples"],
            direct=arrays["direct"],
            sky=arrays["sky"],
            ground=arrays["ground"],
            tilt_normal=(head["tilt_normal"][0], head["tilt_normal"][1], head["tilt_normal"][2]),
            dominant_window=head["dominant_window"],
        )

    @property
    def key(self) -> tuple[str, str]:
        return self.geometry_hash, self.model_key


@dataclass(frozen=True, eq=False)
class RoomTable:
    """Room-wide terms: what enters through the windows, and the split-flux coefficients."""

    geometry_hash: str
    model_key: str
    beam_area: NDArray[np.float32]  # (360, 90) m2 per unit beam normal irradiance
    sky_area: float  # m2 per unit sky horizontal irradiance (transmittance included)
    ground_area: float  # m2 per unit (pi x ground radiance)
    flux: SplitFlux

    def to_bytes(self) -> bytes:
        return _pack(
            {
                "kind": "room",
                "geometry_hash": self.geometry_hash,
                "model_key": self.model_key,
                "sky_area": self.sky_area,
                "ground_area": self.ground_area,
                "flux": [self.flux.r_fw, self.flux.r_cw, self.flux.surface_m2, self.flux.r_mean],
            },
            [("beam_area", self.beam_area, "<f4")],
        )

    @classmethod
    def from_bytes(cls, blob: bytes) -> RoomTable:
        head, arrays = _unpack(blob)
        return cls(
            geometry_hash=head["geometry_hash"],
            model_key=head["model_key"],
            beam_area=arrays["beam_area"],
            sky_area=head["sky_area"],
            ground_area=head["ground_area"],
            flux=SplitFlux(*head["flux"]),
        )

    @property
    def key(self) -> tuple[str, str]:
        return self.geometry_hash, self.model_key


def _pack(head: dict[str, object], arrays: list[tuple[str, NDArray[np.generic], str]]) -> bytes:
    """Deterministic container: length-prefixed canonical JSON header, then little-endian arrays."""
    meta = [[name, list(a.shape), dt] for name, a, dt in arrays]  # in body order
    text = json.dumps({**head, "arrays": meta}, sort_keys=True, separators=(",", ":")).encode()
    body = b"".join(np.ascontiguousarray(a, dtype=dt).tobytes() for _, a, dt in arrays)
    return struct.pack(">I", len(text)) + text + body


def _unpack(blob: bytes) -> tuple[dict[str, Any], dict[str, Any]]:
    (n,) = struct.unpack(">I", blob[:4])
    head = json.loads(blob[4 : 4 + n])
    pos = 4 + n
    out: dict[str, Any] = {}
    for name, shape, dt in head["arrays"]:
        count = int(np.prod(shape))
        arr = np.frombuffer(blob, dtype=dt, count=count, offset=pos).reshape(shape)
        pos += arr.nbytes
        out[name] = arr.copy()
    return head, out


# --- building ---------------------------------------------------------------------------------


def _beam_tau(room: Room, win_index: int) -> tuple[Arr, Arr, Arr, Arr]:
    """Sun-grid centres and the beam transmittance of one window over them."""
    win = room.windows[win_index]
    az, el = sun_grid_centres()
    s = sun_vector(az[:, None], el[None, :], room.rotation_deg)
    cos = np.clip(incidence_cos(win, s[..., 0], s[..., 1]), 0.0, 1.0)
    tau = beam_transmittance(win.glazing, win.glazed_fraction, np.degrees(np.arccos(cos)))
    return az, el, s, tau


def build_room_table(room: Room) -> RoomTable:
    """Entering beam, sky and ground areas of all windows, and the split-flux coefficients."""
    beam = np.zeros((C.SUN_GRID_AZIMUTH_CELLS, C.SUN_GRID_ELEVATION_CELLS))
    sky = ground = 0.0
    for i, win in enumerate(room.windows):
        az, el, s, tau = _beam_tau(room, i)
        _, clear = lit_areas(win, s[..., 0], s[..., 1], s[..., 2])
        cos = np.clip(incidence_cos(win, s[..., 0], s[..., 1]), 0.0, None)
        above = el[None, :] > obstruction_at(win.obstruction_deg, az[:, None])
        beam += clear * cos * tau * above
        sa, ga = diffuse_areas(room, win)
        td = diffuse_transmittance(win.glazing, win.glazed_fraction)
        sky += td * sa
        ground += td * ga
    geo = room_hash(room)
    return RoomTable(
        geometry_hash=geo,
        model_key=table_key(geo)[1],
        beam_area=beam.astype(np.float32),
        sky_area=sky,
        ground_area=ground,
        flux=split_flux_coefficients(room),
    )


def canopy_samples(room: Room, position: PlantPosition, dominant: int) -> Arr:
    """Canopy sample points: 1 (width < 0.3), 3 (< 0.6: centre and +/- width/3 along the dominant
    window's wall) or 5 (centre and +/- width/3 along both room axes); all at canopy height."""
    x, y, z = position.x_m, position.y_m, position.canopy_height_m
    w = round(position.canopy_width_m * 1000) / 1000  # the mm the cache key uses (2.11 rule 1)
    off = w / C.CANOPY_SPREAD_DIVISOR
    if w < C.CANOPY_ONE_SAMPLE_BELOW_M:
        pts = [(x, y)]
    elif w < C.CANOPY_THREE_SAMPLES_BELOW_M:
        ax, ay = room.windows[dominant].along if dominant >= 0 else (1.0, 0.0)
        pts = [(x, y), (x + off * ax, y + off * ay), (x - off * ax, y - off * ay)]
    else:
        pts = [(x, y), (x + off, y), (x - off, y), (x, y + off), (x, y - off)]
    return np.array(
        [(min(max(px, 0.0), room.width_m), min(max(py, 0.0), room.depth_m), z) for px, py in pts]
    )


def _factors(room: Room, point: tuple[float, float, float], normals: Arr) -> Arr:
    """(windows, 2, planes) raw sky and ground factors times diffuse transmittance."""
    out = np.zeros((len(room.windows), 2, len(normals)))
    for i, win in enumerate(room.windows):
        sk, gr = window_view_factors(room, win, point, normals)
        td = diffuse_transmittance(win.glazing, win.glazed_fraction)
        out[i, 0], out[i, 1] = td * sk, td * gr
    return out


def build_plant_table(room: Room, position: PlantPosition) -> PlantTable:
    """Per-plant table: direct visibility over the sun grid, sky and ground factors, both planes."""
    validate_position(room.frame, position.x_m, position.y_m, position.canopy_height_m)
    centre = (position.x_m, position.y_m, position.canopy_height_m)
    dominant = -1
    tilt = UP
    if room.windows:
        level = _factors(room, centre, np.array([UP]))
        dominant = int(np.argmax(level[:, 0, 0] + level[:, 1, 0]))
        win = room.windows[dominant]
        nx, ny = win.normal
        ex, ey = win.along
        u_mid = sum(win.u_range) / 2.0
        wall_x = {(1.0, 0.0): room.width_m, (-1.0, 0.0): 0.0}.get((nx, ny))
        wall_y = {(0.0, 1.0): room.depth_m, (0.0, -1.0): 0.0}.get((nx, ny))
        cx = wall_x if wall_x is not None else u_mid * ex
        cy = wall_y if wall_y is not None else u_mid * ey
        vec = np.array([cx - centre[0], cy - centre[1], sum(win.z_range) / 2.0 - centre[2]])
        vec[2] = max(vec[2], 0.0)
        norm = float(np.linalg.norm(vec))
        if norm > 1e-9:
            tilt = (float(vec[0] / norm), float(vec[1] / norm), float(vec[2] / norm))
    samples = canopy_samples(room, position, dominant)
    normals = np.array([UP, tilt])
    n_s = len(samples)
    sky, ground = np.zeros((n_s, 2)), np.zeros((n_s, 2))
    direct = np.zeros((n_s, C.SUN_GRID_AZIMUTH_CELLS, C.SUN_GRID_ELEVATION_CELLS))
    taus = [_beam_tau(room, i)[3] for i in range(len(room.windows))]
    az, el = sun_grid_centres()
    for k, p in enumerate(samples):
        point = (float(p[0]), float(p[1]), float(p[2]))
        f = _factors(room, point, normals)
        sky[k], ground[k] = f[:, 0].sum(axis=0), f[:, 1].sum(axis=0)
        for i, win in enumerate(room.windows):
            vis = beam_visible(room, win, point[0], point[1], point[2], az[:, None], el[None, :])
            direct[k] += vis * taus[i]
    geo = plant_hash(room, position)
    return PlantTable(
        geometry_hash=geo,
        model_key=table_key(geo)[1],
        rotation_deg=room.rotation_deg,
        samples=samples,
        direct=direct.astype(np.float16),
        sky=sky,
        ground=ground,
        tilt_normal=tilt,
        dominant_window=dominant,
    )


# --- instantaneous evaluation ------------------------------------------------------------------


@dataclass(frozen=True)
class PointIrradiance:
    """Irradiance parts at one point; linear in the three radiation inputs (any unit)."""

    direct: float
    sky: float
    ground: float
    reflected: float

    @property
    def total(self) -> float:
        return self.direct + self.sky + self.ground + self.reflected


def sun_cell(azimuth_deg: float, elevation_deg: float) -> tuple[int, int]:
    """Table cell holding a sun direction (azimuth 0-359, elevation 0-89; 90 joins the last)."""
    return (
        int(np.floor(azimuth_deg % 360.0)) % C.SUN_GRID_AZIMUTH_CELLS,
        min(int(np.floor(elevation_deg)), C.SUN_GRID_ELEVATION_CELLS - 1),
    )


def point_irradiance(
    plant: PlantTable,
    room: RoomTable | None,
    sample: int,
    plane: Plane,
    sun_direction: tuple[float, float],
    beam_normal: float,
    sky_horizontal: float,
    ground_radiance: float,
) -> PointIrradiance:
    """Direct, sky, ground and room-reflected parts at one canopy sample on one plane.

    `sun_direction` is (compass azimuth, apparent elevation) in degrees. Direct = beam normal x
    table value x max(0, cos to the plane normal); sky = sky factor x sky horizontal; ground =
    ground factor x pi x ground radiance; reflected is the room-wide split-flux term (none
    without a room table)."""
    az, el = sun_direction
    p = PLANE_INDEX[plane]
    sky = float(plant.sky[sample, p]) * sky_horizontal
    ground = float(plant.ground[sample, p]) * np.pi * ground_radiance
    direct = 0.0
    phi_beam = 0.0
    if el > 0.0:
        i, j = sun_cell(az, el)
        s = sun_vector(az, el, plant.rotation_deg)
        nrm = plant.normal(plane)
        cos = max(0.0, float(s[0] * nrm[0] + s[1] * nrm[1] + s[2] * nrm[2]))
        direct = beam_normal * float(plant.direct[sample, i, j]) * cos
        if room is not None:
            phi_beam = beam_normal * float(room.beam_area[i, j])
    reflected = 0.0
    if room is not None:
        reflected = reflected_irradiance(
            room.flux,
            phi_beam,
            sky_horizontal * room.sky_area,
            np.pi * ground_radiance * room.ground_area,
        )
    return PointIrradiance(float(direct), float(sky), float(ground), float(reflected))

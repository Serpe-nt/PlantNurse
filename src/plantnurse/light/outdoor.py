"""The outdoor point: a plant on a balcony or terrace. No windows, no glazing, no room reflection."""

from __future__ import annotations

from dataclasses import dataclass, fields, replace
from typing import Any

import numpy as np
from numpy.typing import ArrayLike, NDArray

from plantnurse.domain.enums import Compass8, Railing
from plantnurse.light import constants as C
from plantnurse.light.frame import obstruction_at, sun_vector
from plantnurse.light.keys import digest, table_key
from plantnurse.light.tables import PlantTable

Arr = NDArray[np.float64]


@dataclass(frozen=True)
class OutdoorSlab:
    height_above_canopy_m: float  # underside of the slab above the canopy
    depth_m: float  # reach out from the building wall


@dataclass(frozen=True)
class OutdoorRailing:
    distance_m: float  # from the building wall, parallel to it
    top_above_canopy_m: float  # top of the railing relative to the canopy (negative: below it)
    transmittance: float  # a ray crossing below the top is multiplied by this


@dataclass(frozen=True)
class OutdoorPoint:
    facing_deg: float  # compass azimuth of the building wall's outward normal
    horizon_deg: tuple[float, ...]  # 24 sector obstruction elevations (90 behind the building)
    distance_m: float  # of the point from the wall
    canopy_height_m: float  # above the balcony floor
    slab: OutdoorSlab | None = None
    railing: OutdoorRailing | None = None


def building_mask(facing_deg: float) -> tuple[float, ...]:
    """90 degrees for every 15 degree sector whose centre is more than 90 degrees from the facing."""
    out = []
    for i in range(24):
        diff = abs((15.0 * i - facing_deg + 180.0) % 360.0 - 180.0)
        out.append(C.OUTDOOR_BUILDING_MASK_DEG if diff > 90.0 else 0.0)
    return tuple(out)


def outdoor_point_from_answers(
    facing: Compass8, slab_above: bool, railing: Railing, **overrides: Any
) -> OutdoorPoint:
    """Inputs from the three chat answers (direction, slab above, railing). Each keyword replaces
    that one field of the result and nothing else."""
    azimuth = C.OUTDOOR_COMPASS8_AZIMUTH[facing.value]
    canopy = C.OUTDOOR_CANOPY_HEIGHT_M
    slab = (
        OutdoorSlab(C.OUTDOOR_SLAB_ABOVE_FLOOR_M - canopy, C.OUTDOOR_SLAB_DEPTH_M)
        if slab_above
        else None
    )
    rail = (
        None
        if railing is Railing.none
        else OutdoorRailing(
            C.OUTDOOR_RAILING_DISTANCE_M,
            C.OUTDOOR_RAILING_TOP_ABOVE_FLOOR_M - canopy,
            C.OUTDOOR_RAILING_TRANSMITTANCE[railing.value],
        )
    )
    point = OutdoorPoint(
        facing_deg=azimuth,
        horizon_deg=building_mask(azimuth),
        distance_m=C.OUTDOOR_POINT_DISTANCE_M,
        canopy_height_m=canopy,
        slab=slab,
        railing=rail,
    )
    unknown = set(overrides) - {f.name for f in fields(OutdoorPoint)}
    if unknown:
        raise TypeError(f"unknown outdoor field: {sorted(unknown)}")
    return replace(point, **overrides)


def outdoor_hash(point: OutdoorPoint) -> str:
    def mm(v: float) -> int:
        return round(v * 1000)

    return digest(
        {
            "outdoor": {
                "facing": round(point.facing_deg * 100) % 36000,
                "horizon": [round(e * 100) for e in point.horizon_deg],
                "distance": mm(point.distance_m),
                "canopy": mm(point.canopy_height_m),
                "slab": (
                    [mm(point.slab.height_above_canopy_m), mm(point.slab.depth_m)]
                    if point.slab
                    else None
                ),
                "railing": (
                    [
                        mm(point.railing.distance_m),
                        mm(point.railing.top_above_canopy_m),
                        round(point.railing.transmittance * 1000),
                    ]
                    if point.railing
                    else None
                ),
            }
        }
    )


def _slab_blocked(point: OutdoorPoint, sy: Arr, sz: Arr) -> Any:
    if point.slab is None:
        return np.zeros(sy.shape, dtype=bool)
    rising = sz > C.BEAM_EPS
    t = point.slab.height_above_canopy_m / np.where(rising, sz, 1.0)
    return rising & (point.distance_m + t * sy <= point.slab.depth_m)


def _railing_factor(point: OutdoorPoint, sy: Arr, sz: Arr) -> Arr:
    rail = point.railing
    ones = np.ones(sy.shape)
    gap = rail.distance_m - point.distance_m if rail else 0.0
    if rail is None or gap <= 0:
        return ones
    toward = sy > C.BEAM_EPS
    t = gap / np.where(toward, sy, 1.0)
    rise = t * sz  # height of the crossing relative to the canopy
    crosses = toward & (rise < rail.top_above_canopy_m) & (point.canopy_height_m + rise >= 0.0)
    return np.where(crosses, rail.transmittance, ones)


def outdoor_visibility(
    point: OutdoorPoint, azimuth_deg: ArrayLike, elevation_deg: ArrayLike
) -> Arr:
    """Share of the beam from (azimuth, elevation) that reaches the point: 0 when the building
    mask or the slab blocks it, else the railing transmittance (1 when it misses the railing)."""
    az = np.asarray(azimuth_deg, float)
    el = np.asarray(elevation_deg, float)
    s = sun_vector(az, el, point.facing_deg)  # frame: +y away from the wall
    sy, sz = s[..., 1], s[..., 2]
    free = (el > obstruction_at(point.horizon_deg, az)) & ~_slab_blocked(point, sy, sz)
    return np.asarray(np.where(free, _railing_factor(point, sy, sz), 0.0))


def build_outdoor_table(point: OutdoorPoint) -> PlantTable:
    """Plant table of an outdoor point (one canopy sample; the tilted plane equals the level one,
    there being no window to tilt toward)."""
    step = C.OUTDOOR_QUADRATURE_STEP_DEG
    az_c = np.arange(C.SUN_GRID_AZIMUTH_CELLS) + 0.5
    el_c = np.arange(C.SUN_GRID_ELEVATION_CELLS) + 0.5
    direct = outdoor_visibility(point, az_c[:, None], el_c[None, :])[None]
    az = np.arange(0.0, 360.0, step) + step / 2.0
    el = np.arange(-90.0, 90.0, step) + step / 2.0
    v = np.radians(el)
    s = sun_vector(az[:, None], el[None, :], point.facing_deg)
    sy, sz = s[..., 1], s[..., 2]
    free = (el[None, :] > obstruction_at(point.horizon_deg, az[:, None])) & ~_slab_blocked(
        point, sy, sz
    )
    weight = np.cos(v)[None, :] * np.radians(step) ** 2 / np.pi * np.clip(sz, 0.0, None)
    weight = weight * _railing_factor(point, sy, sz)
    sky = float((weight * free).sum())
    ground = float((weight * ~free).sum())
    geo = outdoor_hash(point)
    return PlantTable(
        geometry_hash=geo,
        model_key=table_key(geo)[1],
        rotation_deg=point.facing_deg,
        samples=np.array([[0.0, point.distance_m, point.canopy_height_m]]),
        direct=direct.astype(np.float16),
        sky=np.array([[sky, sky]]),
        ground=np.array([[ground, ground]]),
        tilt_normal=(0.0, 0.0, 1.0),
        dominant_window=-1,
    )

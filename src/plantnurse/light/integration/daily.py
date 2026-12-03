"""Tables applied to sub-step radiation: daily light, direct-sun hours, peak, exceedance, monthly means.

Pure: no clock, no storage. The caller picks which table pair is in force over which interval, so a
move in the middle of a day switches geometry exactly at the move. Hourly weather is never averaged
before a table is applied.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from itertools import pairwise
from typing import Any

import numpy as np
from numpy.typing import NDArray

from plantnurse.light import PlantTable, RoomTable
from plantnurse.light import constants as geometry
from plantnurse.light.frame import sun_vector
from plantnurse.light.integration import constants as K
from plantnurse.light.integration.localtime import local_days
from plantnurse.light.integration.radiation import STEP_S, SubstepRadiation, flat
from plantnurse.light.reflection import reflected_irradiance
from plantnurse.light.tables import PLANE_INDEX, Plane

Arr = NDArray[np.float64]
Exceedance = tuple[float, float, float]  # hours per day above 300, 500 and 800 umol/m2/s


@dataclass(frozen=True)
class GeometryInterval:
    """Half-open UTC interval [start, end) in which one geometry is in force. A sub-step belongs to
    the interval that holds its midpoint. `room` is None outdoors."""

    start_utc: datetime
    end_utc: datetime
    plant: PlantTable
    room: RoomTable | None


@dataclass(frozen=True, eq=False)
class SubstepLight:
    """Light at every flat sub-step (hours x 12, row-major), umol/m2/s, mean over canopy samples
    unless noted. Sub-steps outside every interval are NaN-free zeros with `interval == -1`."""

    interval: NDArray[np.intp]  # index into the (time-sorted) intervals, -1 when none
    visible: Arr  # share of canopy samples the beam geometrically reaches (before the DNI gate)
    beam: Arr  # level plane, direct component only
    sky: Arr
    ground: Arr
    reflected: Arr  # room-wide split-flux term
    level: Arr  # beam + sky + ground + reflected on the level plane
    tilted: Arr  # the same on the plane tilted toward the dominant window
    peak_beam: Arr  # level-plane beam at the brightest canopy sample


@dataclass(frozen=True)
class DayResult:
    local_date: date
    dli_level: float  # mol/m2/day, mean over canopy samples
    dli_tilted: float
    beam: float  # level-plane components
    sky: float
    ground: float
    reflected: float
    direct_sun_hours: float
    peak_umol: float  # highest level-plane beam value at the brightest sample, umol/m2/s
    exceedance: Exceedance
    geometry_hashes: tuple[str, ...]  # in time order
    model_key: str
    substeps: int  # sub-steps of this local date that fell in an interval
    complete: bool  # substeps == 12 x the length of the local day (23, 24 or 25 hours)


@dataclass(frozen=True)
class MonthMeans:
    month: int  # 1..12
    days: int  # days that went into the means
    dli_level: float
    dli_tilted: float
    sun_hours: float
    exceedance: Exceedance
    max_peak_umol: float


def _sorted_intervals(intervals: Sequence[GeometryInterval]) -> list[GeometryInterval]:
    ordered = sorted(intervals, key=lambda i: i.start_utc)
    for a, b in pairwise(ordered):
        if b.start_utc < a.end_utc:
            raise ValueError("geometry intervals overlap")
    for i in ordered:
        if i.start_utc.tzinfo is None or i.end_utc.tzinfo is None:
            raise ValueError("interval bounds must be timezone-aware")
        if i.end_utc <= i.start_utc:
            raise ValueError("interval must end after it starts")
    return ordered


def _ns(t: datetime) -> int:
    return int(t.astimezone(UTC).timestamp()) * 10**9


def apply_tables(
    plant: PlantTable,
    room: RoomTable | None,
    azimuth_deg: Arr,
    elevation_deg: Arr,
    beam_normal: Arr,
    sky_horizontal: Arr,
    ground_radiance: Arr,
) -> dict[str, Arr]:
    """Vector form of T11's `point_irradiance` over flat sub-steps and all canopy samples."""
    up = elevation_deg > 0.0
    s = sun_vector(azimuth_deg, elevation_deg, plant.rotation_deg)
    cos_level = np.where(up, np.clip(s[:, 2], 0.0, None), 0.0)
    cos_tilt = np.where(up, np.clip(s @ np.array(plant.tilt_normal), 0.0, None), 0.0)
    i = np.floor(azimuth_deg % 360.0).astype(np.intp) % geometry.SUN_GRID_AZIMUTH_CELLS
    j = np.clip(np.floor(elevation_deg).astype(np.intp), 0, geometry.SUN_GRID_ELEVATION_CELLS - 1)
    vis = plant.direct[:, i, j].astype(float) * up  # (samples, N)
    direct_level = beam_normal * vis * cos_level
    direct_tilt = beam_normal * vis * cos_tilt
    lv, tl = PLANE_INDEX[Plane.LEVEL], PLANE_INDEX[Plane.TILTED]
    ground_flux = np.pi * ground_radiance
    out = {
        "visible": (vis > 0.0).mean(axis=0),
        "beam": direct_level.mean(axis=0),
        "peak_beam": direct_level.max(axis=0),
        "sky": (plant.sky[:, lv, None] * sky_horizontal).mean(axis=0),
        "ground": (plant.ground[:, lv, None] * ground_flux).mean(axis=0),
        "beam_tilted": direct_tilt.mean(axis=0),
        "sky_tilted": (plant.sky[:, tl, None] * sky_horizontal).mean(axis=0),
        "ground_tilted": (plant.ground[:, tl, None] * ground_flux).mean(axis=0),
        "reflected": np.zeros_like(elevation_deg),
    }
    if room is not None:
        phi_beam = beam_normal * room.beam_area[i, j] * up
        # the formula is plain arithmetic, so it takes arrays as well as floats
        reflect: Any = reflected_irradiance
        out["reflected"] = np.asarray(
            reflect(
                room.flux,
                phi_beam,
                sky_horizontal * room.sky_area,
                ground_flux * room.ground_area,
            )
        )
    return out


def substep_light(sub: SubstepRadiation, intervals: Sequence[GeometryInterval]) -> SubstepLight:
    """Apply each interval's tables to the sub-steps whose midpoint it holds."""
    ordered = _sorted_intervals(intervals)
    mid = sub.midpoints_ns().reshape(-1)
    n = mid.size
    starts = np.array([_ns(i.start_utc) for i in ordered], dtype=np.int64)
    ends = np.array([_ns(i.end_utc) for i in ordered], dtype=np.int64)
    which = np.full(n, -1, dtype=np.intp)
    if ordered:
        k = np.searchsorted(starts, mid, side="right") - 1
        ok = (k >= 0) & (mid < ends[np.clip(k, 0, None)])
        which = np.where(ok, k, -1).astype(np.intp)
    names = ("visible", "beam", "sky", "ground", "reflected", "level", "tilted", "peak_beam")
    res = {name: np.zeros(n) for name in names}
    az, el = flat(sub.azimuth_deg), flat(sub.elevation_deg)
    bn, sk, gr = (
        flat(sub.beam_normal_photon),
        flat(sub.sky_horizontal_photon),
        flat(sub.ground_radiance_photon),
    )
    for idx, geo in enumerate(ordered):
        sel = np.nonzero(which == idx)[0]
        if sel.size == 0:
            continue
        a = apply_tables(geo.plant, geo.room, az[sel], el[sel], bn[sel], sk[sel], gr[sel])
        res["visible"][sel] = a["visible"]
        res["beam"][sel] = a["beam"]
        res["sky"][sel] = a["sky"]
        res["ground"][sel] = a["ground"]
        res["reflected"][sel] = a["reflected"]
        res["peak_beam"][sel] = a["peak_beam"]
        res["level"][sel] = a["beam"] + a["sky"] + a["ground"] + a["reflected"]
        res["tilted"][sel] = (
            a["beam_tilted"] + a["sky_tilted"] + a["ground_tilted"] + a["reflected"]
        )
    return SubstepLight(interval=which, **res)


def daily_light(
    sub: SubstepRadiation, intervals: Sequence[GeometryInterval], tz: str
) -> tuple[DayResult, ...]:
    """One result per household-local date that has sub-steps inside the intervals, ascending.

    A date's hours may be incomplete at the ends of the input; `complete` says so."""
    ordered = _sorted_intervals(intervals)
    light = substep_light(sub, ordered)
    days = local_days(sub.midpoints_ns(), tz)
    used = light.interval >= 0
    nd = len(days.dates)
    idx = days.index
    dni = flat(sub.dni)

    def total(values: Arr) -> Arr:
        return np.bincount(idx[used], weights=values[used], minlength=nd)

    dli = {name: total(getattr(light, name)) * STEP_S / 1e6 for name in ("beam", "sky", "ground")}
    reflected = total(light.reflected) * STEP_S / 1e6
    level = total(light.level) * STEP_S / 1e6
    tilted = total(light.tilted) * STEP_S / 1e6
    sunny = light.visible * (dni >= K.SUN_HOUR_DNI_WM2)
    sun_hours = total(sunny) * STEP_S / 3600.0
    exceed = [
        total((light.peak_beam > t).astype(float)) * STEP_S / 3600.0
        for t in K.EXCEEDANCE_THRESHOLDS_UMOL
    ]
    peak = np.zeros(nd)
    np.maximum.at(peak, idx[used], light.peak_beam[used])
    count = np.bincount(idx[used], minlength=nd)
    hashes: list[list[str]] = [[] for _ in range(nd)]
    for k, geo in enumerate(ordered):
        for d in np.unique(idx[light.interval == k]):
            if not hashes[d] or hashes[d][-1] != geo.plant.geometry_hash:
                hashes[d].append(geo.plant.geometry_hash)
    key = K.model_key()
    return tuple(
        DayResult(
            local_date=days.dates[d],
            dli_level=float(level[d]),
            dli_tilted=float(tilted[d]),
            beam=float(dli["beam"][d]),
            sky=float(dli["sky"][d]),
            ground=float(dli["ground"][d]),
            reflected=float(reflected[d]),
            direct_sun_hours=float(sun_hours[d]),
            peak_umol=float(peak[d]),
            exceedance=(float(exceed[0][d]), float(exceed[1][d]), float(exceed[2][d])),
            geometry_hashes=tuple(hashes[d]),
            model_key=key,
            substeps=int(count[d]),
            complete=bool(count[d] == days.expected_substeps[d]),
        )
        for d in range(nd)
        if count[d] > 0
    )


def monthly_from_days(
    days: Sequence[DayResult], *, require_complete: bool = True
) -> dict[int, MonthMeans]:
    """Mean of the daily totals by calendar month (all years together). Months without a day are
    absent. Days that do not cover their whole local day are left out unless told otherwise."""
    by_month: dict[int, list[DayResult]] = {}
    for d in days:
        if d.complete or not require_complete:
            by_month.setdefault(d.local_date.month, []).append(d)
    out: dict[int, MonthMeans] = {}
    for month in sorted(by_month):
        ds = by_month[month]
        n = len(ds)
        out[month] = MonthMeans(
            month=month,
            days=n,
            dli_level=sum(d.dli_level for d in ds) / n,
            dli_tilted=sum(d.dli_tilted for d in ds) / n,
            sun_hours=sum(d.direct_sun_hours for d in ds) / n,
            exceedance=(
                sum(d.exceedance[0] for d in ds) / n,
                sum(d.exceedance[1] for d in ds) / n,
                sum(d.exceedance[2] for d in ds) / n,
            ),
            max_peak_umol=max(d.peak_umol for d in ds),
        )
    return out


def monthly_light(
    sub: SubstepRadiation,
    intervals: Sequence[GeometryInterval],
    tz: str,
    *,
    require_complete: bool = True,
) -> dict[int, MonthMeans]:
    """Tables applied to every dated interval, totalled per day, then averaged by calendar month."""
    return monthly_from_days(daily_light(sub, intervals, tz), require_complete=require_complete)

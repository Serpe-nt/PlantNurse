"""Many points at once: month bins from dated archive hours, and a vectorised evaluation of points.

Heatmaps need the light of hundreds of spots and no per-spot table. Each month is kept as its sun
directions (1 degree cells) with the beam energy that came from each, so the pairing between sunny
moments and sun directions survives, and each point's light is a dot product over those directions.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from plantnurse.domain.light_weather import validate_position
from plantnurse.light import Room, RoomTable, SunPositions, build_room_table
from plantnurse.light import constants as geometry
from plantnurse.light.frame import sun_vector
from plantnurse.light.glazing import beam_transmittance, diffuse_transmittance
from plantnurse.light.integration import constants as K
from plantnurse.light.integration.localtime import local_days
from plantnurse.light.integration.radiation import (
    STEP_S,
    HourInput,
    SubstepRadiation,
    flat,
    substep_radiation,
)
from plantnurse.light.reflection import reflected_irradiance
from plantnurse.light.viewfactor import window_view_factors
from plantnurse.light.visibility import beam_visible, incidence_cos

Arr = NDArray[np.float64]
IntArr = NDArray[np.intp]
AZ_CELLS = geometry.SUN_GRID_AZIMUTH_CELLS
EL_CELLS = geometry.SUN_GRID_ELEVATION_CELLS
_CLASS_OFFSET = 128  # flux classes run from about -40 to +50 at four per octave


@dataclass(frozen=True, eq=False)
class MonthBin:
    """One calendar month of an archive, over its complete local days.

    Entries are (sun cell, beam flux class): the sum of each is exact; the class only lets
    exceedance hours be told apart by flux (to about 10 percent)."""

    month: int  # 1..12
    days: int  # complete local days that went into it (0: no data, all sums empty)
    az_cell: IntArr  # azimuth 0..359 of each entry's 1 degree cell
    el_cell: IntArr  # apparent elevation 0..89
    beam_energy: Arr  # umol/m2: sum of beam normal photon flux x 300 s
    horizontal_energy: Arr  # umol/m2: the same weighted by sin(el), what a level plane receives
    sun_hours: Arr  # h: sub-steps with DNI at or above the sun-hour threshold
    duration_hours: Arr  # h: sub-steps in the entry
    sky_energy: float  # umol/m2: sum of isotropic sky horizontal photon flux x 300 s
    ground_energy: float  # umol/m2/sr: sum of ground radiance photon flux x 300 s


@dataclass(frozen=True, eq=False)
class PointMonths:
    dli_level: Arr  # (points, 12) mol/m2/day on the level plane, room-reflected light included
    sun_hours: Arr  # (points, 12) h/day
    exceedance: Arr  # (points, 12, 3) h/day above 300, 500 and 800 umol/m2/s of level-plane beam


def month_bins_from_substeps(sub: SubstepRadiation, tz: str) -> tuple[MonthBin, ...]:
    """Twelve month bins (months 1..12) from sub-step radiation; only complete local days count."""
    days = local_days(sub.midpoints_ns(), tz)
    count = np.bincount(days.index, minlength=len(days.dates))
    complete = count == days.expected_substeps
    month_of_day = np.array([d.month for d in days.dates], dtype=np.intp)
    keep = complete[days.index]
    month = month_of_day[days.index]
    az, el = flat(sub.azimuth_deg), flat(sub.elevation_deg)
    bn = flat(sub.beam_normal_photon)
    sky, gr = flat(sub.sky_horizontal_photon), flat(sub.ground_radiance_photon)
    sunny = flat(sub.dni) >= K.SUN_HOUR_DNI_WM2
    lit = keep & (el > 0.0) & (bn > 0.0)
    cls = np.zeros(bn.size, dtype=np.intp)
    cls[lit] = (
        np.floor(K.FLUX_CLASSES_PER_OCTAVE * np.log2(bn[lit])).astype(np.intp) + _CLASS_OFFSET
    )
    cell_az = np.floor(az % 360.0).astype(np.intp) % AZ_CELLS
    cell_el = np.clip(np.floor(el).astype(np.intp), 0, EL_CELLS - 1)
    key = ((month * AZ_CELLS + cell_az) * EL_CELLS + cell_el) * 256 + cls
    uniq, inv = np.unique(key[lit], return_inverse=True)
    sel = np.nonzero(lit)[0]
    n = uniq.size
    energy = np.bincount(inv, weights=bn[sel] * STEP_S, minlength=n)
    horizontal = np.bincount(
        inv, weights=bn[sel] * np.sin(np.radians(el[sel])) * STEP_S, minlength=n
    )
    sun_h = np.bincount(inv, weights=sunny[sel] * STEP_S / 3600.0, minlength=n)
    dur = np.bincount(inv, minlength=n) * STEP_S / 3600.0
    entry_month = (uniq // 256 // EL_CELLS // AZ_CELLS).astype(np.intp)
    entry_az = (uniq // 256 // EL_CELLS % AZ_CELLS).astype(np.intp)
    entry_el = (uniq // 256 % EL_CELLS).astype(np.intp)
    out = []
    for m in range(1, 13):
        e = entry_month == m
        in_month = keep & (month == m)
        out.append(
            MonthBin(
                month=m,
                days=int(complete[month_of_day == m].sum()),
                az_cell=entry_az[e],
                el_cell=entry_el[e],
                beam_energy=energy[e],
                horizontal_energy=horizontal[e],
                sun_hours=sun_h[e],
                duration_hours=dur[e],
                sky_energy=float((sky[in_month] * STEP_S).sum()),
                ground_energy=float((gr[in_month] * STEP_S).sum()),
            )
        )
    return tuple(out)


def build_month_bins(
    hours: Sequence[HourInput], sun: SunPositions, tz: str
) -> tuple[MonthBin, ...]:
    """Month bins of dated archive hours (items 2-4 of the radiation chain, then binned by month).

    `tz` is the household time zone: a month and a day are local. `sun` is T11's
    `sun_positions_for_hours` of the same hours."""
    return month_bins_from_substeps(substep_radiation(hours, sun), tz)


def _transfer(room: Room, points: Arr, az_c: Arr, el_c: Arr) -> Arr:
    """(points, cells): sum over windows of beam visibility x beam transmittance at cell centres."""
    out = np.zeros((len(points), az_c.size))
    s = sun_vector(az_c, el_c, room.rotation_deg)
    for win in room.windows:
        cos = np.clip(incidence_cos(win, s[:, 0], s[:, 1]), 0.0, 1.0)
        cols = np.nonzero((cos > geometry.BEAM_EPS) & (el_c > 0.0))[0]
        if cols.size == 0:
            continue
        tau = beam_transmittance(win.glazing, win.glazed_fraction, np.degrees(np.arccos(cos[cols])))
        for lo in range(0, len(points), K.POINT_CHUNK):
            p = points[lo : lo + K.POINT_CHUNK]
            vis = beam_visible(
                room, win, p[:, 0, None], p[:, 1, None], p[:, 2, None], az_c[cols], el_c[cols]
            )
            out[lo : lo + len(p)][:, cols] += vis * tau
    return out


def _diffuse_factors(room: Room, points: Arr) -> tuple[Arr, Arr]:
    """Sky and ground factors (transmittance included) of each point on the level plane."""
    up = np.array([[0.0, 0.0, 1.0]])
    sky, ground = np.zeros(len(points)), np.zeros(len(points))
    for win in room.windows:
        td = diffuse_transmittance(win.glazing, win.glazed_fraction)
        for k, p in enumerate(points):
            sk, gr = window_view_factors(room, win, (float(p[0]), float(p[1]), float(p[2])), up)
            sky[k] += td * sk[0]
            ground[k] += td * gr[0]
    return sky, ground


def evaluate_points(
    room: Room,
    points: Sequence[tuple[float, float, float]] | Arr,
    month_bins: Sequence[MonthBin],
    *,
    room_table: RoomTable | None = None,
) -> PointMonths:
    """Mean level-plane DLI, direct-sun hours and exceedance hours of each point in each month.

    `points` are room-frame (x, y, canopy height). The room-reflected term is the same for every
    point of the room and comes from the room table (built here unless given)."""
    pts = np.asarray(points, dtype=float).reshape(-1, 3)
    for x, y, z in pts:
        validate_position(room.frame, float(x), float(y), float(z))
    bins = sorted(month_bins, key=lambda b: b.month)
    if [b.month for b in bins] != list(range(1, 13)):
        raise ValueError("month bins must hold months 1 to 12")
    table = room_table or build_room_table(room)
    cell_key = np.concatenate([b.az_cell * EL_CELLS + b.el_cell for b in bins])
    cells, inverse = np.unique(cell_key, return_inverse=True)
    transfer = _transfer(room, pts, (cells // EL_CELLS) + 0.5, (cells % EL_CELLS) + 0.5)
    sky_f, ground_f = _diffuse_factors(room, pts)
    n = len(pts)
    dli, sun, exc = np.zeros((n, 12)), np.zeros((n, 12)), np.zeros((n, 12, 3))
    start = 0
    for b in bins:
        cols = inverse[start : start + b.az_cell.size]
        start += b.az_cell.size
        if b.days == 0:
            continue
        t = transfer[:, cols]
        phi_beam = float((b.beam_energy * table.beam_area[b.az_cell, b.el_cell]).sum())
        reflected = reflected_irradiance(
            table.flux,
            phi_beam,
            b.sky_energy * table.sky_area,
            np.pi * b.ground_energy * table.ground_area,
        )
        total = (
            t @ b.horizontal_energy
            + sky_f * b.sky_energy
            + ground_f * np.pi * b.ground_energy
            + reflected
        )
        m = b.month - 1
        dli[:, m] = total / 1e6 / b.days
        sun[:, m] = (t > 0.0) @ b.sun_hours / b.days
        flux = t * (b.horizontal_energy / (b.duration_hours * 3600.0))
        for k, thr in enumerate(K.EXCEEDANCE_THRESHOLDS_UMOL):
            exc[:, m, k] = (flux > thr) @ b.duration_hours / b.days
    return PointMonths(dli, sun, exc)

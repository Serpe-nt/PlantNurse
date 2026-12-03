"""Direct visibility of the sun through a window: reveal, obstruction profile and overhang."""

from __future__ import annotations

import numpy as np
from numpy.typing import ArrayLike, NDArray

from plantnurse.light import constants as C
from plantnurse.light.frame import Room, Window, obstruction_at, sun_vector

Arr = NDArray[np.float64]
BoolArr = NDArray[np.bool_]


def wall_distance(room: Room, win: Window, x: ArrayLike, y: ArrayLike) -> Arr:
    """Distance of room points (x, y) from the window's wall line along the inward normal."""
    nx, ny = win.normal
    line = {(0.0, 1.0): room.depth_m, (1.0, 0.0): room.width_m}.get((nx, ny), 0.0)
    return np.asarray(line - (np.asarray(x, float) * nx + np.asarray(y, float) * ny))


def along_coordinate(win: Window, x: ArrayLike, y: ArrayLike) -> Arr:
    ex, ey = win.along
    return np.asarray(np.asarray(x, float) * ex + np.asarray(y, float) * ey)


def incidence_cos(win: Window, sx: ArrayLike, sy: ArrayLike) -> Arr:
    """Cosine of the incidence angle on the glass: sun vector . outward normal."""
    nx, ny = win.normal
    return np.asarray(np.asarray(sx, float) * nx + np.asarray(sy, float) * ny)


def _in_rect(u: Arr, z: Arr, win: Window) -> BoolArr:
    u1, u2 = win.u_range
    z1, z2 = win.z_range
    e = C.BEAM_EPS
    return (u >= u1 - e) & (u <= u2 + e) & (z >= z1 - e) & (z <= z2 + e)


def overhang_blocked(
    win: Window, uq: ArrayLike, zq: ArrayLike, sn: ArrayLike, su: ArrayLike, sz: ArrayLike
) -> BoolArr:
    """Rays leaving the outer opening at (uq, zq) that the overhang stops.

    The ray rises to the slab height after (h - z) / sz of path; its outward travel past the
    outer face, sn x that path, must stay inside the slab reach (depth from the wall line minus
    the reveal) and its lateral position inside the slab's width."""
    uq, zq, sn, su, sz = (np.asarray(a, float) for a in (uq, zq, sn, su, sz))
    shape = np.broadcast_shapes(uq.shape, zq.shape, sn.shape, su.shape, sz.shape)
    over = win.overhang
    if over is None:
        return np.zeros(shape, dtype=bool)
    reach = over.depth_m - win.reveal_m
    if reach <= 0:
        return np.zeros(shape, dtype=bool)
    rising = sz > C.BEAM_EPS
    t = (over.height_m - zq) / np.where(rising, sz, 1.0)
    lat = uq + t * su
    u1, u2 = win.u_range
    m = C.OVERHANG_SIDE_MARGIN_M
    return np.asarray(
        rising & (zq < over.height_m) & (t * sn <= reach) & (lat >= u1 - m) & (lat <= u2 + m)
    )


def beam_visible(
    room: Room,
    win: Window,
    x: ArrayLike,
    y: ArrayLike,
    z: ArrayLike,
    azimuth_deg: ArrayLike,
    elevation_deg: ArrayLike,
) -> BoolArr:
    """True where a ray from (x, y, z) toward the sun passes the window.

    Needs the sun up and in front of the wall, the inner and the outer face, an elevation above
    the obstruction profile at the sun's azimuth, and a miss of the overhang. Arguments broadcast."""
    az = np.asarray(azimuth_deg, float)
    el = np.asarray(elevation_deg, float)
    s = sun_vector(az, el, room.rotation_deg)
    sx, sy, sz = s[..., 0], s[..., 1], s[..., 2]
    ex, ey = win.along
    sn = incidence_cos(win, sx, sy)
    su = sx * ex + sy * ey
    d = wall_distance(room, win, x, y)
    u = along_coordinate(win, x, y)
    z = np.asarray(z, float)
    facing = (sn > C.BEAM_EPS) & (el > 0) & (d >= -C.BEAM_EPS)
    snz = np.where(facing, sn, 1.0)
    ti, to = d / snz, (d + win.reveal_m) / snz
    ui, zi = u + ti * su, z + ti * sz
    uo, zo = u + to * su, z + to * sz
    clear = el > obstruction_at(win.obstruction_deg, az)
    return np.asarray(
        facing
        & clear
        & _in_rect(ui, zi, win)
        & _in_rect(uo, zo, win)
        & ~overhang_blocked(win, uo, zo, sn, su, sz)
    )


def lit_areas(win: Window, sx: ArrayLike, sy: ArrayLike, sz: ArrayLike) -> tuple[Arr, Arr]:
    """(reveal-lit area, area also clear of the overhang) in m2 of the inner opening for a
    parallel beam along the room-frame unit vectors (sx, sy, sz) toward the sun.

    Obstruction is a property of the direction and is applied by the caller."""
    sx, sy, sz = np.broadcast_arrays(*(np.asarray(a, float) for a in (sx, sy, sz)))
    shape = sx.shape
    sx, sy, sz = sx.reshape(-1), sy.reshape(-1), sz.reshape(-1)
    ex, ey = win.along
    sn = incidence_cos(win, sx, sy)
    su = sx * ex + sy * ey
    valid = sn > C.BEAM_EPS
    snz = np.where(valid, sn, 1.0)
    shu, shz = win.reveal_m * su / snz, win.reveal_m * sz / snz
    u1, u2 = win.u_range
    z1, z2 = win.z_range
    lo_u, hi_u = u1 + np.maximum(shu, 0.0), u2 + np.minimum(shu, 0.0)
    lo_z, hi_z = z1 + np.maximum(shz, 0.0), z2 + np.minimum(shz, 0.0)
    wu, wz = np.clip(hi_u - lo_u, 0.0, None), np.clip(hi_z - lo_z, 0.0, None)
    lit = np.where(valid, wu * wz, 0.0)
    clear = lit.copy()
    over = win.overhang
    if over is None or over.depth_m <= win.reveal_m:
        return lit.reshape(shape), clear.reshape(shape)
    idx = np.nonzero((lit > 0) & (sz > C.BEAM_EPS))
    if idx[0].size == 0:
        return lit.reshape(shape), clear.reshape(shape)
    nz = C.OVERHANG_Z_SAMPLES
    f = (np.arange(nz) + 0.5) / nz
    lz, hz, lu, hu = lo_z[idx][:, None], hi_z[idx][:, None], lo_u[idx][:, None], hi_u[idx][:, None]
    s_n, s_u, s_z = snz[idx][:, None], su[idx][:, None], sz[idx][:, None]
    # only the band of Q heights inside the slab's reach can be blocked: sample just that band
    reach = over.depth_m - win.reveal_m
    band_lo = np.maximum(lz, over.height_m - reach * s_z / s_n)
    band_hi = np.minimum(hz, over.height_m)
    zq = band_lo + f[None, :] * np.clip(band_hi - band_lo, 0.0, None)
    dz = np.clip(band_hi - band_lo, 0.0, None) / nz
    t = (over.height_m - zq) / s_z
    m = C.OVERHANG_SIDE_MARGIN_M
    # a ray from Q is blocked when it is below the slab, inside its reach, and Q's lateral
    # position (shifted by the path to the slab) lies inside the slab's width
    lo = np.maximum(lu, u1 - m - t * s_u)
    hi = np.minimum(hu, u2 + m - t * s_u)
    in_reach = (zq < over.height_m) & (t * s_n <= over.depth_m - win.reveal_m)
    blocked = np.where(in_reach, np.clip(hi - lo, 0.0, None), 0.0) * dz
    clear[idx] = lit[idx] - blocked.sum(axis=1)
    return lit.reshape(shape), clear.reshape(shape)


def opening_lit_fraction(win: Window, direction: tuple[float, float, float]) -> float:
    """Share of the inner opening's area through which a beam along `direction` (room-frame unit
    vector toward the sun) also passes the outer opening (reveal only)."""
    lit, _ = lit_areas(win, *direction)
    return float(lit / win.area)


def direct_visibility_grid(room: Room, win: Window, point: tuple[float, float, float]) -> BoolArr:
    """Visibility of the window from one point over the 1 degree sun grid (azimuth x elevation)."""
    az, el = sun_grid_centres()
    return beam_visible(room, win, point[0], point[1], point[2], az[:, None], el[None, :])


def sun_grid_centres() -> tuple[Arr, Arr]:
    az = np.arange(C.SUN_GRID_AZIMUTH_CELLS, dtype=float) + 0.5
    el = np.arange(C.SUN_GRID_ELEVATION_CELLS, dtype=float) + 0.5
    return az, el

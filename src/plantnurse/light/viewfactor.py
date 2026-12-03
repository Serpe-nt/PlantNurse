"""Sky and ground seen through a window, and the room's entering sky and ground areas."""

from __future__ import annotations

import numpy as np
from numpy.typing import ArrayLike, NDArray

from plantnurse.light import constants as C
from plantnurse.light.frame import Room, Window, compass_azimuth, obstruction_at
from plantnurse.light.visibility import (
    along_coordinate,
    lit_areas,
    overhang_blocked,
    wall_distance,
)

Arr = NDArray[np.float64]


def _graded(lo: float, hi: float, d: float, n: int) -> tuple[Arr, Arr]:
    """Cell centres and widths over [lo, hi] (offsets from the receiver's foot point), uniform in
    asinh(offset / d): fine near the foot point, where the integrand peaks at scale d, and
    proportionally coarser far away."""
    t_lo, t_hi = np.arcsinh(lo / d), np.arcsinh(hi / d)
    dt = (t_hi - t_lo) / n
    t = t_lo + (np.arange(n) + 0.5) * dt
    return d * np.sinh(t), d * np.cosh(t) * dt


def window_view_factors(
    room: Room,
    win: Window,
    point: tuple[float, float, float],
    normals: ArrayLike,
) -> tuple[Arr, Arr]:
    """Raw (transmittance 1) sky and ground view factors of one window for planes through `point`
    with the given unit normals (shape (k, 3)).

    The visible part of the window (inner opening, and the outer opening projected from the
    receiver) is an axis-aligned rectangle in the window plane, integrated on a grid graded
    toward the receiver's foot point. The grid is split at the horizon, where sky turns into
    ground; every cell contributes d (n . R) dA / (pi |R|^4) for the ray R to its centre."""
    nrm = np.atleast_2d(np.asarray(normals, float))
    sky, ground = np.zeros(len(nrm)), np.zeros(len(nrm))
    x, y, z = point
    d = float(wall_distance(room, win, x, y))
    if d < C.VIEW_ON_WALL_M:
        return sky, ground
    d = max(d, C.VIEW_MIN_DISTANCE_M)
    u0 = float(along_coordinate(win, x, y))
    r = win.reveal_m
    k = d / (d + r)
    u1, u2 = win.u_range
    z1, z2 = win.z_range
    lo_u, hi_u = max(u1, u0 + (u1 - u0) * k), min(u2, u0 + (u2 - u0) * k)
    lo_z, hi_z = max(z1, z + (z1 - z) * k), min(z2, z + (z2 - z) * k)
    if hi_u <= lo_u or hi_z <= lo_z:
        return sky, ground
    nx, ny = win.normal
    ex, ey = win.along
    n_cells = C.VIEW_GRID_CELLS
    du, wu = _graded(lo_u - u0, hi_u - u0, d, n_cells)
    for z_a, z_b, upper in ((max(lo_z, z), hi_z, True), (lo_z, min(hi_z, z), False)):
        if z_b - z_a <= 1e-12:
            continue
        dv, wv = _graded(z_a - z, z_b - z, d, n_cells)
        uu, vv = du[:, None], dv[None, :]
        r2 = d * d + uu * uu + vv * vv
        weight = d * wu[:, None] * wv[None, :] / (np.pi * r2 * r2)
        rx, ry, rz = np.broadcast_arrays(d * nx + ex * uu, d * ny + ey * uu, vv)  # the ray R
        dot = np.clip(
            rx[..., None] * nrm[:, 0] + ry[..., None] * nrm[:, 1] + rz[..., None] * nrm[:, 2],
            0.0,
            None,
        )
        flux = weight[..., None] * dot
        if not upper:
            ground += flux.sum(axis=(0, 1))
            continue
        norm = np.sqrt(r2)
        el = np.degrees(np.arcsin(np.clip(rz / norm, -1.0, 1.0)))
        az = compass_azimuth(room.rotation_deg, rx, ry)
        seen_sky = el > obstruction_at(win.obstruction_deg, az)
        if win.overhang is not None:
            s = d + r
            seen_sky = seen_sky & ~overhang_blocked(
                win,
                u0 + uu * s / d,
                z + vv * s / d,
                d / norm,
                uu / norm,
                vv / norm,
            )
        sky += (flux * seen_sky[..., None]).sum(axis=(0, 1))
        ground += (flux * ~seen_sky[..., None]).sum(axis=(0, 1))
    return sky, ground


def diffuse_areas(room: Room, win: Window) -> tuple[float, float]:
    """Raw (transmittance 1) sky and ground areas in m2 entering through one window.

    Sky area = (1/pi) integral over the outward hemisphere of cos(theta_w) x the area of the
    opening through which that direction passes the reveal, above the obstruction profile and
    clear of the overhang. An unobstructed vertical opening without reveal gives area / 2.
    Everything else (below the horizon, obstructed, under the overhang) is ground."""
    step = C.DIFFUSE_DIRECTION_STEP_DEG
    ang = np.radians(np.arange(-90.0 + step / 2.0, 90.0, step))
    a, e = ang[:, None], ang[None, :]
    cn, cu, cz = np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e) + 0.0 * a
    nx, ny = win.normal
    ex, ey = win.along
    sx, sy = nx * cn + ex * cu, ny * cn + ey * cu
    weight = cn * np.cos(e) * np.radians(step) ** 2 / np.pi
    lit, clear = lit_areas(win, sx, sy, cz)
    el = np.degrees(e) + 0.0 * a
    seen_sky = (el > 0) & (
        el > obstruction_at(win.obstruction_deg, compass_azimuth(room.rotation_deg, sx, sy))
    )
    sky = float((weight * clear * seen_sky).sum())
    ground = float((weight * (lit - clear * seen_sky)).sum())
    return sky, ground

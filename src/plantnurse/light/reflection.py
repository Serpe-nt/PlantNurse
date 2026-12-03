"""Light reflected around the room: the split-flux coefficients (room-wide additive term)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from plantnurse.light import constants as C
from plantnurse.light.frame import Room


@dataclass(frozen=True)
class SplitFlux:
    r_fw: float  # floor + wall below the mean window mid-height (receives sun and sky light)
    r_cw: float  # ceiling + wall above it (receives the upward ground light)
    surface_m2: float  # S: floor, ceiling, walls, window openings
    r_mean: float  # area-weighted mean reflectance of all of it


def split_flux_coefficients(room: Room) -> SplitFlux:
    w, d, h = room.width_m, room.depth_m, room.height_m
    perimeter = 2.0 * (w + d)
    floor_a = ceil_a = w * d
    rho_w, rho_o = room.wall_reflectance, C.WINDOW_OPENING_REFLECTANCE
    wins = room.windows
    z_mid = (
        float(np.clip(np.mean([x.sill_m + x.height_m / 2.0 for x in wins]), 0, h))
        if wins
        else h / 2.0
    )
    open_total = sum(x.area for x in wins)
    open_low = sum(x.width_m * float(np.clip(z_mid - x.sill_m, 0.0, x.height_m)) for x in wins)
    open_up = open_total - open_low
    low_wall = perimeter * z_mid
    up_wall = perimeter * (h - z_mid)
    r_fw = (C.FLOOR_REFLECTANCE * floor_a + rho_w * (low_wall - open_low) + rho_o * open_low) / (
        floor_a + low_wall
    )
    r_cw = (C.CEILING_REFLECTANCE * ceil_a + rho_w * (up_wall - open_up) + rho_o * open_up) / (
        ceil_a + up_wall
    )
    total = floor_a + ceil_a + perimeter * h
    wall_net = perimeter * h - open_total
    r_mean = (
        C.FLOOR_REFLECTANCE * floor_a
        + C.CEILING_REFLECTANCE * ceil_a
        + rho_w * wall_net
        + rho_o * open_total
    ) / total
    return SplitFlux(r_fw, r_cw, total, r_mean)


def reflected_irradiance(
    flux: SplitFlux, phi_beam: float, phi_sky: float, phi_ground: float
) -> float:
    """E = (phi_beam R_fw + phi_sky R_fw + phi_ground R_cw) / (S (1 - R_mean)), W/m2 for W in."""
    return (phi_beam * flux.r_fw + phi_sky * flux.r_fw + phi_ground * flux.r_cw) / (
        flux.surface_m2 * (1.0 - flux.r_mean)
    )

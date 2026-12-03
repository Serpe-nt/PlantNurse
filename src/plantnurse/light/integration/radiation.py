"""Hourly radiation to sub-steps: renormalised beam, anisotropic sky split, photon conversion.

Pure functions over plain data. Input hours are preceding-hour means stamped with the UTC hour end.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np
from numpy.typing import NDArray

from plantnurse.light import SunPositions
from plantnurse.light import constants as geometry
from plantnurse.light.integration import constants as K

Arr = NDArray[np.float64]
SUBSTEPS = geometry.SUBSTEPS_PER_HOUR
STEP_S = geometry.SUBSTEP_MINUTES * 60.0


def flat(a: Arr) -> Arr:
    """A float array as one row-major vector of sub-steps."""
    return np.ascontiguousarray(a, dtype=float).reshape(-1)


@dataclass(frozen=True)
class HourInput:
    """One hour of weather: means over the hour that ends at `hour_end` (UTC, aware)."""

    hour_end: datetime
    beam_horizontal: float  # W/m2, Open-Meteo direct_radiation
    diffuse_horizontal: float  # W/m2, diffuse_radiation (DHI)
    albedo: float  # ground reflectance 0..1 (T20 chooses it)


@dataclass(frozen=True, eq=False)
class SubstepRadiation:
    """Sub-step radiation in photon units, shaped (hours, 12). Feeds the T11 tables unchanged."""

    hour_ends: tuple[datetime, ...]
    azimuth_deg: Arr
    elevation_deg: Arr  # apparent
    e0n: Arr
    dni: Arr  # W/m2, renormalised and capped; before the circumsolar share
    dhi: Arr  # W/m2, input DHI plus the beam energy the cap removed
    anisotropy: Arr  # A in [0, 1]
    beam_normal_photon: Arr  # umol/m2/s: 2.0 DNI + 2.35 A DHI / sin(el)
    sky_horizontal_photon: Arr  # umol/m2/s: 2.35 (1 - A) DHI
    ground_radiance_photon: Arr  # umol/m2/s/sr: albedo (2.0 DNI sin(el) + 2.35 DHI) / pi

    @property
    def shape(self) -> tuple[int, int]:
        return self.elevation_deg.shape

    def midpoints_ns(self) -> NDArray[np.int64]:
        """UTC midpoints of the sub-steps as ns since the epoch, shaped (hours, 12)."""
        ends = np.array(
            [int(h.astimezone(UTC).timestamp()) * 10**9 for h in self.hour_ends], dtype=np.int64
        )
        k = np.arange(SUBSTEPS)
        offset_s = (60 * 60 - STEP_S * (k + 0.5)).astype(np.int64)
        return ends[:, None] - offset_s[None, :] * 10**9


def sky_split(dni: Arr, dhi: Arr, e0n: Arr, elevation_deg: Arr) -> tuple[Arr, Arr, Arr]:
    """(anisotropy A, effective beam normal W/m2, isotropic sky horizontal W/m2).

    A = DNI / E0n clamped to [0, 1], and 0 below the cut-off elevation, where dividing by sin(el)
    would blow up. Effective beam = DNI + A DHI / sin(el); isotropic remainder = (1 - A) DHI."""
    el = np.asarray(elevation_deg, float)
    sin_el = np.sin(np.radians(el))
    ok = el >= K.ANISOTROPY_MIN_ELEVATION_DEG
    ratio = np.divide(dni, e0n, out=np.zeros(np.shape(dni)), where=np.asarray(e0n) > 0)
    a = np.where(ok, np.clip(ratio, 0.0, 1.0), 0.0)
    circum = np.where(ok, a * dhi / np.where(ok, sin_el, 1.0), 0.0)
    return a, dni + circum, (1.0 - a) * dhi


def renormalise(beam_horizontal: Arr, dhi: Arr, elevation_deg: Arr, e0n: Arr) -> tuple[Arr, Arr]:
    """(sub-step DNI, hour DHI) for hours shaped (n,), sub-step arrays shaped (n, 12).

    S = mean over the sub-steps of max(sin el, 0); DNI = B / S for every sub-step with the sun up,
    capped at E0n. The horizontal beam energy the cap removes is added to the hour's DHI, so the
    hour's horizontal energy is kept, also at sunrise and sunset."""
    up = elevation_deg > 0.0
    sin_up = np.where(up, np.sin(np.radians(elevation_deg)), 0.0)
    s = sin_up.mean(axis=1)
    usable = (beam_horizontal > 0.0) & (s > 0.0)
    raw = np.where(usable, beam_horizontal / np.where(s > 0.0, s, 1.0), 0.0)[:, None]
    dni = np.where(up, np.minimum(raw, e0n), 0.0)
    removed = np.where(usable, beam_horizontal - (dni * sin_up).mean(axis=1), 0.0)
    return dni, (dhi + np.clip(removed, 0.0, None))[:, None]


def substep_radiation(hours: Sequence[HourInput], sun: SunPositions) -> SubstepRadiation:
    """Sub-step radiation of dated hours; `sun` is T11's `sun_positions_for_hours` of the same hours."""
    n = len(hours)
    for h in hours:
        if h.hour_end.tzinfo is None:
            raise ValueError("hour_end must be timezone-aware")
        vals = (h.beam_horizontal, h.diffuse_horizontal, h.albedo)
        if not all(np.isfinite(v) for v in vals):
            raise ValueError("radiation values must be finite")
        if not 0.0 <= h.albedo <= 1.0:
            raise ValueError("albedo must be between 0 and 1")
    if sun.apparent_elevation_deg.shape != (n, SUBSTEPS):
        raise ValueError("sun positions do not match the hours")
    beam = np.clip([h.beam_horizontal for h in hours], 0.0, None).astype(float)
    diff = np.clip([h.diffuse_horizontal for h in hours], 0.0, None).astype(float)
    albedo = np.array([h.albedo for h in hours], dtype=float)
    el = sun.apparent_elevation_deg
    dni, dhi_hour = renormalise(beam, diff, el, sun.e0n)
    dhi = np.broadcast_to(dhi_hour, el.shape)
    a, beam_eff, sky_w = sky_split(dni, dhi, sun.e0n, el)
    sin_up = np.where(el > 0.0, np.sin(np.radians(el)), 0.0)
    circum_w = np.where(el >= K.ANISOTROPY_MIN_ELEVATION_DEG, beam_eff - dni, 0.0)
    ground = albedo[:, None] * (
        K.PHOTON_PER_JOULE_BEAM * dni * sin_up + K.PHOTON_PER_JOULE_DIFFUSE * dhi
    )
    return SubstepRadiation(
        hour_ends=tuple(h.hour_end.astimezone(UTC) for h in hours),
        azimuth_deg=sun.azimuth_deg,
        elevation_deg=el,
        e0n=sun.e0n,
        dni=dni,
        dhi=np.array(dhi),
        anisotropy=a,
        beam_normal_photon=K.PHOTON_PER_JOULE_BEAM * dni + K.PHOTON_PER_JOULE_DIFFUSE * circum_w,
        sky_horizontal_photon=K.PHOTON_PER_JOULE_DIFFUSE * sky_w,
        ground_radiance_photon=ground / np.pi,
    )

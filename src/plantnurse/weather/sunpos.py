"""Stored sun positions: one block per location, UTC year, sub-step scheme and model version.

Pure apart from the call into T11's solar wrapper. A year holds every hour stamped inside it
(hour_end from 1 January 00:00 UTC to 31 December 23:00 UTC), 12 sub-steps each.
"""

from __future__ import annotations

import io
import zlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import numpy as np
from numpy.typing import NDArray

from plantnurse.light import solar
from plantnurse.light.constants import SUBSTEPS_PER_HOUR

Arr = NDArray[np.float64]
HOUR = timedelta(hours=1)


def year_start(year: int) -> datetime:
    """The first hour_end of a year: 1 January 00:00 UTC."""
    return datetime(year, 1, 1, tzinfo=UTC)


@dataclass(frozen=True, eq=False)
class SunYear:
    """Sub-step sun positions for every hour of one UTC year; arrays are (hours, 12)."""

    year: int
    azimuth_deg: Arr  # compass degrees clockwise from north
    apparent_elevation_deg: Arr  # refracted; the sun is up when above 0
    e0n: Arr  # extraterrestrial normal irradiance, W/m2

    @property
    def hours(self) -> int:
        return int(self.azimuth_deg.shape[0])

    def index(self, hour_end: datetime) -> int:
        """Row of an hour_end inside this year."""
        i = int((hour_end - year_start(self.year)) / HOUR)
        if not 0 <= i < self.hours or year_start(self.year) + i * HOUR != hour_end:
            raise ValueError("hour is not a whole hour inside this year")
        return i

    def at(self, hour_end: datetime) -> tuple[Arr, Arr, Arr]:
        """(azimuth, apparent elevation, E0n) at the 12 sub-step midpoints of one hour."""
        i = self.index(hour_end)
        return self.azimuth_deg[i], self.apparent_elevation_deg[i], self.e0n[i]


def compute_year(latitude: float, longitude: float, elevation_m: float, year: int) -> SunYear:
    """Run T11's solar function once for every hour of the year."""
    start = year_start(year)
    n = int((year_start(year + 1) - start) / HOUR)
    sp = solar.sun_positions_for_hours(
        solar.Location(latitude, longitude, elevation_m), [start + i * HOUR for i in range(n)]
    )
    return SunYear(year, sp.azimuth_deg, sp.apparent_elevation_deg, sp.e0n)


def encode(sun: SunYear) -> bytes:
    """Compact and deterministic: float32 arrays stacked azimuth, elevation, E0n, zlib level 6."""
    buffer = io.BytesIO()
    stacked = np.stack([sun.azimuth_deg, sun.apparent_elevation_deg, sun.e0n]).astype("<f4")
    np.save(buffer, stacked, allow_pickle=False)
    return zlib.compress(buffer.getvalue(), 6)


def decode(year: int, blob: bytes) -> SunYear:
    stacked = np.load(io.BytesIO(zlib.decompress(blob)), allow_pickle=False).astype(np.float64)
    if stacked.ndim != 3 or stacked.shape[0] != 3 or stacked.shape[2] != SUBSTEPS_PER_HOUR:
        raise ValueError("stored sun positions have an unexpected shape")
    # float32 rounds an azimuth just under 360 up to 360; keep the contract range [0, 360)
    return SunYear(year, np.mod(stacked[0], 360.0), stacked[1], stacked[2])

"""Solar position (a thin pvlib wrapper) and the sub-step scheme."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pvlib
from numpy.typing import NDArray

from plantnurse.light import constants as C

Arr = NDArray[np.float64]


@dataclass(frozen=True)
class Location:
    latitude: float
    longitude: float
    elevation_m: float = 0.0


@dataclass(frozen=True, eq=False)
class SunPositions:
    azimuth_deg: Arr  # compass degrees clockwise from north
    apparent_elevation_deg: Arr  # refracted; used by every light calculation
    true_elevation_deg: Arr  # for closed-form checks only
    e0n: Arr  # extraterrestrial normal irradiance of the date, W/m2


def _utc_index(times: Sequence[datetime]) -> pd.DatetimeIndex:
    return (
        pd.DatetimeIndex(list(times)).tz_convert("UTC")
        if any(t.tzinfo for t in times)
        else pd.DatetimeIndex(list(times), tz="UTC")
    )


def solar_positions(location: Location, times_utc: Sequence[datetime]) -> SunPositions:
    """Sun position at each UTC instant (aware datetimes)."""
    for t in times_utc:
        if t.tzinfo is None:
            raise ValueError("times must be timezone-aware")
    idx = _utc_index(times_utc)
    if len(idx) == 0:
        empty = np.empty(0)
        return SunPositions(empty, empty, empty, empty)
    sp = pvlib.solarposition.get_solarposition(
        idx, location.latitude, location.longitude, altitude=location.elevation_m
    )
    e0n = pvlib.irradiance.get_extra_radiation(idx)
    return SunPositions(
        azimuth_deg=sp["azimuth"].to_numpy(dtype=float),
        apparent_elevation_deg=sp["apparent_elevation"].to_numpy(dtype=float),
        true_elevation_deg=sp["elevation"].to_numpy(dtype=float),
        e0n=np.asarray(e0n, dtype=float),
    )


def substep_times(hour_end: datetime) -> tuple[datetime, ...]:
    """Midpoints t - 57.5 min ... t - 2.5 min of the 12 sub-steps of the hour ending at t (UTC)."""
    if hour_end.tzinfo is None:
        raise ValueError("hour_end must be timezone-aware")
    end = hour_end.astimezone(UTC)
    step = C.SUBSTEP_MINUTES
    return tuple(end - timedelta(minutes=60 - step * (k + 0.5)) for k in range(C.SUBSTEPS_PER_HOUR))


def sun_positions_for_hours(location: Location, hour_ends: Sequence[datetime]) -> SunPositions:
    """Positions at every sub-step midpoint, arrays shaped (len(hour_ends), 12)."""
    flat = [t for h in hour_ends for t in substep_times(h)]
    sp = solar_positions(location, flat)
    shape = (len(hour_ends), C.SUBSTEPS_PER_HOUR)
    return SunPositions(
        sp.azimuth_deg.reshape(shape),
        sp.apparent_elevation_deg.reshape(shape),
        sp.true_elevation_deg.reshape(shape),
        sp.e0n.reshape(shape),
    )

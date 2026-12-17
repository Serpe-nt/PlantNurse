"""Sun path and single-spot timing: sub-step midpoints of a household-local date, the beam reaching a
point, and the pvlib transit. Geometry and sun positions only, so none of this needs the archive."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pvlib
from numpy.typing import NDArray

from plantnurse import light
from plantnurse.clock import local_to_utc
from plantnurse.domain.services import Location
from plantnurse.light.outdoor import OutdoorPoint, outdoor_visibility
from plantnurse.light.visibility import beam_visible

Arr = NDArray[np.float64]
HOUR = timedelta(hours=1)


@dataclass(frozen=True)
class DaySun:
    times: tuple[datetime, ...]  # sub-step midpoints of the local date, ascending (UTC)
    azimuth_deg: Arr
    elevation_deg: Arr  # apparent


def day_sun(location: Location, day: date) -> DaySun:
    """Sun at every sub-step midpoint whose household-local date is `day` (23 to 25 hours long)."""
    zone: tzinfo = ZoneInfo(location.time_zone)
    start = local_to_utc(day, time(0), zone)
    end = local_to_utc(day + timedelta(days=1), time(0), zone)
    first = start.replace(minute=0, second=0, microsecond=0) + HOUR
    ends: list[datetime] = []
    h = first
    while h - HOUR < end:
        ends.append(h)
        h += HOUR
    sun = light.sun_positions_for_hours(
        light.Location(location.latitude, location.longitude, location.elevation_m), ends
    )
    times = [t for h in ends for t in light.substep_times(h)]
    keep = np.array([start <= t < end for t in times])
    return DaySun(
        tuple(t for t, k in zip(times, keep, strict=True) if k),
        sun.azimuth_deg.reshape(-1)[keep],
        sun.apparent_elevation_deg.reshape(-1)[keep],
    )


def beam_reaches_indoor(
    room: light.Room, x: float, y: float, z: float, sun: DaySun
) -> NDArray[np.bool_]:
    """Per sub-step: the sun is up and its beam passes at least one window to the point."""
    lit = np.zeros(len(sun.times), dtype=bool)
    for win in room.windows:
        lit |= beam_visible(room, win, x, y, z, sun.azimuth_deg, sun.elevation_deg)
    return lit & (sun.elevation_deg > 0.0)


def beam_reaches_outdoor(point: OutdoorPoint, sun: DaySun) -> NDArray[np.bool_]:
    visible = outdoor_visibility(point, sun.azimuth_deg, sun.elevation_deg)
    return (visible > 0.0) & (sun.elevation_deg > 0.0)


@dataclass(frozen=True)
class SunTimes:
    sunrise: datetime | None
    sunset: datetime | None
    solar_noon: datetime


def sun_times(location: Location, day: date) -> SunTimes:
    """Sunrise, sunset and solar noon (the pvlib transit) of a household-local date, in UTC.
    Sunrise and sunset are None in polar night and midnight sun."""
    # pvlib reads the date as a UTC day, so in zones 12 h or more from UTC (or with the transit near
    # UTC midnight) the transit can land on a neighbouring local date, and one local date can have
    # no transit at all. Ask for neighbouring UTC days until the transit lands on the requested date.
    zone = ZoneInfo(location.time_zone)
    found: list[tuple[int, SunTimes]] = []
    for k in (0, -1, 1):
        times = _spa_times(location, day + timedelta(days=k))
        off = (day - times.solar_noon.astimezone(zone).date()).days
        if off == 0:
            return times
        found.append((off, times))
    # shortcut: no candidate on the date (transit within seconds of UTC midnight); shift the nearest
    # one by whole days; the sun is back within seconds, sunrise and sunset within a minute or two.
    off, times = found[0]
    shift = timedelta(days=off)
    return SunTimes(
        times.sunrise + shift if times.sunrise else None,
        times.sunset + shift if times.sunset else None,
        times.solar_noon + shift,
    )


def _spa_times(location: Location, day: date) -> SunTimes:
    index = pd.DatetimeIndex([pd.Timestamp(day)]).tz_localize(
        location.time_zone, nonexistent="shift_forward", ambiguous=True
    )
    table = pvlib.solarposition.sun_rise_set_transit_spa(
        index, location.latitude, location.longitude
    )

    def instant(name: str) -> datetime | None:
        value = table[name].iloc[0]
        if pd.isna(value):
            return None
        stamp: pd.Timestamp = pd.Timestamp(value)  # pandas-stubs types Timestamp(<Any>) as Any
        # round in UTC: flooring a zoned stamp re-localises it and fails in a repeated DST hour
        return stamp.tz_convert("UTC").floor("us").to_pydatetime().astimezone(UTC)

    noon = instant("transit")
    assert noon is not None  # the transit exists at every latitude
    return SunTimes(instant("sunrise"), instant("sunset"), noon)

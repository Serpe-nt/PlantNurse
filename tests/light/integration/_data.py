"""Synthetic and pvlib-computed weather for the integration tests. No network."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import pvlib

from plantnurse.light import Location, SunPositions, sun_positions_for_hours
from plantnurse.light.integration import HourInput, SubstepRadiation, substep_radiation
from plantnurse.light.solar import substep_times

LOC_50N = Location(50.0, 8.0, 100.0)  # the contract fixture's site
LOC_50S = Location(-50.0, 8.0, 100.0)
LOC_78N = Location(78.0, 15.0, 0.0)
BERLIN = "Europe/Berlin"
LINKE = 3.0


def hour_ends(first_end: datetime, count: int) -> list[datetime]:
    return [first_end + timedelta(hours=i) for i in range(count)]


def utc(y: int, m: int, d: int, h: int = 0, mi: int = 0) -> datetime:
    return datetime(y, m, d, h, mi, tzinfo=UTC)


def around(day: date, margin_days: int = 1) -> list[datetime]:
    """Hour ends covering the UTC dates from day - margin to day + margin, inclusive."""
    first = utc(day.year, day.month, day.day) - timedelta(days=margin_days - 0) + timedelta(hours=1)
    return hour_ends(first, 24 * (2 * margin_days + 1))


def clear_sky_hours(
    location: Location,
    ends: list[datetime],
    albedo: float = 0.2,
    sun: SunPositions | None = None,
) -> tuple[list[HourInput], SunPositions]:
    """Hourly means of an Ineichen clear sky (Linke turbidity 3.0), sampled at the sub-step
    midpoints: the horizontal beam is the mean of DNI x sin(apparent elevation)."""
    sun = sun or sun_positions_for_hours(location, ends)
    flat_times = pd.DatetimeIndex([t for h in ends for t in substep_times(h)])
    site = pvlib.location.Location(
        location.latitude, location.longitude, altitude=location.elevation_m
    )
    cs = site.get_clearsky(flat_times, model="ineichen", linke_turbidity=LINKE)
    shape = (len(ends), 12)
    dni = cs["dni"].to_numpy().reshape(shape)
    dhi = cs["dhi"].to_numpy().reshape(shape)
    sin_el = np.sin(np.radians(np.clip(sun.apparent_elevation_deg, 0.0, None)))
    beam = (dni * sin_el).mean(axis=1)
    hours = [
        HourInput(h, float(b), float(d), albedo)
        for h, b, d in zip(ends, beam, dhi.mean(axis=1), strict=True)
    ]
    return hours, sun


def clear_day(location: Location, day: date) -> tuple[SubstepRadiation, list[HourInput]]:
    hours, sun = clear_sky_hours(location, around(day))
    return substep_radiation(hours, sun), hours


def three_years(location: Location) -> tuple[list[HourInput], SunPositions]:
    """2023-2025 hourly, a clear sky dimmed by a deterministic per-day cloud factor."""
    ends = hour_ends(utc(2023, 1, 1, 1), 24 * (365 * 3 + 1))
    hours, sun = clear_sky_hours(location, ends)
    out = []
    for h in hours:
        day = int(h.hour_end.timestamp() // 86400)
        r = (np.sin(day * 12.9898) * 43758.5453) % 1.0
        f = 0.15 + 0.85 * r  # 0.15 .. 1.0 of the clear beam
        out.append(
            HourInput(
                h.hour_end, h.beam_horizontal * f**2, h.diffuse_horizontal * (0.5 + 0.5 * f), 0.2
            )
        )
    return out, sun

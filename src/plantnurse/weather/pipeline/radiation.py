"""Weather to sub-step radiation: the adapter between T20's readers and T15's pure functions.

Weather and sun positions are read only through `weather.store` and T20's `SunPositions`. The
archive's sub-step radiation and month bins are kept in memory by archive revision, so profiles,
spot evaluations and heatmaps of one revision read the database once.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np

from plantnurse.domain.services import Location
from plantnurse.light import SunPositions
from plantnurse.light import integration as li
from plantnurse.weather import store as weather_store
from plantnurse.weather.pipeline import constants as K
from plantnurse.weather.pipeline.tables import Db
from plantnurse.weather.sun import SunPositions as StoredSun
from plantnurse.weather.sunpos import HOUR, year_start

CACHE_ENTRIES = 2  # archive revisions kept in memory (the current one and the one before)


@dataclass(frozen=True)
class ArchiveState:
    """A complete archive: the newest complete UTC year is its revision."""

    revision: int
    first_year: int
    last_year: int


@dataclass
class ArchiveRadiation:
    """The archive of one location and revision as T15 inputs."""

    hours: tuple[li.HourInput, ...]
    sun: SunPositions
    sub: li.SubstepRadiation
    first_hour_end: datetime
    last_hour_end: datetime
    _bins: dict[str, tuple[li.MonthBin, ...]] = field(default_factory=dict)

    @property
    def interval(self) -> tuple[datetime, datetime]:
        """UTC bounds that hold every sub-step midpoint of the archive."""
        return self.first_hour_end - HOUR, self.last_hour_end + HOUR


def hour_inputs(rows: Sequence[weather_store.HourlyInput]) -> list[li.HourInput]:
    return [
        li.HourInput(r.hour_end, r.beam_horizontal, r.diffuse_horizontal, r.albedo) for r in rows
    ]


class WeatherInputs:
    def __init__(self, db: Db, sun: StoredSun) -> None:
        self._db = db
        self._sun = sun
        self._archives: dict[tuple[object, ...], ArchiveRadiation] = {}
        self._lock = asyncio.Lock()

    async def archive_state(self, location: Location) -> ArchiveState | None:
        """None until the archive holds its three complete years."""
        async with self._db.session() as session:
            held = await weather_store.archive_years_held(session, location.id)
        if len(held) < K.ARCHIVE_YEARS:
            return None
        return ArchiveState(held[-1], held[0], held[-1])

    async def sun_positions(
        self, location: Location, hour_ends: Sequence[datetime]
    ) -> SunPositions:
        """Positions at the sub-steps of each hour, from the stored sun years (computed once)."""
        n = len(hour_ends)
        az, el, e0n = np.zeros((n, 12)), np.zeros((n, 12)), np.zeros((n, 12))
        years = {h.year for h in hour_ends}
        blocks = {
            y: await self._sun.ensure(
                location.id, location.latitude, location.longitude, location.elevation_m, y
            )
            for y in sorted(years)
        }
        for i, h in enumerate(hour_ends):
            az[i], el[i], e0n[i] = blocks[h.year].at(h)
        return SunPositions(az, el, el, e0n)

    async def hours(
        self,
        location: Location,
        start: datetime,
        end: datetime,
        *,
        include_forecast: bool = False,
    ) -> li.SubstepRadiation | None:
        """Sub-step radiation of the synced hours with hour_end in (start, end]; None when there are none."""
        async with self._db.session() as session:
            rows = await weather_store.hourly_inputs(
                session,
                location.id,
                start,
                end,
                source="recent",
                include_forecast=include_forecast,
            )
        if not rows:
            return None
        hours = hour_inputs(rows)
        sun = await self.sun_positions(location, [h.hour_end for h in hours])
        return await asyncio.to_thread(li.substep_radiation, hours, sun)

    async def archive(self, location: Location, state: ArchiveState) -> ArchiveRadiation:
        key = (
            location.id,
            location.latitude,
            location.longitude,
            location.elevation_m,
            state.revision,
            state.first_year,
            li.model_key(),
        )
        async with self._lock:
            found = self._archives.get(key)
            if found is not None:
                return found
            start = year_start(state.first_year) - HOUR  # hour_end of the first hour is 00:00
            end = year_start(state.last_year + 1) - HOUR
            async with self._db.session() as session:
                rows = await weather_store.hourly_inputs(
                    session, location.id, start, end, source="archive"
                )
            hours = hour_inputs(rows)
            if not hours:
                raise LookupError("the archive holds no hours")
            sun = await self.sun_positions(location, [h.hour_end for h in hours])
            sub = await asyncio.to_thread(li.substep_radiation, hours, sun)
            archive = ArchiveRadiation(
                tuple(hours), sun, sub, hours[0].hour_end, hours[-1].hour_end
            )
            while len(self._archives) >= CACHE_ENTRIES:
                self._archives.pop(next(iter(self._archives)))
            self._archives[key] = archive
            return archive

    async def month_bins(
        self, archive: ArchiveRadiation, time_zone: str
    ) -> tuple[li.MonthBin, ...]:
        bins = archive._bins.get(time_zone)
        if bins is None:
            bins = await asyncio.to_thread(li.month_bins_from_substeps, archive.sub, time_zone)
            archive._bins[time_zone] = bins
        return bins

    @staticmethod
    def pad(start: datetime, end: datetime) -> tuple[datetime, datetime]:
        return start - timedelta(days=K.INTERVAL_PAD_DAYS), end + timedelta(
            days=K.INTERVAL_PAD_DAYS
        )

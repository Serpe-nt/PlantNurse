"""Sun positions computed once per location and year, then read from the database."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.clock import Clock
from plantnurse.weather import store, sunpos


class Db(Protocol):
    def transaction(self) -> AbstractAsyncContextManager[AsyncSession]: ...
    def session(self) -> AbstractAsyncContextManager[AsyncSession]: ...


class SunPositions:
    """Get-or-compute of a location's sun positions by UTC year.

    The first caller for a year computes it (off the event loop) and stores it; every later read,
    in this process or another, decodes the stored block. Nothing recomputes per plant or per day.
    """

    def __init__(self, db: Db, clock: Clock) -> None:
        self._db = db
        self._clock = clock
        self._locks: dict[tuple[int, int], asyncio.Lock] = {}

    async def read(self, location_id: int, year: int) -> sunpos.SunYear | None:
        async with self._db.session() as session:
            return await store.get_sun_year(session, location_id, year)

    async def ensure_stored(
        self, location_id: int, latitude: float, longitude: float, elevation_m: float, year: int
    ) -> None:
        """Make sure a year is stored; reads nothing back when it already is."""
        async with self._db.session() as session:
            if await store.sun_year_exists(session, location_id, year):
                return
        await self.ensure(location_id, latitude, longitude, elevation_m, year)

    async def ensure(
        self, location_id: int, latitude: float, longitude: float, elevation_m: float, year: int
    ) -> sunpos.SunYear:
        lock = self._locks.setdefault((location_id, year), asyncio.Lock())
        async with lock:
            found = await self.read(location_id, year)
            if found is not None:
                return found
            sun = await asyncio.to_thread(
                sunpos.compute_year, latitude, longitude, elevation_m, year
            )
            async with self._db.transaction() as session:
                await store.put_sun_year(session, location_id, sun, self._clock.now())
            return sun

    async def for_hours(
        self,
        location_id: int,
        latitude: float,
        longitude: float,
        elevation_m: float,
        hour_ends: Iterable[datetime],
    ) -> dict[datetime, tuple[sunpos.Arr, sunpos.Arr, sunpos.Arr]]:
        """(azimuth, apparent elevation, E0n) at the sub-steps of each hour, by hour_end."""
        wanted = list(hour_ends)
        years: dict[int, sunpos.SunYear] = {}
        for year in sorted({h.year for h in wanted}):
            years[year] = await self.ensure(location_id, latitude, longitude, elevation_m, year)
        return {h: years[h.year].at(h) for h in wanted}

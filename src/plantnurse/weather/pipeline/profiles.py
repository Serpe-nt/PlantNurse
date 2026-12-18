"""Monthly profiles: twelve months of level and tilted daily light, sun hours, exceedance hours and
peak per plant geometry (`light_monthly`).

Built by applying the plant's tables to every dated archive interval, totalling per day and then
averaging per calendar month (T15's `monthly_light`); the weather is never averaged first. A profile
is keyed by plant geometry hash, location, archive revision and T15's model key and is recomputed
only when that key changes.
"""

from __future__ import annotations

import asyncio
from collections.abc import Hashable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from plantnurse.clock import Clock
from plantnurse.domain.enums import HeightSource, UnavailableReason
from plantnurse.domain.errors import NotAvailable
from plantnurse.domain.events import LightUpdatedEvent
from plantnurse.domain.ids import LocationId, PlantId, RoomId
from plantnurse.domain.light_weather import ExceedanceHours, MonthLight, MonthlyProfile
from plantnurse.domain.services import Location
from plantnurse.events import EventBus
from plantnurse.light import integration as li
from plantnurse.weather.pipeline import store
from plantnurse.weather.pipeline.geometry import PlantGeometry
from plantnurse.weather.pipeline.radiation import ArchiveState, WeatherInputs
from plantnurse.weather.pipeline.tables import Db, TableCache


@dataclass(frozen=True)
class StoredProfile:
    months: tuple[li.MonthMeans, ...]  # 12, months 1..12 in order
    geometry_hash: str
    location_id: int
    archive_revision: int
    model_key: str
    computed_at: datetime

    @property
    def by_month(self) -> dict[int, li.MonthMeans]:
        return {m.month: m for m in self.months}


def encode_months(months: Sequence[li.MonthMeans]) -> list[dict[str, Any]]:
    return [
        {
            "month": m.month,
            "days": m.days,
            "dli_level": m.dli_level,
            "dli_tilted": m.dli_tilted,
            "sun_hours": m.sun_hours,
            "exceedance": list(m.exceedance),
            "max_peak": m.max_peak_umol,
        }
        for m in months
    ]


def decode_months(raw: Sequence[dict[str, Any]]) -> tuple[li.MonthMeans, ...]:
    out = []
    for m in raw:
        a, b, c = m["exceedance"]
        out.append(
            li.MonthMeans(
                month=m["month"],
                days=m["days"],
                dli_level=m["dli_level"],
                dli_tilted=m["dli_tilted"],
                sun_hours=m["sun_hours"],
                exceedance=(a, b, c),
                max_peak_umol=m["max_peak"],
            )
        )
    return tuple(out)


def exceedance_of(month: li.MonthMeans) -> ExceedanceHours:
    a, b, c = month.exceedance
    return ExceedanceHours(above_300=a, above_500=b, above_800=c)


def to_dto(
    plant_id: PlantId,
    profile: StoredProfile,
    state: ArchiveState,
    height_source: HeightSource,
) -> MonthlyProfile:
    season = li.growing_season(profile.by_month)
    return MonthlyProfile(
        plant_id=plant_id,
        months=tuple(
            MonthLight(
                month=m.month,
                dli_level=m.dli_level,
                dli_tilted=m.dli_tilted,
                sun_hours=m.sun_hours,
                exceedance=exceedance_of(m),
                max_peak_umol=m.max_peak_umol,
            )
            for m in profile.months
        ),
        brightest_months=season.months,
        growing_season_dli=season.dli_level,
        growing_season_tilted_dli=season.dli_tilted,
        geometry_hash=profile.geometry_hash,
        location_id=LocationId(profile.location_id),
        archive_revision=profile.archive_revision,
        archive_years=(state.first_year, state.last_year),
        model_key=profile.model_key,
        height_source=height_source,
        computed_at=profile.computed_at,
    )


class Profiles:
    """Get-or-build of monthly profiles."""

    def __init__(
        self,
        db: Db,
        clock: Clock,
        events: EventBus,
        tables: TableCache,
        inputs: WeatherInputs,
    ) -> None:
        self._db = db
        self._clock = clock
        self._events = events
        self._tables = tables
        self._inputs = inputs
        self._locks: dict[Hashable, asyncio.Lock] = {}

    async def stored(
        self, geo: PlantGeometry, location: Location, state: ArchiveState
    ) -> StoredProfile | None:
        key = (geo.hash, int(location.id), state.revision, li.model_key())
        async with self._db.session() as session:
            found = await store.get_monthly(session, key)
        if found is None:
            return None
        return StoredProfile(decode_months(found[0]), *key, found[1])

    async def stored_latest(self, geo: PlantGeometry, location: Location) -> StoredProfile | None:
        """The newest stored profile of the geometry at any archive revision, for a dormant plant
        (light-weather.md rule 22: answered from stored data, nothing new computed), whose profile
        stays valid when the archive rolls on after it was archived."""
        async with self._db.session() as session:
            found = await store.get_latest_monthly(
                session, geo.hash, int(location.id), li.model_key()
            )
        if found is None:
            return None
        revision, months, computed_at = found
        key = (geo.hash, int(location.id), revision, li.model_key())
        return StoredProfile(decode_months(months), *key, computed_at)

    async def profile(
        self,
        geo: PlantGeometry,
        location: Location,
        state: ArchiveState,
        *,
        plant_id: PlantId | None = None,
        room_id: RoomId | None = None,
        announce: date | None = None,
    ) -> StoredProfile:
        """The profile for the geometry, built and stored when its key has none. `announce` is the
        household date to name in a `light_updated` event for `plant_id` when a profile was built."""
        key = (geo.hash, int(location.id), state.revision, li.model_key())
        async with self._locks.setdefault(key, asyncio.Lock()):
            found = await self.stored(geo, location, state)
            if found is not None:
                return found
            plant_table, room_table = await self._tables.tables_of(geo, plant_id, room_id)
            archive = await self._inputs.archive(location, state)
            start, end = archive.interval
            interval = li.GeometryInterval(start, end, plant_table, room_table)
            means = await asyncio.to_thread(
                li.monthly_light, archive.sub, [interval], location.time_zone
            )
            if sorted(means) != list(range(1, 13)):
                raise NotAvailable(UnavailableReason.not_computed)  # the archive misses a month
            months = tuple(means[m] for m in range(1, 13))
            now = self._clock.now()
            async with self._db.transaction() as session:
                await store.put_monthly(session, key, encode_months(months), now)
                if announce is not None and plant_id is not None:
                    await self._events.emit(
                        session,
                        LightUpdatedEvent(
                            plant_ids=(plant_id,), local_date=announce, occurred_at=now
                        ),
                    )
            return StoredProfile(months, *key, now)

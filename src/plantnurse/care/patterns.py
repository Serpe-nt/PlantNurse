"""Room patterns: several plants of one room with signs at once (care-advisor.md section 2.3).

Computed when asked. Nothing is stored, and no event, occurrence or message is written.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import cast, get_args
from zoneinfo import ZoneInfo

from plantnurse.care import constants as k
from plantnurse.care.deps import Deps
from plantnurse.care.store import Store
from plantnurse.care.wording import pattern_text
from plantnurse.clock import local_date
from plantnurse.domain.care_advisor import RoomPattern, RoomPatternCause, StandingRisk
from plantnurse.domain.enums import Language, PlantStatus, RoomKind
from plantnurse.domain.errors import NotAvailable, NotFound
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.light_weather import Weather
from plantnurse.domain.services import Plant, Room

assert set(k.PATTERN_CAUSES) <= set(get_args(RoomPatternCause))
BAD = (PlantStatus.stressed, PlantStatus.critical)


@dataclass
class _Call:
    """What one room_patterns call reads once and shares between its rooms; nothing outlives the call."""

    zone: ZoneInfo
    first: date
    today: date
    since: datetime
    risks: tuple[StandingRisk, ...] | None = None
    heating: bool | None = None
    heating_read: bool = False


class Patterns:
    def __init__(self, deps: Deps, store: Store) -> None:
        self.d = deps
        self.s = store

    async def room_patterns(
        self, room_id: RoomId | None = None, lang: Language = Language.en
    ) -> tuple[RoomPattern, ...]:
        """One call reads each shared source once: the plants, the clock zone, the open risks, the heating season."""
        rooms = sorted(await self.d.inventory.rooms(), key=lambda r: r.id)
        if room_id is not None:
            rooms = [r for r in rooms if r.id == room_id]
            if not rooms:
                raise NotFound("room", room_id)
        rooms = [r for r in rooms if r.kind is not RoomKind.outdoor and r.outdoor is None]
        if not rooms:
            return ()
        by_room: dict[RoomId, list[Plant]] = {}
        for plant in await self.d.inventory.plants():  # archived plants are not listed
            if plant.placement is not None and not plant.outdoor:
                by_room.setdefault(plant.placement.room_id, []).append(plant)
        # a room with fewer plants than a pattern needs is never read per plant
        crowded = [r for r in rooms if len(by_room.get(r.id, ())) >= k.PATTERN_MIN_PLANTS]
        if not crowded:
            return ()
        call = await self._call()
        found = [await self._pattern(room, by_room[room.id], call, lang) for room in crowded]
        return tuple(p for p in found if p is not None)

    async def _call(self) -> _Call:
        zone = await self.d.zone()
        today = local_date(self.d.now(), zone)
        first = today - timedelta(days=k.PATTERN_WINDOW_DAYS - 1)
        return _Call(zone, first, today, datetime.combine(first, time.min, zone))

    async def _signs(self, plant: Plant, c: _Call) -> list[datetime]:
        """Instants of the plant's signs in the window: symptoms observed, status changes to stressed or critical."""
        signs = [
            s.observed_at
            for s in await self.d.health.symptoms(plant.id, since=c.since, include_closed=True)
        ]
        signs += [
            h.happened_at
            for h in await self.d.health.status_history(plant.id, since=c.since)
            if h.new_status in BAD
        ]
        return [at for at in signs if c.first <= at.astimezone(c.zone).date() <= c.today]

    async def _pattern(
        self, room: Room, plants: list[Plant], c: _Call, lang: Language
    ) -> RoomPattern | None:
        signed: dict[PlantId, datetime] = {}
        for left, plant in zip(range(len(plants), 0, -1), plants, strict=True):
            if len(signed) + left < k.PATTERN_MIN_PLANTS:
                break  # too few plants left to make a pattern: stop reading
            signs = await self._signs(plant, c)
            if signs:
                signed[plant.id] = min(signs)
        if len(signed) < k.PATTERN_MIN_PLANTS:
            return None
        cause = await self._cause(set(signed), c)
        return RoomPattern(
            room_id=room.id,
            plant_ids=tuple(sorted(signed)),
            since=local_date(min(signed.values()), c.zone),
            cause=cause,
            text=pattern_text(lang, cause),
        )

    async def _cause(self, plant_ids: set[PlantId], c: _Call) -> RoomPatternCause:
        """The most common of the four risk kinds among the plants with a sign (ties in the stated order)."""
        risks = [r for r in await self._open_risks(c) if r.plant_id in plant_ids]
        counts = {kind: sum(r.kind.value == kind for r in risks) for kind in k.PATTERN_CAUSES}
        best = max(counts.values())
        if best > 0:
            return cast(
                RoomPatternCause, next(kind for kind in k.PATTERN_CAUSES if counts[kind] == best)
            )
        weather = self.d.weather
        if weather is not None and await self._heating(weather, c):
            return "dry_heated_air"
        return "unknown"

    async def _open_risks(self, c: _Call) -> tuple[StandingRisk, ...]:
        if c.risks is None:
            c.risks = await self.s.open_risks_all()
        return c.risks

    async def _heating(self, weather: Weather, c: _Call) -> bool:
        """Heating season on; unavailable counts as off. Asked at most once per call."""
        if not c.heating_read:
            try:
                c.heating = (await weather.heating_season()).on
            except NotAvailable:
                c.heating = False
            c.heating_read = True
        return bool(c.heating)

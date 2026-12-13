"""Room patterns: several plants of one room with signs at once (care-advisor.md section 2.3).

Computed when asked. Nothing is stored, and no event, occurrence or message is written.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import cast, get_args

from plantnurse.care import constants as k
from plantnurse.care.deps import Deps
from plantnurse.care.store import Store
from plantnurse.care.wording import PATTERN_LEAD, PATTERN_TEXT
from plantnurse.domain.care_advisor import RoomPattern, RoomPatternCause
from plantnurse.domain.enums import PlantStatus, RoomKind
from plantnurse.domain.errors import NotAvailable, NotFound
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.services import Plant, Room

assert set(k.PATTERN_CAUSES) <= set(get_args(RoomPatternCause))
BAD = (PlantStatus.stressed, PlantStatus.critical)


class Patterns:
    def __init__(self, deps: Deps, store: Store) -> None:
        self.d = deps
        self.s = store

    async def room_patterns(self, room_id: RoomId | None = None) -> tuple[RoomPattern, ...]:
        rooms = sorted(await self.d.inventory.rooms(), key=lambda r: r.id)
        if room_id is not None:
            rooms = [r for r in rooms if r.id == room_id]
            if not rooms:
                raise NotFound("room", room_id)
        found = [await self._pattern(room) for room in rooms]
        return tuple(p for p in found if p is not None)

    async def _signs(self, plant: Plant) -> list[datetime]:
        """Instants of the plant's signs in the window: symptoms observed, status changes to stressed or critical."""
        zone = await self.d.zone()
        today = await self.d.today()
        first = today - timedelta(days=k.PATTERN_WINDOW_DAYS - 1)
        since = datetime.combine(first, time.min, zone)
        signs = [
            s.observed_at
            for s in await self.d.health.symptoms(plant.id, since=since, include_closed=True)
        ]
        signs += [
            h.happened_at
            for h in await self.d.health.status_history(plant.id, since=since)
            if h.new_status in BAD
        ]
        return [at for at in signs if first <= at.astimezone(zone).date() <= today]

    async def _pattern(self, room: Room) -> RoomPattern | None:
        if room.kind is RoomKind.outdoor or room.outdoor is not None:
            return None
        plants = [
            p
            for p in await self.d.inventory.plants_in_room(room.id)
            if p.archived_at is None and not p.outdoor
        ]
        signed: dict[PlantId, datetime] = {}
        for plant in plants:
            signs = await self._signs(plant)
            if signs:
                signed[plant.id] = min(signs)
        if len(signed) < k.PATTERN_MIN_PLANTS:
            return None
        cause = await self._cause(set(signed))
        return RoomPattern(
            room_id=room.id,
            plant_ids=tuple(sorted(signed)),
            since=await self.d.local(min(signed.values())),
            cause=cause,
            text=f"{PATTERN_LEAD} {PATTERN_TEXT[cause]}",
        )

    async def _cause(self, plant_ids: set[PlantId]) -> RoomPatternCause:
        """The most common of the four risk kinds among the plants with a sign (ties in the stated order)."""
        risks = [r for r in await self.s.open_risks_all() if r.plant_id in plant_ids]
        counts = {kind: sum(r.kind.value == kind for r in risks) for kind in k.PATTERN_CAUSES}
        best = max(counts.values())
        if best > 0:
            return cast(
                RoomPatternCause, next(kind for kind in k.PATTERN_CAUSES if counts[kind] == best)
            )
        weather = self.d.weather
        if weather is not None:
            try:
                if (await weather.heating_season()).on:
                    return "dry_heated_air"
            except NotAvailable:
                pass
        return "unknown"

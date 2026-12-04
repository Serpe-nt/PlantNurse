"""The facts of one plant, read through the services' protocols (committed data only)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from plantnurse.clock import local_date
from plantnurse.container import Container
from plantnurse.domain.ai import SpeciesKnowledge, SpeciesProfile
from plantnurse.domain.enums import EnvironmentKind, ProfileSource, WateringSensitivity
from plantnurse.domain.errors import NotFound
from plantnurse.domain.ids import MemberId, PlantId
from plantnurse.domain.services import (
    Care,
    CareEntry,
    CycleHistory,
    Diagnosis,
    EnvironmentEvent,
    Health,
    Household,
    Inventory,
    Plant,
    Reading,
    Users,
)
from plantnurse.engine.constants import RAIN_WINDOW

CYCLE_LIMIT = 1000  # every cycle of a household plant; the learned factor reads the last five


class Deps:
    """Looks protocols up on the container at call time; optional ones may be absent."""

    def __init__(self, container: Container) -> None:
        self.container = container

    def get[T](self, protocol: type[T]) -> T:
        return self.container.get(protocol)

    def opt[T](self, protocol: type[T]) -> T | None:
        return self.container.get(protocol) if self.container.has(protocol) else None

    def now(self) -> datetime:
        return self.container.clock.now()

    async def zone(self) -> ZoneInfo:
        household = self.opt(Household)
        name = (
            await household.time_zone() if household else self.container.settings.default_time_zone
        )
        return ZoneInfo(name)

    async def today(self) -> date:
        return local_date(self.now(), await self.zone())

    async def active_plants(self) -> tuple[Plant, ...]:
        return tuple(sorted(await self.get(Inventory).plants(), key=lambda p: p.id))

    async def active_plant_ids(self) -> tuple[PlantId, ...]:
        return tuple(p.id for p in await self.active_plants())


@dataclass(frozen=True)
class Facts:
    plant: Plant
    now: datetime
    today: date
    zone: ZoneInfo
    profile: SpeciesProfile | None  # the profile the plant's facts come from (generic when unknown)
    sensitivity: WateringSensitivity | None  # None: the unknown class (engine.md rule 12)
    cycles: tuple[CycleHistory, ...]  # newest first; voided and intake entries excluded
    start: CareEntry | None  # the cycle-starting watering
    readings: tuple[Reading, ...]  # the current cycle's non-voided readings, oldest first
    completed_cycles: int  # a cycle completes when the next cycle-starting watering is logged
    recently_upgraded: bool
    rain: tuple[EnvironmentEvent, ...]  # inferred rain in the last 24 hours
    diagnosis: Diagnosis | None
    names: Mapping[MemberId, str]
    dormant: bool
    intake: CareEntry | None  # the latest intake watering when the plant has no cycle

    @property
    def generic(self) -> bool:
        return self.sensitivity is None

    def who(self, member_id: MemberId | None) -> str:
        return self.names.get(member_id, "someone") if member_id is not None else "someone"


async def load_facts(deps: Deps, plant_id: PlantId, *, extra: Reading | None = None) -> Facts:
    """Everything the guards and the estimator read. `extra` is a reading not yet committed."""
    plant = await deps.get(Inventory).plant(plant_id)
    if plant.archived_at is not None:
        raise NotFound("plant", plant_id)
    now = deps.now()
    zone = await deps.zone()
    care = deps.get(Care)
    cycle = await care.care_cycle(plant_id)
    cycles = await care.cycles(plant_id, limit=CYCLE_LIMIT)
    start = cycle.started_by
    readings = list(cycle.readings)
    if (
        extra is not None
        and extra.voided_at is None
        and extra.id not in {r.id for r in readings}
        and (
            start is None
            or (extra.happened_at > start.happened_at and extra.recorded_at > start.recorded_at)
        )
    ):
        readings.append(extra)
    readings.sort(key=lambda r: (r.happened_at, r.id))
    improved = await deps.get(Health).last_improvement(plant_id)
    waterings_since = (
        sum(1 for c in cycles if c.watering.happened_at > improved) if improved is not None else 2
    )
    species = deps.opt(SpeciesKnowledge)
    profile: SpeciesProfile | None = None
    if species is not None:
        if plant.species_key is not None:
            profile = await species.get(plant.species_key)
        if profile is None or profile.source is ProfileSource.generic:
            profile = species.generic_profile()
    sensitivity = (
        profile.watering_sensitivity
        if profile is not None and profile.source is not ProfileSource.generic
        else None
    )
    rain: tuple[EnvironmentEvent, ...] = ()
    if plant.outdoor and plant.rain_exposed:
        events = await care.environment_events(plant_id, since=now - RAIN_WINDOW)
        rain = tuple(e for e in events if e.kind is EnvironmentKind.rain)
    users: Any = deps.opt(Users)
    members = await users.members(include_removed=True) if users else ()
    month = now.astimezone(zone).month
    return Facts(
        plant=plant,
        now=now,
        today=local_date(now, zone),
        zone=zone,
        profile=profile,
        sensitivity=sensitivity,
        cycles=cycles,
        start=start,
        readings=tuple(readings),
        completed_cycles=sum(1 for c in cycles if c.next_watering is not None),
        recently_upgraded=waterings_since < 2,
        rain=rain,
        diagnosis=await deps.get(Health).open_diagnosis(plant_id),
        names={m.id: m.display_name for m in members},
        dormant=profile is not None
        and profile.source is not ProfileSource.generic
        and month in profile.dormancy_months,
        intake=(await care.last_watering(plant_id, include_intake=True) if start is None else None),
    )

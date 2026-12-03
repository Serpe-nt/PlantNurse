"""Small builders shared by the care_tasks tests."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    CareKind,
    CheckKind,
    ReadingLevel,
    TaskKind,
    TaskOrigin,
)
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.services import CareInput, NewOccurrence, ReadingInput
from tests.services.care_tasks.conftest import CareWorld

DAY = timedelta(days=1)
HOUR = timedelta(hours=1)
MIN = timedelta(minutes=1)


def plant(world: CareWorld, key: str) -> PlantId:
    return PlantId(world.ids[key])


async def today(world: CareWorld) -> date:
    from zoneinfo import ZoneInfo

    from plantnurse.clock import local_date

    zone = ZoneInfo(await world.bundle.household.time_zone())
    return local_date(world.clock.now(), zone)


async def new_occurrence(
    world: CareWorld,
    key: str,
    kind: TaskKind = TaskKind.water,
    *,
    plant_key: str = "monstera",
    origin: TaskOrigin = TaskOrigin.decision,
    earliest: int = -1,
    latest: int = 1,
    **extra: Any,
) -> OccurrenceId:
    """An open occurrence created by the system, the window given in days around today."""
    day = await today(world)
    new = NewOccurrence(
        plant_id=plant(world, plant_key),
        kind=kind,
        origin=origin,
        due_on=day,
        earliest_on=day + earliest * DAY,
        latest_on=day + latest * DAY,
        idempotency_key=key,
        **extra,
    )
    return (await world.bundle.tasks.create(SYSTEM, new)).id


async def revision(world: CareWorld, plant_key: str) -> int:
    return (await world.bundle.inventory.plant(plant(world, plant_key))).care_state_revision


async def water(world: CareWorld, plant_key: str = "monstera", **kw: Any) -> Any:
    return await world.bundle.care.log_care(
        world.admin, plant(world, plant_key), CareInput(kind=CareKind.water, **kw)
    )


async def read(
    world: CareWorld,
    level: ReadingLevel = ReadingLevel.dry,
    plant_key: str = "monstera",
    kind: CheckKind = CheckKind.finger_depth,
    **kw: Any,
) -> Any:
    return await world.bundle.care.record_reading(
        world.admin, plant(world, plant_key), ReadingInput(check_kind=kind, level=level, **kw)
    )

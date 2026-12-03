"""Test helpers of the care package: cycles at known ages, their estimated due days, event counts."""

from __future__ import annotations

from datetime import date, datetime, time

from sqlalchemy import func, select

from plantnurse.db.models.core import OutboxRow
from plantnurse.domain.engine import Engine
from plantnurse.domain.ids import PlantId
from tests.care.conftest import BERLIN, DAY, CareWorld


async def waterings_ago(w: CareWorld, pid: PlantId, *days: int) -> None:
    """Waterings logged in the app, the given number of days before now (oldest first when listed so)."""
    now = w.clock.now()
    for n in days:
        await w.watering(pid, now - n * DAY)


async def cycle_dues(w: CareWorld, pid: PlantId) -> list[tuple[datetime, date, float]]:
    """(watering time, estimated due day, interval in days) of each cycle, oldest first."""
    found = await w.container.get(Engine).cycle_estimates(pid)
    return [(e.cycle_started_at, e.estimated_ready_on, e.interval_days) for e in reversed(found)]


def noon(day: date) -> datetime:
    return datetime.combine(day, time(12), BERLIN)


async def event_count(w: CareWorld, event_type: str) -> int:
    async with w.db.session() as session:
        stmt = select(func.count()).select_from(OutboxRow).where(OutboxRow.event_type == event_type)
        return int((await session.execute(stmt)).scalar_one())

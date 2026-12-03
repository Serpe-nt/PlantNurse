"""The observed answer of a follow-up ("same", "better", "worse", ...), kept in package_state.

There is no column for it yet; the key is `observation:<occurrence id>` and the value the answer.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.db.models.services import TaskOccurrenceRow
from plantnurse.domain.enums import ObservationKind
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.services.common.uow import UnitOfWork
from plantnurse.state import StateHandle

PACKAGE = "care_tasks"  # the package_state namespace


def _key(occurrence_id: int) -> str:
    return f"observation:{occurrence_id}"


async def store(
    state: StateHandle, session: AsyncSession, occurrence_id: OccurrenceId, answer: ObservationKind
) -> None:
    await state.set(session, _key(occurrence_id), answer.value)


async def forget(state: StateHandle, session: AsyncSession, occurrence_id: OccurrenceId) -> None:
    await state.delete(session, _key(occurrence_id))


async def forget_plant(state: StateHandle, session: AsyncSession, plant_id: PlantId) -> None:
    """Call before the plant's occurrence rows are deleted."""
    stmt = select(TaskOccurrenceRow.id).where(TaskOccurrenceRow.plant_id == plant_id)
    for occurrence_id in (await session.execute(stmt)).scalars().all():
        await forget(state, session, OccurrenceId(occurrence_id))


async def observation_of(
    state: StateHandle, uow: UnitOfWork, occurrence_id: OccurrenceId
) -> ObservationKind | None:
    """What the member saw when they completed the occurrence; None when nothing was stored."""
    async with uow.session() as session:
        value = await state.get(session, _key(occurrence_id))
    return None if value is None else ObservationKind(str(value))

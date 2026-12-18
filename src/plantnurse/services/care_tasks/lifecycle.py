"""Hooks T10 runs inside its own transactions: archive, purge and member removal."""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, select

from plantnurse.db.models.services import (
    CareEventRow,
    DiagnosisRow,
    EnvironmentEventRow,
    GrowthEntryRow,
    HealthLogRow,
    NoteRow,
    OperationRow,
    PhotoComparisonRow,
    SoilReadingRow,
    SymptomRow,
    TaskOccurrenceRow,
)
from plantnurse.domain.enums import ClaimState, ResolvedVia, TaskState
from plantnurse.domain.ids import MemberId, OccurrenceId, PlantId
from plantnurse.services.care_tasks.constants import (
    CANCEL_ARCHIVED,
    OP_COMPLETE_BULK,
    OPEN_STATES,
)
from plantnurse.services.care_tasks.ops import open_rows, resolve_row
from plantnurse.services.common.uow import Tx

# Every table of this package that names a plant; rows pointing at each other are set null by the schema.
_PURGED = (
    PhotoComparisonRow,
    CareEventRow,
    SoilReadingRow,
    EnvironmentEventRow,
    GrowthEntryRow,
    HealthLogRow,
    SymptomRow,
    NoteRow,
    TaskOccurrenceRow,
    DiagnosisRow,
)


async def on_plant_archived(tx: Tx, plant_id: PlantId) -> list[OccurrenceId]:
    """Cancel every open and snoozed occurrence of the plant as the system."""
    cancelled: list[OccurrenceId] = []
    for row in await open_rows(tx, plant_id):
        await resolve_row(
            tx,
            row,
            state=TaskState.cancelled,
            via=ResolvedVia.system,
            by=None,
            reason=CANCEL_ARCHIVED,
        )
        cancelled.append(OccurrenceId(row.id))
    return cancelled


def _names_plant(node: Any, plant_id: PlantId) -> bool:
    """True when a kept JSON result holds a `plant_id` equal to the plant, at any depth."""
    if isinstance(node, dict):
        return node.get("plant_id") == plant_id or any(
            _names_plant(v, plant_id) for v in node.values()
        )
    if isinstance(node, list):
        return any(_names_plant(v, plant_id) for v in node)
    return False


async def _drop_kept_results(tx: Tx, plant_id: PlantId) -> None:
    """Delete the kept first results (`operations`, no plant column) that name the plant. A bulk
    result also holds other plants' completions: only the purged plant's are taken out of it."""
    for row in (await tx.session.execute(select(OperationRow))).scalars().all():
        if not _names_plant(row.result, plant_id):
            continue
        if row.method == OP_COMPLETE_BULK:
            rest = [c for c in row.result["completed"] if not _names_plant(c, plant_id)]
            if rest:
                row.result = {**row.result, "completed": rest}
                continue
        await tx.session.delete(row)


async def on_plant_purged(tx: Tx, plant_id: PlantId) -> None:
    for table in _PURGED:
        await tx.session.execute(delete(table).where(table.plant_id == plant_id))
    await _drop_kept_results(tx, plant_id)


async def on_member_removed(tx: Tx, member_id: MemberId) -> list[OccurrenceId]:
    """Release every claim the member still holds."""
    stmt = (
        select(TaskOccurrenceRow)
        .where(
            TaskOccurrenceRow.claimant_id == member_id,
            TaskOccurrenceRow.claim_state.in_((ClaimState.active, ClaimState.expired_unconfirmed)),
            TaskOccurrenceRow.state.in_(OPEN_STATES),
        )
        .order_by(TaskOccurrenceRow.id)
    )
    released: list[OccurrenceId] = []
    for row in (await tx.session.execute(stmt)).scalars().all():
        row.claim_state = ClaimState.released
        released.append(OccurrenceId(row.id))
    await tx.session.flush()
    return released

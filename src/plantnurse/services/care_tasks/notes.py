"""Notes: free text on one plant, newest first."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from sqlalchemy import select

from plantnurse.db.models.services import NoteRow
from plantnurse.domain import events as ev
from plantnurse.domain import limits
from plantnurse.domain.actor import Actor
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import NoteId, PlantId
from plantnurse.domain.services import Note
from plantnurse.services.care_tasks.deps import Deps
from plantnurse.services.care_tasks.ops import need_plant
from plantnurse.services.care_tasks.rows import note_of
from plantnurse.services.common.permissions import require_member
from plantnurse.services.common.plants import lock_plant


class NotesService:
    def __init__(self, deps: Deps) -> None:
        self._d = deps

    async def add(
        self, actor: Actor, plant_id: PlantId, text: str, *, source: Literal["chat", "card"]
    ) -> Note:
        require_member(actor, "add_note")
        assert actor.member_id is not None
        if not text.strip():
            raise ValidationFailed("text", "empty")
        if len(text) > limits.NOTE:
            raise ValidationFailed("text", "too_long")
        async with self._d.uow.transaction() as tx:
            await lock_plant(tx, plant_id)
            row = NoteRow(
                plant_id=plant_id,
                text=text,
                source=source,
                member_id=actor.member_id,
                created_at=tx.now,
            )
            tx.session.add(row)
            await tx.session.flush()
            await tx.emit(ev.NoteAddedEvent, note_id=NoteId(row.id), plant_id=plant_id)
            return note_of(row)

    async def list(self, plant_id: PlantId, *, since: datetime | None = None) -> tuple[Note, ...]:
        stmt = select(NoteRow).where(NoteRow.plant_id == plant_id)
        if since is not None:
            stmt = stmt.where(NoteRow.created_at >= since)
        stmt = stmt.order_by(NoteRow.created_at.desc(), NoteRow.id.desc())
        async with self._d.uow.session() as session:
            await need_plant(session, plant_id)
            return tuple(note_of(r) for r in (await session.execute(stmt)).scalars())

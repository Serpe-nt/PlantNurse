"""MessageMap: which plant a sent message is about. No actor, no event."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from plantnurse.db.models.services import MessagePlantRow, PlantRow
from plantnurse.domain.errors import NotFound
from plantnurse.domain.ids import PlantId
from plantnurse.services.common.uow import UnitOfWork


class MessageMapService:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    async def record(self, chat_id: int, message_id: int, plant_id: PlantId) -> None:
        """The key is chat and message together; recording a pair again overwrites its plant."""
        async with self._uow.transaction() as tx:
            tx.no_event()  # exempt: services.md rule 2
            if await tx.session.get(PlantRow, plant_id) is None:
                raise NotFound("plant", plant_id)
            stmt = insert(MessagePlantRow).values(
                chat_id=chat_id, message_id=message_id, plant_id=plant_id, recorded_at=tx.now
            )
            await tx.session.execute(
                stmt.on_conflict_do_update(
                    index_elements=["chat_id", "message_id"],
                    set_={
                        "plant_id": stmt.excluded.plant_id,
                        "recorded_at": stmt.excluded.recorded_at,
                    },
                )
            )

    async def lookup(self, chat_id: int, message_id: int) -> PlantId | None:
        stmt = select(MessagePlantRow.plant_id).where(
            MessagePlantRow.chat_id == chat_id, MessagePlantRow.message_id == message_id
        )
        async with self._uow.session() as session:
            found = (await session.execute(stmt)).scalar_one_or_none()
        return None if found is None else PlantId(found)

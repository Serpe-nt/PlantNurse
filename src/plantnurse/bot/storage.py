"""Flow storage on the fsm_state table: the only code that touches it (bot-framework.md section 11).

Destinies: default (aiogram flow state and data), nav (screen record and back stack), out (the TelegramOut
record). Each write is its own short transaction.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from aiogram.fsm.state import State
from aiogram.fsm.storage.base import BaseStorage, StateType, StorageKey
from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert

from plantnurse.clock import Clock
from plantnurse.container import Container, Database
from plantnurse.db.models.bot import FsmStateRow
from plantnurse.domain.ids import MemberId
from plantnurse.state import StateHandle

NAV: Final = "nav"
OUT: Final = "out"
ACTIVE_PLANT_PREFIX: Final = "active_plant:"
_PK = ("bot_id", "chat_id", "user_id", "thread_id", "business_connection_id", "destiny")


def _where(key: StorageKey) -> tuple[Any, ...]:
    return (
        FsmStateRow.bot_id == key.bot_id,
        FsmStateRow.chat_id == key.chat_id,
        FsmStateRow.user_id == key.user_id,
        FsmStateRow.thread_id == (key.thread_id or 0),
        FsmStateRow.business_connection_id == (key.business_connection_id or ""),
        FsmStateRow.destiny == key.destiny,
    )


class SqliteStorage(BaseStorage):
    """An aiogram BaseStorage on fsm_state; also holds the nav and out records of a chat."""

    def __init__(self, db: Database, clock: Clock, bot_id: int) -> None:
        self._db = db
        self._clock = clock
        self.bot_id = bot_id

    def key(self, chat_id: int, destiny: str) -> StorageKey:
        """The key of a chat's record (in a private chat the user ID equals the chat ID)."""
        return StorageKey(self.bot_id, chat_id, chat_id, 0, "", destiny)

    async def _upsert(self, key: StorageKey, **values: Any) -> None:
        row = {
            "bot_id": key.bot_id,
            "chat_id": key.chat_id,
            "user_id": key.user_id,
            "thread_id": key.thread_id or 0,
            "business_connection_id": key.business_connection_id or "",
            "destiny": key.destiny,
            "updated_at": self._clock.now(),
        }
        row.setdefault("state", None)
        row.setdefault("data", {})
        stmt = insert(FsmStateRow).values({**row, **values})
        update = {name: stmt.excluded[name] for name in (*values, "updated_at")}
        stmt = stmt.on_conflict_do_update(index_elements=list(_PK), set_=update)
        async with self._db.transaction() as session:
            await session.execute(stmt)

    async def _row(self, key: StorageKey) -> tuple[str | None, dict[str, Any]] | None:
        """(state, data) of a row, read inside the session (a rollback expires ORM objects)."""
        stmt = select(FsmStateRow.state, FsmStateRow.data).where(*_where(key))
        async with self._db.session() as session:
            row = (await session.execute(stmt)).one_or_none()
        if row is None:
            return None
        return row[0], dict(row[1]) if row[1] is not None else {}

    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        name = state.state if isinstance(state, State) else state
        await self._upsert(key, state=name)

    async def get_state(self, key: StorageKey) -> str | None:
        row = await self._row(key)
        return None if row is None else row[0]

    async def set_data(self, key: StorageKey, data: Mapping[str, Any]) -> None:
        await self._upsert(key, data=dict(data))

    async def get_data(self, key: StorageKey) -> dict[str, Any]:
        row = await self._row(key)
        return {} if row is None else row[1]

    async def close(self) -> None:
        return None  # the database belongs to the container

    # -- records of the framework (nav, out) ----------------------------------------------------
    async def read_record(self, chat_id: int, destiny: str) -> dict[str, Any] | None:
        row = await self._row(self.key(chat_id, destiny))
        return None if row is None else row[1]

    async def write_record(self, chat_id: int, destiny: str, data: Mapping[str, Any]) -> None:
        await self._upsert(self.key(chat_id, destiny), data=dict(data))

    async def clear(self, chat_id: int, *, keep: tuple[str, ...] = (OUT,)) -> None:
        """Delete every row of the chat except the kept destinies."""
        stmt = delete(FsmStateRow).where(
            FsmStateRow.bot_id == self.bot_id,
            FsmStateRow.chat_id == chat_id,
            FsmStateRow.destiny.not_in(keep),
        )
        async with self._db.transaction() as session:
            await session.execute(stmt)


async def clear_chat(container: Container, chat_id: int, member_id: MemberId) -> None:
    """Remove everything stored for one chat except the out record, and the member's active plant."""
    storage = container.dispatcher.fsm.storage
    if isinstance(storage, SqliteStorage):
        await storage.clear(chat_id)
    handle: StateHandle = container.state_for("bot")
    async with container.db.transaction() as session:
        await handle.delete(session, f"{ACTIVE_PLANT_PREFIX}{int(member_id)}")

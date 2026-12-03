"""The render_cache table: the only SQL of this package (render.md rule 4). Rows are looked up by key;
the file lives at DATA_DIR/<path>. Nothing else reads or writes the table."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, select, update

from plantnurse.clock import Clock
from plantnurse.container import Database
from plantnurse.db.models.render import RenderCacheRow
from plantnurse.domain.enums import RenderKind


@dataclass(frozen=True)
class Entry:
    key: str
    kind: RenderKind
    path: str  # relative to DATA_DIR
    plant_id: int | None
    attachment_ids: tuple[int, ...]
    telegram_file_id: str | None


def _entry(row: RenderCacheRow) -> Entry:
    return Entry(
        key=row.key,
        kind=row.renderer,
        path=row.path,
        plant_id=row.plant_id,
        attachment_ids=tuple(int(a) for a in (row.attachment_ids or ())),
        telegram_file_id=row.telegram_file_id,
    )


class RenderStore:
    def __init__(self, db: Database, clock: Clock) -> None:
        self._db = db
        self._clock = clock

    async def get(self, key: str) -> Entry | None:
        async with self._db.session() as session:
            row = await session.get(RenderCacheRow, key)
            return _entry(row) if row is not None else None

    async def touch(self, key: str) -> None:
        """A cache hit: remember when the entry was last used."""
        async with self._db.transaction() as session:
            await session.execute(
                update(RenderCacheRow)
                .where(RenderCacheRow.key == key)
                .values(last_used_at=self._clock.now())
            )

    async def add(self, entry: Entry) -> None:
        now = self._clock.now()
        async with self._db.transaction() as session:
            if await session.get(RenderCacheRow, entry.key) is not None:
                return
            session.add(
                RenderCacheRow(
                    key=entry.key,
                    renderer=entry.kind,
                    path=entry.path,
                    plant_id=entry.plant_id,
                    attachment_ids=list(entry.attachment_ids),
                    telegram_file_id=None,
                    created_at=now,
                    last_used_at=now,
                )
            )

    async def set_file_id(self, key: str, file_id: str | None) -> None:
        async with self._db.transaction() as session:
            await session.execute(
                update(RenderCacheRow)
                .where(RenderCacheRow.key == key)
                .values(telegram_file_id=file_id)
            )

    async def all(self) -> tuple[Entry, ...]:
        async with self._db.session() as session:
            rows = (
                await session.scalars(select(RenderCacheRow).order_by(RenderCacheRow.key))
            ).all()
            return tuple(_entry(r) for r in rows)

    async def older_than(self, cutoff: datetime) -> tuple[Entry, ...]:
        async with self._db.session() as session:
            rows = (
                await session.scalars(
                    select(RenderCacheRow).where(RenderCacheRow.last_used_at < cutoff)
                )
            ).all()
            return tuple(_entry(r) for r in rows)

    async def remove(self, keys: list[str]) -> None:
        if not keys:
            return
        async with self._db.transaction() as session:
            await session.execute(delete(RenderCacheRow).where(RenderCacheRow.key.in_(keys)))

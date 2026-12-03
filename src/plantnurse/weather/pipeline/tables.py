"""Plant and room table caches: memory in front of `light_tables` and `room_light_tables`.

A table is keyed by its geometry hash plus T11's model key, so a change of geometry, model version or
constants version is a new key and the old table stays (the day of a move is computed with both).
A table that is not stored is built once, off the event loop, and stored.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Hashable
from contextlib import AbstractAsyncContextManager
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse import light
from plantnurse.clock import Clock
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.light.outdoor import build_outdoor_table
from plantnurse.weather.pipeline import constants as K
from plantnurse.weather.pipeline import store
from plantnurse.weather.pipeline.geometry import PlantGeometry


class Db(Protocol):
    def transaction(self) -> AbstractAsyncContextManager[AsyncSession]: ...
    def session(self) -> AbstractAsyncContextManager[AsyncSession]: ...


class TableCache:
    def __init__(self, db: Db, clock: Clock) -> None:
        self._db = db
        self._clock = clock
        self._memory: OrderedDict[Hashable, light.PlantTable | light.RoomTable] = OrderedDict()
        self._locks: dict[Hashable, asyncio.Lock] = {}

    def _remember(self, key: Hashable, table: light.PlantTable | light.RoomTable) -> None:
        self._memory[key] = table
        self._memory.move_to_end(key)
        while len(self._memory) > K.TABLE_CACHE_SIZE:
            self._memory.popitem(last=False)

    async def plant_table(
        self, geo: PlantGeometry, plant_id: PlantId | None = None
    ) -> light.PlantTable:
        """The plant's table for the current model key: from memory, the database, or built."""
        key = light.table_key(geo.hash)
        mem = ("plant", *key)
        found = self._memory.get(mem)
        if isinstance(found, light.PlantTable):
            return found
        async with self._locks.setdefault(mem, asyncio.Lock()):
            async with self._db.session() as session:
                blob = await store.get_plant_table(session, key)
            if blob is not None:
                table = light.PlantTable.from_bytes(blob)
            else:
                if geo.point is not None:
                    table = await asyncio.to_thread(build_outdoor_table, geo.point)
                else:
                    assert geo.room is not None and geo.position is not None
                    table = await asyncio.to_thread(light.build_plant_table, geo.room, geo.position)
                async with self._db.transaction() as session:
                    await store.put_plant_table(
                        session, key, plant_id, table.to_bytes(), self._clock.now()
                    )
            self._remember(mem, table)
            return table

    async def room_table(
        self, room: light.Room, room_hash: str, room_id: RoomId | None = None
    ) -> light.RoomTable:
        key = light.table_key(room_hash)
        mem = ("room", *key)
        found = self._memory.get(mem)
        if isinstance(found, light.RoomTable):
            return found
        async with self._locks.setdefault(mem, asyncio.Lock()):
            async with self._db.session() as session:
                blob = await store.get_room_table(session, key)
            if blob is not None:
                table = light.RoomTable.from_bytes(blob)
            else:
                table = await asyncio.to_thread(light.build_room_table, room)
                async with self._db.transaction() as session:
                    await store.put_room_table(
                        session, key, room_id, table.to_bytes(), self._clock.now()
                    )
            self._remember(mem, table)
            return table

    async def tables_of(
        self, geo: PlantGeometry, plant_id: PlantId | None = None, room_id: RoomId | None = None
    ) -> tuple[light.PlantTable, light.RoomTable | None]:
        """The plant table and, for an indoor plant, its room's table."""
        room_table = None
        if geo.room is not None and geo.room_hash is not None:
            room_table = await self.room_table(geo.room, geo.room_hash, room_id)
        return await self.plant_table(geo, plant_id), room_table

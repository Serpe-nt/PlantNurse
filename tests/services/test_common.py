"""The shared core: unit of work, plant-row helpers, lifecycle hooks."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from plantnurse.db.models.services import MessagePlantRow
from plantnurse.domain import events as ev
from plantnurse.domain.enums import PlantStatus
from plantnurse.domain.errors import NotFound
from plantnurse.domain.ids import PlantId
from plantnurse.services.common.plants import (
    bump_care_state_revision,
    bump_plant_revision,
    lock_plant,
    set_plant_status,
)
from tests.services.conftest import World


async def _rows(world: World) -> int:
    async with world.uow.session() as session:
        return len((await session.execute(select(MessagePlantRow))).scalars().all())


async def test_a_change_and_its_event_commit_together(world: World) -> None:
    before = await world.outbox_count()
    await world.message_map.record(1, 1, PlantId(world.ids["monstera"]))  # exempt: no event
    assert await world.outbox_count() == before
    await world.users.touch_profile(100001, "Alexander")
    assert await world.outbox_count() == before + 1


async def test_a_transaction_without_its_event_is_rolled_back(world: World) -> None:
    before = await world.outbox_count()
    with pytest.raises(RuntimeError, match="exactly 1 event"):
        async with world.uow.transaction() as tx:
            tx.session.add(
                MessagePlantRow(
                    chat_id=9, message_id=9, plant_id=world.ids["monstera"], recorded_at=tx.now
                )
            )
    assert await _rows(world) == 0
    assert await world.outbox_count() == before


async def test_two_events_for_one_call_are_refused(world: World) -> None:
    before = await world.outbox_count()
    with pytest.raises(RuntimeError, match="exactly 1 event"):
        async with world.uow.transaction() as tx:
            await tx.emit(ev.PlantRestoredEvent, plant_id=1)
            await tx.emit(ev.PlantRestoredEvent, plant_id=2)
    assert await world.outbox_count() == before


async def test_a_rolled_back_change_writes_no_event(world: World) -> None:
    before = await world.outbox_count()
    with pytest.raises(ValueError, match="boom"):
        async with world.uow.transaction() as tx:
            await tx.emit(ev.PlantRestoredEvent, plant_id=1)
            raise ValueError("boom")
    assert await world.outbox_count() == before


async def test_after_commit_callbacks_run_only_after_a_commit(world: World) -> None:
    ran: list[str] = []
    async with world.uow.transaction() as tx:
        tx.no_event()
        tx.run_after_commit(lambda: ran.append("committed"))
        assert ran == []
    assert ran == ["committed"]
    with pytest.raises(ValueError, match="no"):
        async with world.uow.transaction() as tx:
            tx.no_event()
            tx.run_after_commit(lambda: ran.append("rolled back"))
            raise ValueError("no")
    assert ran == ["committed"]


async def test_plant_row_helpers(world: World) -> None:
    plant = PlantId(world.ids["monstera"])
    start = await world.inventory.plant(plant)
    async with world.uow.transaction() as tx:
        tx.no_event()
        assert (await lock_plant(tx, plant)).id == plant
        with pytest.raises(NotFound):
            await lock_plant(tx, PlantId(99999))
        first = await bump_care_state_revision(tx, plant)
        assert await bump_care_state_revision(tx, plant) == first  # once per call
    after_care = await world.inventory.plant(plant)
    assert after_care.care_state_revision == start.care_state_revision + 1
    assert after_care.revision == start.revision  # the care-state revision never moves it
    async with world.uow.transaction() as tx:
        tx.no_event()
        old, new = await set_plant_status(tx, plant, PlantStatus.stressed)
        assert (old, new) == (PlantStatus.healthy, PlantStatus.stressed)
        await bump_plant_revision(tx, plant)  # already raised by the status change in this call
    after_status = await world.inventory.plant(plant)
    assert after_status.status is PlantStatus.stressed
    assert after_status.revision == start.revision + 1
    assert after_status.care_state_revision == after_care.care_state_revision
    async with world.uow.transaction() as tx:
        tx.no_event()
        await set_plant_status(tx, plant, PlantStatus.stressed)  # no change, no bump
    assert (await world.inventory.plant(plant)).revision == start.revision + 1

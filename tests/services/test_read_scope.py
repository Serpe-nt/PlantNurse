"""Read scopes: one session and one snapshot for a group of reads, never a stale answer to the task itself."""

from __future__ import annotations

import asyncio

from plantnurse.domain.enums import PlantStatus, StatusSource
from plantnurse.domain.ids import PlantId
from plantnurse.services.common.uow import read_scope, scope_memo
from tests.services.conftest import World
from tests.services.test_household import AUCKLAND


async def _critical(world: World, pid: PlantId) -> None:
    await world.bundle.health.set_status(
        world.admin, pid, PlantStatus.critical, reason="scope", source=StatusSource.admin
    )


async def test_a_change_made_between_two_reads_of_one_scope_is_seen_by_the_second(
    world: World,
) -> None:
    pid = PlantId(world.ids["monstera"])
    async with read_scope(world.db):
        first = await world.inventory.plant(pid)
        await _critical(world, pid)  # the same task writes
        second = await world.inventory.plant(pid)
    assert second.revision > first.revision
    assert second.status is PlantStatus.critical


async def test_a_scope_is_one_snapshot_for_others_writes_and_ends_with_the_block(
    world: World,
) -> None:
    pid = PlantId(world.ids["monstera"])
    async with read_scope(world.db):
        first = await world.inventory.plant(pid)
        await asyncio.create_task(_critical(world, pid))  # another task commits meanwhile
        again = await world.inventory.plant(pid)
        # a task of its own never uses the shared session: it sees what is committed now
        other = await asyncio.create_task(world.inventory.plant(pid))
    assert again.revision == first.revision
    assert other.revision > first.revision
    assert (await world.inventory.plant(pid)).revision == other.revision  # the next read is fresh


async def test_the_same_question_in_one_scope_is_answered_once_and_not_kept_afterwards(
    world: World,
) -> None:
    loaded: list[int] = []

    async def load() -> int:
        loaded.append(1)
        return len(loaded)

    async with read_scope(world.db):
        assert [await scope_memo(world.db, "k", load) for _ in range(3)] == [1, 1, 1]
        assert await scope_memo(world.db, "other", load) == 2
    assert await scope_memo(world.db, "k", load) == 3  # outside a scope: read afresh
    assert await scope_memo(world.db, "k", load) == 4
    async with read_scope(world.db):
        assert await scope_memo(world.db, "k", load) == 5  # a new scope starts empty


async def test_a_write_by_the_task_drops_what_the_scope_remembered(world: World) -> None:
    pid = PlantId(world.ids["monstera"])
    answers = iter(range(1, 10))

    async def load() -> int:
        return next(answers)

    async with read_scope(world.db):
        assert await scope_memo(world.db, "k", load) == 1
        assert await scope_memo(world.db, "k", load) == 1
        await _critical(world, pid)
        assert await scope_memo(world.db, "k", load) == 2


async def test_the_household_location_asked_twice_in_a_scope_sees_a_change_in_between(
    world: World,
) -> None:
    async with read_scope(world.db):
        old = await world.household.location()
        assert old is not None and await world.household.location() == old
        new = await world.household.set_location(world.admin, AUCKLAND)
        assert await world.household.location() == new
        assert await world.household.time_zone() == "Pacific/Auckland"

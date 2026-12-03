"""The conformance suites of tests/contracts/services.py against the real implementations."""

from __future__ import annotations

from datetime import timedelta

import pytest

from plantnurse.config import DEFAULTS
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.services import (
    Household,
    Inventory,
    MessageMap,
    Photos,
    PlantFactsUpdate,
    Users,
)
from plantnurse.services.common.plants import bump_care_state_revision
from plantnurse.services.common.uow import Tx
from tests.contracts.services import (
    HouseholdConformance,
    InventoryConformance,
    MessageMapConformance,
    PhotosConformance,
    UsersConformance,
    actors,
    denied,
    pid,
)
from tests.contracts.subject import Subject
from tests.services.conftest import World


class TestUsers(UsersConformance):
    @pytest.fixture
    def subject(self, world: World) -> Subject[Users]:
        return Subject(impl=world.users, clock=world.clock, arrange=world)


class TestHousehold(HouseholdConformance):
    @pytest.fixture
    def subject(self, world: World) -> Subject[Household]:
        return Subject(impl=world.household, clock=world.clock, arrange=world)


class TestPhotos(PhotosConformance):
    @pytest.fixture
    def subject(self, world: World) -> Subject[Photos]:
        return Subject(impl=world.photos, clock=world.clock, arrange=world)


class TestMessageMap(MessageMapConformance):
    @pytest.fixture
    def subject(self, world: World) -> Subject[MessageMap]:
        return Subject(impl=world.message_map, clock=world.clock, arrange=world)


class TestInventory(InventoryConformance):
    """Two tests of the suite cross into T14's half (tasks and care). Here a test hook and the
    shared revision helper play T14's part; T14's own suite run covers the real thing."""

    @pytest.fixture
    def subject(self, world: World) -> Subject[Inventory]:
        return Subject(impl=world.inventory, clock=world.clock, arrange=world)

    async def test_archive_cancels_open_occurrences_as_the_system(
        self, subject: Subject[Inventory]
    ) -> None:
        world: World = subject.arrange
        plant = pid(world, "aloe")
        seen: list[PlantId] = []

        async def cancel(tx: Tx, plant_id: PlantId) -> list[OccurrenceId]:
            seen.append(plant_id)
            return [OccurrenceId(7)]

        world.hooks.on_plant_archived(cancel)
        for name in ("helper", "stranger", "system"):
            await denied(subject.impl.archive(actors(world)[name], plant))
        assert seen == []
        archived = await subject.impl.archive(world.admin, plant)
        assert archived.archived_at == subject.clock.now()
        assert plant not in [p.id for p in await subject.impl.plants()]
        assert plant in [p.id for p in await subject.impl.plants(include_archived=True)]
        assert seen == [plant]
        (event,) = await world.events("plant_archived")
        assert event.cancelled_occurrence_ids == (7,)
        restored = await subject.impl.restore(world.admin, plant)
        assert restored.archived_at is None
        assert seen == [plant]  # restore reopens nothing
        await denied(subject.impl.restore(world.helper, plant))

    async def test_care_state_revision_rises_once_per_care_change_and_never_for_the_rest(
        self, subject: Subject[Inventory]
    ) -> None:
        world: World = subject.arrange
        plant = pid(world, "monstera")
        before = await subject.impl.plant(plant)
        async with world.uow.transaction() as tx:
            tx.no_event()
            first = await bump_care_state_revision(tx, plant)
            assert await bump_care_state_revision(tx, plant) == first  # once per call
        after = await subject.impl.plant(plant)
        assert after.care_state_revision == before.care_state_revision + 1
        assert after.revision == before.revision
        subject.clock.advance(timedelta(hours=1) + DEFAULTS.undo_window)
        await subject.impl.update_facts(world.admin, plant, PlantFactsUpdate(nickname="Renamed"))
        assert (await subject.impl.plant(plant)).care_state_revision == after.care_state_revision

"""Archive, restore, purge, intake hooks and the message map."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from plantnurse.db.models.services import (
    MessagePlantRow,
    PhotoAttachmentRow,
    PlantFactRow,
    PlantPlacementRow,
    PlantRow,
)
from plantnurse.domain.enums import FactState, GrowingMedium, LazyFact, PhotoSize, PhotoSource
from plantnurse.domain.errors import NotFound, PermissionDenied
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.services import PlantFactsUpdate
from plantnurse.services.common.hooks import IntakeAnswer
from plantnurse.services.common.uow import Tx
from tests.contracts.services import png
from tests.services.conftest import World
from tests.services.helpers import jpeg


async def count(world: World, table: type, plant: int) -> int:
    async with world.uow.session() as session:
        col = table.id if table is PlantRow else table.plant_id  # type: ignore[attr-defined]
        return int(await session.scalar(select(func.count()).where(col == plant)) or 0)


async def test_archive_runs_the_hook_in_its_transaction_and_reports_what_it_cancelled(
    world: World,
) -> None:
    plant = PlantId(world.ids["monstera"])
    seen: list[bool] = []

    async def cancel(tx: Tx, plant_id: PlantId) -> Sequence[OccurrenceId]:
        row = await tx.session.get(PlantRow, plant_id)
        assert row is not None
        seen.append(row.archived_at is not None)  # the archive is visible inside the hook
        return [OccurrenceId(9), OccurrenceId(4)]

    world.hooks.on_plant_archived(cancel)
    start = await world.inventory.plant(plant)
    archived = await world.inventory.archive(world.admin, plant)
    assert seen == [True] and archived.archived_at == world.clock.now()
    assert archived.revision == start.revision + 1
    (event,) = await world.events("plant_archived")
    assert event.cancelled_occurrence_ids == (4, 9)
    before = await world.outbox_count()
    await world.inventory.archive(world.admin, plant)  # a second archive changes nothing
    assert await world.outbox_count() == before
    restored = await world.inventory.restore(world.admin, plant)
    assert restored.archived_at is None and restored.revision == start.revision + 2
    assert len(await world.events("plant_restored")) == 1
    await world.inventory.restore(world.admin, plant)
    assert len(await world.events("plant_restored")) == 1


async def test_a_raising_archive_hook_rolls_the_archive_back(world: World) -> None:
    plant = PlantId(world.ids["monstera"])

    async def broken(tx: Tx, plant_id: PlantId) -> Sequence[OccurrenceId]:
        raise RuntimeError("tasks could not be cancelled")

    world.hooks.on_plant_archived(broken)
    start = await world.inventory.plant(plant)
    before = await world.outbox_count()
    with pytest.raises(RuntimeError, match="cancelled"):
        await world.inventory.archive(world.admin, plant)
    after = await world.inventory.plant(plant)
    assert after.archived_at is None and after.revision == start.revision
    assert await world.outbox_count() == before


async def test_purge_removes_everything_of_the_plant_and_keeps_a_shared_blob(
    world: World,
) -> None:
    plant = PlantId(world.ids["monstera"])
    other = PlantId(world.ids["aloe"])
    shared = await world.photos.add(
        world.admin, plant, png(), source=PhotoSource.timeline, operation_id="s1"
    )
    kept = await world.photos.add(
        world.admin, other, png(), source=PhotoSource.timeline, operation_id="s2"
    )
    own = await world.photos.add(
        world.admin, plant, jpeg((90, 60), (5, 5, 5)), source=PhotoSource.timeline, operation_id="o"
    )
    await world.message_map.record(7, 70, plant)
    await world.message_map.record(7, 71, other)
    called: list[int] = []

    async def purge_hook(tx: Tx, plant_id: PlantId) -> None:
        assert await tx.session.get(PlantRow, plant_id) is not None  # the plant is still there
        called.append(plant_id)

    world.hooks.on_plant_purged(purge_hook)
    await world.inventory.purge(world.admin, plant)
    assert called == [plant]
    assert await count(world, PlantRow, plant) == 0
    for table in (PlantPlacementRow, PlantFactRow, PhotoAttachmentRow, MessagePlantRow):
        assert await count(world, table, plant) == 0
    assert await world.message_map.lookup(7, 70) is None
    assert await world.message_map.lookup(7, 71) == other
    assert await count(world, PhotoAttachmentRow, other) == 1  # other plant's rows untouched
    (event,) = await world.events("plant_purged")
    assert event.plant_id == plant
    assert own.blob_hash in event.blob_hashes and shared.blob_hash not in event.blob_hashes
    with pytest.raises(NotFound):
        await world.inventory.plant(plant)
    with pytest.raises(NotFound):
        await world.photos.attachment(own.id)
    stored = await world.photos.stored(kept.id, PhotoSize.original)  # the shared blob is intact
    assert stored.sha256 == shared.blob_hash


async def test_a_raising_purge_hook_keeps_the_plant_and_its_photos(world: World) -> None:
    plant = PlantId(world.ids["monstera"])
    photo = await world.photos.add(
        world.admin, plant, png(), source=PhotoSource.timeline, operation_id="keep"
    )

    async def broken(tx: Tx, plant_id: PlantId) -> None:
        raise RuntimeError("readings could not be deleted")

    world.hooks.on_plant_purged(broken)
    before = await world.outbox_count()
    with pytest.raises(RuntimeError, match="readings"):
        await world.inventory.purge(world.admin, plant)
    assert (await world.inventory.plant(plant)).id == plant
    assert await world.photos.attachment(photo.id) == photo
    assert await world.outbox_count() == before


async def test_only_the_admin_archives_restores_and_purges(world: World) -> None:
    plant = PlantId(world.ids["monstera"])
    for call in (world.inventory.archive, world.inventory.restore):
        with pytest.raises(PermissionDenied):
            await call(world.helper, plant)
    with pytest.raises(PermissionDenied):
        await world.inventory.purge(world.helper, plant)
    assert (await world.inventory.plant(plant)).archived_at is None


class FakeIntake:
    """T14's side, reduced to what T10 must call."""

    def __init__(self, open_for: dict[int, set[LazyFact]]) -> None:
        self.open_for = open_for  # occurrence id to the facts it asks for
        self.answers: list[IntakeAnswer] = []

    async def matches(
        self, tx: Tx, plant_id: PlantId, facts: Collection[LazyFact], occurrence_id: OccurrenceId
    ) -> bool:
        return bool(set(facts) & self.open_for.get(occurrence_id, set()))

    async def answer(self, tx: Tx, answer: IntakeAnswer) -> tuple[OccurrenceId, ...]:
        self.answers.append(answer)
        if answer.occurrence_id is not None:
            return (answer.occurrence_id,)
        return ()


async def test_a_helper_answers_an_open_intake_question_for_a_plant_they_did_not_add(
    world: World,
) -> None:
    plant = PlantId(world.ids["aloe"])  # added by the admin
    intake = FakeIntake({41: {LazyFact.pot}})
    world.hooks.set_intake(intake)
    update = PlantFactsUpdate(pot_diameter_cm=16)
    with pytest.raises(PermissionDenied):  # no question named
        await world.inventory.update_facts(world.helper, plant, update)
    with pytest.raises(PermissionDenied):  # a question that asks for something else
        await world.inventory.update_facts(
            world.helper, plant, update, occurrence_id=OccurrenceId(42)
        )
    done = await world.inventory.update_facts(
        world.helper, plant, update, occurrence_id=OccurrenceId(41)
    )
    assert done.pot_diameter_cm == 16
    (answer,) = intake.answers
    assert answer.facts == (LazyFact.pot,) and answer.state is FactState.answered
    assert answer.occurrence_id == 41 and answer.plant_id == plant
    (event,) = (await world.events("plant_facts_changed"))[-1:]
    assert event.resolved_occurrence_ids == (41,)
    # the question grants only its own fact
    with pytest.raises(PermissionDenied):
        await world.inventory.update_facts(
            world.helper, plant, PlantFactsUpdate(nickname="Mine"), occurrence_id=OccurrenceId(41)
        )


async def test_an_intake_question_grants_only_its_own_fact_fields(world: World) -> None:
    plant = PlantId(world.ids["aloe"])  # added by the admin; the helper is not the adder
    world.hooks.set_intake(FakeIntake({41: {LazyFact.pot}}))
    world.clock.advance(timedelta(hours=25))
    before = await world.inventory.plant(plant)
    outbox = await world.outbox_count()
    for extra in (
        PlantFactsUpdate(pot_diameter_cm=16, nickname="Mine"),
        PlantFactsUpdate(pot_diameter_cm=16, medium=GrowingMedium.bark),
    ):
        with pytest.raises(PermissionDenied):
            await world.inventory.update_facts(
                world.helper, plant, extra, occurrence_id=OccurrenceId(41)
            )
    assert await world.inventory.plant(plant) == before  # nothing changed
    assert await world.outbox_count() == outbox
    done = await world.inventory.update_facts(
        world.helper, plant, PlantFactsUpdate(pot_diameter_cm=16), occurrence_id=OccurrenceId(41)
    )
    assert done.pot_diameter_cm == 16 and done.nickname == before.nickname


async def test_set_fact_state_hands_the_answer_to_the_intake_hook(world: World) -> None:
    plant = PlantId(world.ids["aloe"])
    intake = FakeIntake({50: {LazyFact.spot}})
    world.hooks.set_intake(intake)
    await world.inventory.set_fact_state(
        world.helper, plant, LazyFact.spot, FactState.unknown, occurrence_id=OccurrenceId(50)
    )
    assert (await world.inventory.fact_states(plant))[LazyFact.spot] is FactState.unknown
    (answer,) = intake.answers
    assert (answer.facts, answer.state) == ((LazyFact.spot,), FactState.unknown)
    (event,) = (await world.events("fact_state_changed"))[-1:]
    assert event.resolved_occurrence_ids == (50,)


async def test_naming_an_occurrence_with_no_intake_hook_is_not_found(world: World) -> None:
    plant = PlantId(world.ids["aloe"])
    with pytest.raises((NotFound, PermissionDenied)):
        await world.inventory.update_facts(
            world.admin, plant, PlantFactsUpdate(pot_diameter_cm=16), occurrence_id=OccurrenceId(1)
        )
    before = await world.outbox_count()
    await world.inventory.update_facts(world.admin, plant, PlantFactsUpdate(pot_diameter_cm=16))
    assert await world.outbox_count() == before + 1  # without a named question it just works


async def test_the_same_message_id_in_two_chats_maps_to_two_plants(world: World) -> None:
    one, two = PlantId(world.ids["monstera"]), PlantId(world.ids["aloe"])
    await world.message_map.record(100, 5, one)
    await world.message_map.record(200, 5, two)
    assert await world.message_map.lookup(100, 5) == one
    assert await world.message_map.lookup(200, 5) == two
    assert await world.message_map.lookup(300, 5) is None
    await world.message_map.record(100, 5, two)  # the same pair again: the latest plant wins
    assert await world.message_map.lookup(100, 5) == two
    with pytest.raises(NotFound):
        await world.message_map.record(100, 6, PlantId(99999))
    assert await world.message_map.lookup(100, 6) is None

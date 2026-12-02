"""Unique constraints, foreign keys and delete rules."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from plantnurse.db.models import engine as engine_models
from plantnurse.db.models import services
from plantnurse.domain.enums import ArtState

from . import rows
from .conftest import Add


@dataclass
class World:
    """Two members, two plants, a room and a blob: the parents most rows need."""

    admin: int
    helper: int
    plant: int
    other_plant: int
    room: int
    blob: int


@pytest.fixture
async def world(add: Add) -> World:
    admin, helper = rows.user(1), rows.user(2)
    room = rows.room()
    blob = rows.blob("parent")
    await add(admin, helper, room, blob)
    plants = rows.plant(admin.id, "one"), rows.plant(admin.id, "two")
    await add(*plants)
    return World(admin.id, helper.id, plants[0].id, plants[1].id, room.id, blob.id)


async def count(engine: AsyncEngine, table: str) -> int:
    async with AsyncSession(engine) as session:
        return int((await session.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one())


# -- conversations -------------------------------------------------------------------------------


async def test_one_general_conversation_per_member(world: World, add: Add) -> None:
    await add(rows.conversation(world.admin))
    with pytest.raises(IntegrityError):
        await add(rows.conversation(world.admin))
    await add(rows.conversation(world.helper))  # another member's general conversation is fine


async def test_one_conversation_per_member_and_plant(world: World, add: Add) -> None:
    await add(rows.conversation(world.admin, world.plant))
    with pytest.raises(IntegrityError):
        await add(rows.conversation(world.admin, world.plant))
    await add(rows.conversation(world.admin, world.other_plant))  # same member, another plant
    await add(rows.conversation(world.helper, world.plant))  # same plant, another member
    await add(rows.conversation(world.admin))  # the general one is separate from plant ones


# -- unique constraints --------------------------------------------------------------------------

Make = Callable[[World], list[Any]]


def _dup_cases() -> dict[str, tuple[Make, Make]]:
    """Per constraint: rows that make the first insert and rows that repeat the unique value."""

    def users(w: World) -> list[Any]:
        return [rows.user(9)]

    def invites(w: World) -> list[Any]:
        return [rows.invite(w.admin, "same")]

    def blobs(w: World) -> list[Any]:
        return [rows.blob("dup")]

    def attachments(w: World) -> list[Any]:
        return [rows.attachment(w.blob, w.admin, w.plant, operation_id="op-1")]

    def message_plants(w: World) -> list[Any]:
        return [rows.message_plant(w.plant, 5, 6)]

    def occurrences(w: World) -> list[Any]:
        return [rows.occurrence(w.plant, "same-key")]

    def care_ops(w: World) -> list[Any]:
        return [rows.care_event(w.plant, w.admin, operation_id="op-c")]

    def reading_ops(w: World) -> list[Any]:
        return [rows.reading(w.plant, w.admin, operation_id="op-r")]

    def growth_ops(w: World) -> list[Any]:
        return [rows.growth(w.plant, w.admin, operation_id="op-g")]

    def environment(w: World) -> list[Any]:
        return [rows.environment_event(w.plant, "rain:1:2026-12-02")]

    def job_runs(w: World) -> list[Any]:
        return [rows.job_run("run-1")]

    def nudges(w: World) -> list[Any]:
        return [rows.nudge("alert-key")]

    def package_state(w: World) -> list[Any]:
        return [rows.package_state("engine", "k")]

    def analyses(w: World) -> list[Any]:
        return [rows.analysis("cache-1")]

    def profile_version(w: World) -> list[Any]:
        return [rows.species_profile("a b", 1, is_current=False)]

    def art_version(w: World) -> list[Any]:
        return [rows.art_asset("k", 1)]

    def heatmaps(w: World) -> list[Any]:
        return [rows.heatmap(w.room, "hm")]

    def risks_open(w: World) -> list[Any]:
        return [rows.risk(w.plant)]

    return {
        "users.telegram_user_id": (users, users),
        "invites.code_hash": (invites, invites),
        "photo_blobs.hash": (blobs, blobs),
        "photo_attachments.operation_id": (attachments, attachments),
        "message_plants(chat_id, message_id)": (message_plants, message_plants),
        "task_occurrences.idempotency_key": (occurrences, occurrences),
        "care_events.operation_id": (care_ops, care_ops),
        "soil_readings.operation_id": (reading_ops, reading_ops),
        "growth_entries.operation_id": (growth_ops, growth_ops),
        "environment_events.dedupe_key": (environment, environment),
        "job_runs.run_key": (job_runs, job_runs),
        "nudges.idempotency_key": (nudges, nudges),
        "package_state(package, key)": (package_state, package_state),
        "analyses.cache_key": (analyses, analyses),
        "species_profiles(species_key, version)": (profile_version, profile_version),
        "art_assets(key, version)": (art_version, art_version),
        "heatmaps(room_id, key)": (heatmaps, heatmaps),
        "standing_risks open (plant_id, kind)": (risks_open, risks_open),
    }


@pytest.mark.parametrize("name", list(_dup_cases()))
async def test_unique_constraint_rejects_a_duplicate(
    name: str, world: World, add: Add, engine: AsyncEngine
) -> None:
    make, _ = _dup_cases()[name]
    await add(*make(world))
    with pytest.raises(IntegrityError, match="UNIQUE constraint failed"):
        await add(*make(world))


async def test_unique_where_present_allows_many_missing_values(world: World, add: Add) -> None:
    await add(rows.attachment(world.blob, world.admin), rows.attachment(world.blob, world.admin))
    await add(rows.care_event(world.plant, world.admin), rows.care_event(world.plant, world.admin))


async def test_deliveries_and_pages_are_unique_per_recipient(world: World, add: Add) -> None:
    nudge = rows.nudge()
    await add(nudge)
    await add(rows.delivery(nudge.id, world.admin), rows.nudge_page(nudge.id, world.admin, 1))
    with pytest.raises(IntegrityError, match="UNIQUE"):
        await add(rows.delivery(nudge.id, world.admin))
    with pytest.raises(IntegrityError, match="UNIQUE"):
        await add(rows.nudge_page(nudge.id, world.admin, 1, message_id=99))
    await add(rows.delivery(nudge.id, world.helper), rows.nudge_page(nudge.id, world.admin, 2))


async def test_one_current_species_profile_and_one_pending_art_asset(add: Add) -> None:
    await add(rows.species_profile("a b", 1, is_current=False))
    await add(rows.species_profile("a b", 2, is_current=True))
    with pytest.raises(IntegrityError, match="UNIQUE"):
        await add(rows.species_profile("a b", 3, is_current=True))
    await add(rows.art_asset("k", 1, ArtState.pending))
    with pytest.raises(IntegrityError, match="UNIQUE"):
        await add(rows.art_asset("k", 2, ArtState.pending))
    await add(rows.art_asset("k", 3, ArtState.approved))


async def test_a_closed_risk_does_not_block_a_new_one(world: World, add: Add) -> None:
    await add(rows.risk(world.plant, closed=True), rows.risk(world.plant, closed=True))
    await add(rows.risk(world.plant))
    with pytest.raises(IntegrityError, match="UNIQUE"):
        await add(rows.risk(world.plant))


async def test_household_is_a_single_row(add: Add) -> None:
    await add(rows.household(1))
    with pytest.raises(IntegrityError, match="CHECK"):
        await add(rows.household(2))


# -- foreign keys --------------------------------------------------------------------------------


async def test_care_event_for_a_missing_plant_fails(world: World, add: Add) -> None:
    with pytest.raises(IntegrityError, match="FOREIGN KEY"):
        await add(rows.care_event(9999, world.admin))


async def test_a_blob_in_use_cannot_be_deleted(world: World, add: Add, engine: AsyncEngine) -> None:
    await add(rows.attachment(world.blob, world.admin, world.plant))
    async with AsyncSession(engine) as session:
        with pytest.raises(IntegrityError, match="FOREIGN KEY"):
            await session.execute(text("DELETE FROM photo_blobs"))


async def test_an_unused_blob_can_be_deleted(world: World, engine: AsyncEngine) -> None:
    async with AsyncSession(engine) as session:
        await session.execute(text("DELETE FROM photo_blobs"))
        await session.commit()
    assert await count(engine, "photo_blobs") == 0


async def test_purging_a_plant_removes_everything_that_names_it(
    world: World, add: Add, engine: AsyncEngine
) -> None:
    occurrence = rows.occurrence(world.plant)
    await add(occurrence)
    attachment = rows.attachment(world.blob, world.admin, world.plant)
    conversation = rows.conversation(world.admin, world.plant)
    await add(attachment, conversation)
    await add(
        rows.care_event(world.plant, world.admin, occurrence_id=occurrence.id),
        rows.reading(world.plant, world.admin),
        rows.decision(world.plant),
        rows.chat_message(conversation.id),
        rows.message_plant(world.plant),
        rows.risk(world.plant),
        rows.analysis("by-plant", world.plant),
        rows.nudge("single", world.plant),
    )
    async with AsyncSession(engine) as session:
        await session.execute(text("DELETE FROM plants WHERE id = :id"), {"id": world.plant})
        await session.commit()
    for table in (
        "photo_attachments", "care_events", "soil_readings", "task_occurrences", "decisions",
        "conversations", "chat_messages", "message_plants", "standing_risks", "analyses",
        "nudges",
    ):  # fmt: skip
        assert await count(engine, table) == 0, table
    assert await count(engine, "photo_blobs") == 1  # blobs go only through the owner's service
    assert await count(engine, "plants") == 1


async def test_set_null_rules(world: World, add: Add, engine: AsyncEngine) -> None:
    first = rows.occurrence(world.plant, "first")
    await add(first)
    second = rows.occurrence(world.plant, "second", predecessor_id=first.id)
    event = rows.care_event(world.plant, world.admin, occurrence_id=first.id)
    await add(second, event)
    async with AsyncSession(engine) as session:
        await session.execute(text("DELETE FROM task_occurrences WHERE id = :id"), {"id": first.id})
        await session.commit()
    async with AsyncSession(engine) as session:
        assert (await session.get(services.TaskOccurrenceRow, second.id)).predecessor_id is None  # type: ignore[union-attr]
        assert (await session.get(services.CareEventRow, event.id)).occurrence_id is None  # type: ignore[union-attr]


async def test_members_are_never_deleted_out_from_under_their_rows(
    world: World, add: Add, engine: AsyncEngine
) -> None:
    await add(rows.care_event(world.plant, world.helper))
    async with AsyncSession(engine) as session:
        with pytest.raises(IntegrityError, match="FOREIGN KEY"):
            await session.execute(text("DELETE FROM users WHERE id = :id"), {"id": world.helper})


# -- one care message for two members on two pages -----------------------------------------------


async def test_one_message_two_members_two_pages_each(
    world: World, add: Add, engine: AsyncEngine
) -> None:
    nudge = rows.nudge("care:2026-12-02")
    await add(nudge)
    await add(
        rows.delivery(nudge.id, world.admin),
        rows.delivery(nudge.id, world.helper),
        *[
            rows.nudge_page(nudge.id, member, page, message_id=member * 10 + page)
            for member in (world.admin, world.helper)
            for page in (1, 2)
        ],
    )

    async with AsyncSession(engine) as session:
        counts = [
            (await session.execute(select(func.count()).select_from(model))).scalar_one()
            for model in (
                engine_models.NudgeRow,
                engine_models.DeliveryRow,
                engine_models.NudgePageRow,
            )
        ]
    assert counts == [1, 2, 4]

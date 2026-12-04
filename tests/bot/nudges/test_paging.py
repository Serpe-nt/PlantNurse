"""Paging by rendered length, the compact fallback and re-render robustness (brief criteria 16, 17, 25)."""

from __future__ import annotations

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.methods import DeleteMessage, EditMessageText

from plantnurse.bot.nudges.callbacks import NaItem
from plantnurse.bot.ui.text import MESSAGE_LIMIT, rendered_length
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import CareKind, CheckKind, ReadingLevel, Role, TaskKind, TaskOrigin
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.nudges import CareItem, NewNudge
from plantnurse.domain.services import CareInput, NewOccurrence, NewPlant, ReadingInput
from tests.bot.nudges.conftest import ADMIN, HELPER, Runner
from tests.bot.nudges.test_shared import waterings

LONG = 30


async def long_items(runner: Runner, count: int = LONG) -> list[CareItem]:
    """Plants with 64-character names of astral characters, each with a reading (so each has an evidence line)."""
    inventory = runner.world.services.inventory
    admin = runner.actor("alex", Role.admin)
    items = []
    for i in range(count):
        name = f"{i:02d}" + "🌿" * 31 + "x"
        plant = await inventory.create_plant(
            admin, NewPlant(room_id=RoomId(runner.h.ids["living_room"]), nickname=name)
        )
        await runner.world.services.care.record_reading(
            admin, plant.id, ReadingInput(check_kind=CheckKind.top_2cm, level=ReadingLevel.dry)
        )
        today = runner.world.services.store.today()
        occ = await runner.world.services.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=plant.id,
                kind=TaskKind.water,
                origin=TaskOrigin.decision,
                due_on=today,
                earliest_on=today,
                latest_on=today,
                idempotency_key=f"long:{i}",
            ),
        )
        items.append(
            CareItem(
                occurrence_id=occ.id,
                plant_id=plant.id,
                room_id=RoomId(runner.h.ids["living_room"]),
                kind=TaskKind.water,
                origin=TaskOrigin.decision,
                must_do=False,
                alert=False,
                care_state_revision=plant.care_state_revision,
            )
        )
    return items


def pages_of(runner: Runner, uid: int) -> list:  # type: ignore[type-arg]
    return [m for m in runner.h.session.messages(uid) if m.from_bot]


async def test_thirty_long_items_split_within_the_limit_and_every_button_is_on_its_page(
    runner: Runner,
) -> None:
    items = await long_items(runner)
    nudge = await runner.create(await runner.care_content(items), ["anna"])
    await runner.release()
    messages = pages_of(runner, HELPER)
    assert len(messages) > 1
    for message in messages:
        assert rendered_length(message.text) <= MESSAGE_LIMIT
    stored = await runner.world.nudges.pages(nudge.id)
    assert sorted(o for p in stored for o in p.occurrence_ids) == sorted(
        i.occurrence_id for i in items
    )
    for page in stored:
        message = next(m for m in messages if m.message_id == page.message_id)
        shown = {b.callback_data for row in message.rows for b in row}
        for occurrence_id in page.occurrence_ids:
            assert NaItem(occurrence_id=occurrence_id).pack() in shown


async def test_pages_still_fit_after_every_item_has_a_done_by_and_a_claim_line(
    runner: Runner,
) -> None:
    items = await long_items(runner)
    await runner.create(await runner.care_content(items), ["alex", "anna"])
    await runner.release()
    tasks = runner.world.services.tasks
    admin = runner.actor("alex", Role.admin)
    for i, item in enumerate(items):
        if i % 2 == 0:
            await tasks.claim(runner.actor("anna"), item.occurrence_id)
        else:
            await runner.world.services.care.log_care(
                admin, item.plant_id, CareInput(kind=CareKind.water)
            )
    await runner.emit()
    for uid in (ADMIN, HELPER):
        text = "".join(m.text for m in pages_of(runner, uid))
        assert text.count("done by") == LONG // 2
        assert text.count("is on it") == LONG // 2
        for message in pages_of(runner, uid):
            assert rendered_length(message.text) <= MESSAGE_LIMIT


async def test_a_too_long_edit_falls_back_to_the_compact_form(runner: Runner) -> None:
    items = [await runner.item("monstera"), await runner.item("fern")]
    await runner.create(await runner.care_content(items), ["alex", "anna"])
    await runner.release()
    runner.h.session.script_error(
        EditMessageText,
        TelegramBadRequest(EditMessageText(text="x"), "Bad Request: message is too long"),
        chat_id=HELPER,
    )
    await runner.open(ADMIN, "Monstera")
    await runner.tap(ADMIN, "Watered")
    text = runner.text(HELPER)
    assert "done by Alex" in text
    assert "About" not in text  # the compact form drops the technique line


async def test_a_deleted_copy_and_a_blocked_member_do_not_stop_the_others(runner: Runner) -> None:
    items = [await runner.item("monstera"), await runner.item("fern")]
    await runner.create(await runner.care_content(items), ["alex", "anna"])
    await runner.release()
    # Anna deleted her copy: every edit of it fails with "message to edit not found"
    runner.h.session.script_error(
        EditMessageText,
        TelegramBadRequest(EditMessageText(text="x"), "Bad Request: message to edit not found"),
        chat_id=HELPER,
        times=5,
    )
    await runner.open(ADMIN, "Monstera")
    await runner.tap(ADMIN, "Watered")
    assert "done by Alex" in runner.text(ADMIN)
    # and a copy whose member blocked the bot
    runner.h.session.script_error(
        EditMessageText,
        TelegramForbiddenError(EditMessageText(text="x"), "Forbidden: bot was blocked by the user"),
        chat_id=HELPER,
        times=5,
    )
    await runner.open(ADMIN, "Fern")
    await runner.tap(ADMIN, "Watered")
    assert runner.text(ADMIN).count("done by Alex") == 2


_ = (DeleteMessage, NewNudge, PlantId, waterings)

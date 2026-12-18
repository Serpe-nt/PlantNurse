"""QA round 9, batch Q10 (nudges): the asked follow-up answer in words, the snoozed sheet, a double tap on a
claim question, and a photo wait disarmed by Not now."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

from plantnurse.bot.nudges.callbacks import NaAct
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    ObservationKind,
    PhotoSource,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import CompletionInput, NewOccurrence, Occurrence
from tests.bot.nudges.conftest import ADMIN, HELPER, Runner
from tests.bot.nudges.test_bulk_claims import question
from tests.bot.nudges.test_n1 import open_item, to_today
from tests.bot.nudges.test_shared import waterings


async def due_today(runner: Runner, plant: str, kind: TaskKind, **extra: Any) -> Occurrence:
    h = runner.h
    today = h.clock.now().astimezone(ZoneInfo("Europe/Berlin")).date()
    return await h.world.services.tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=PlantId(h.ids[plant]),
            kind=kind,
            origin=TaskOrigin.recurrence,
            due_on=today,
            earliest_on=today,
            latest_on=today,
            idempotency_key=f"qa9q10:{plant}:{kind.value}",
            **extra,
        ),
    )


# -- M026.a11y.1 / M029.a11y.1: the asked answer is named in words ----------------------------------
async def test_the_asked_follow_up_answer_is_named_in_the_sheet_text(runner: Runner) -> None:
    h = runner.h
    await due_today(runner, "calathea", TaskKind.follow_up, observation=ObservationKind.worse)
    await to_today(h)
    await open_item(h, "Calathea")
    assert "Looking for: Worse" in h.screen(ADMIN).text  # not only the primary colour on a button
    buttons = [b for b in h.buttons(ADMIN) if b.callback_data and b.callback_data.startswith("na")]
    acts = {NaAct.unpack(b.callback_data).act for b in buttons if b.callback_data}
    assert {"better", "same", "worse", "growth", "gone"} <= acts


async def test_a_follow_up_with_no_asked_answer_has_no_looking_for_line(runner: Runner) -> None:
    h = runner.h
    await due_today(runner, "calathea", TaskKind.follow_up)
    await to_today(h)
    await open_item(h, "Calathea")
    assert "Looking for" not in h.screen(ADMIN).text


# -- TG-7: the sheet says it was put off -------------------------------------------------------------
async def test_a_snoozed_sheet_says_it_was_put_off_and_still_offers_the_care(
    runner: Runner,
) -> None:
    h = runner.h
    occ = await due_today(runner, "monstera", TaskKind.water)
    await to_today(h)
    await open_item(h, "Monstera")
    assert "Put off until" not in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Snooze to tomorrow")
    task = await h.world.services.tasks.get(occ.id)
    assert task.state is TaskState.snoozed
    text = h.screen(ADMIN).text
    assert "Put off until" in text and "You can still do it now" in text
    labels = [b.text for b in h.buttons(ADMIN)]
    assert any("Watered" in x for x in labels)  # real care is never refused
    assert not any("Snooze" in x for x in labels)


# -- B030.mistakes.1: a double tap on "Yes, watered" records one watering ----------------------------
async def test_a_double_tap_on_yes_watered_records_one_watering(runner: Runner) -> None:
    item = await runner.item("monstera")
    await runner.create(await runner.care_content([item]), ["alex", "anna"])
    await runner.release()
    await runner.open(HELPER, "Monstera")
    await runner.tap(HELPER, "I'll water this")
    runner.h.clock.advance(timedelta(hours=2, minutes=1))
    await runner.world.services.tasks.expire_claims(runner.h.clock.now())
    await runner.emit()
    await runner.create(question(runner, item), ["anna"], key="claim:1")
    await runner.release()
    yes = runner.h.button(HELPER, "Yes, watered").callback_data
    assert yes is not None
    mid = runner.h.screen(HELPER).message_id
    await runner.tap_data(HELPER, mid, yes)
    assert len(waterings(runner)) == 1
    await runner.tap_data(HELPER, mid, yes)  # the second tap of a double tap, or an old copy
    assert len(waterings(runner)) == 1


async def test_yes_watered_after_someone_else_did_it_is_still_recorded(runner: Runner) -> None:
    item = await runner.item("monstera")
    await runner.create(await runner.care_content([item]), ["alex", "anna"])
    await runner.release()
    await runner.open(HELPER, "Monstera")
    await runner.tap(HELPER, "I'll water this")
    runner.h.clock.advance(timedelta(hours=2, minutes=1))
    await runner.world.services.tasks.expire_claims(runner.h.clock.now())
    await runner.emit()
    await runner.create(question(runner, item), ["anna"], key="claim:1")
    await runner.release()
    plant = await runner.world.services.inventory.plant(item.plant_id)
    await runner.world.services.tasks.complete(  # Alex marks it done meanwhile
        runner.actor("alex"),
        item.occurrence_id,
        plant.care_state_revision,
        CompletionInput(response=TaskResponse.watered),
        operation_id="qa9q10:alex",
    )
    await runner.tap(HELPER, "Yes, watered")
    assert len(waterings(runner)) == 2  # Anna's own watering is real care too


# -- B044.mistakes.1: Not now disarms the photo wait that Send photo armed ---------------------------
async def test_not_now_after_send_photo_does_not_take_the_next_photo(runner: Runner) -> None:
    item = await runner.sheet("basil", TaskKind.photo_request)
    await runner.tap(HELPER, "Send photo")
    await runner.tap(HELPER, "Not now")
    assert (await runner.world.services.tasks.get(item.occurrence_id)).state is TaskState.done
    runner.h.session.photo(HELPER)
    runner.h.clock.advance(timedelta(seconds=2))
    await runner.h.pump()
    taken = [
        a
        for a in runner.world.services.store.attachments.values()
        if a.source is PhotoSource.photo_request
    ]
    assert taken == []

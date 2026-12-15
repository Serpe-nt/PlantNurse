"""QA round 3 fixes N1 (nudges side): redirects, stale questions, archived plants, cadence page limits and race."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import SendMessage

from plantnurse.bot.nudges.cadence import answer_key, record_pages, sent_codes
from plantnurse.bot.nudges.callbacks import NaItem
from plantnurse.bot.nudges.render import estimate_sentence
from plantnurse.bot.nudges.runtime import Nudges
from plantnurse.bot.ui.constants import ERROR_LINE, GONE_LINE, QUESTION_DONE_LINE
from plantnurse.bot.ui.text import MESSAGE_LIMIT, rendered_length
from plantnurse.bot.ui.theme import WAITING_FOR
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    ChoreCadence,
    LazyFact,
    PlantStatus,
    Role,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.errors import NotFound
from plantnurse.domain.events import PlantPurgedEvent
from plantnurse.domain.ids import MemberId, NudgeId, PlantId, RoomId
from plantnurse.domain.nudges import CadenceQuestion, OverdueTroublePayload, UrgentAlertContent
from plantnurse.domain.services import CompletionInput, NewOccurrence, NewPlant
from tests.bot.nudges.conftest import ADMIN, HELPER, Harness, Runner
from tests.bot.nudges.test_paging import long_items, pages_of
from tests.bot.nudges.test_shared import two_copies


async def question(h: Harness, key: str = "aloe", fact: LazyFact = LazyFact.pot) -> Any:
    """A setup-question occurrence for a plant, due today."""
    today = h.clock.now().astimezone(ZoneInfo("Europe/Berlin")).date()
    return await h.world.services.tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=PlantId(h.ids[key]),
            kind=TaskKind.intake_question,
            origin=TaskOrigin.intake_question,
            due_on=today,
            earliest_on=today,
            latest_on=today,
            idempotency_key=f"n1:{key}:{fact.value}",
            payload={"fact": fact.value},
        ),
    )


async def to_today(h: Harness) -> None:
    h.session.text(ADMIN, "/start")
    await h.pump()
    await h.tap_and_pump(ADMIN, "Today")


async def open_item(h: Harness, word: str) -> None:
    label = next(b.text for b in h.buttons(ADMIN) if word in b.text)
    await h.tap_and_pump(ADMIN, label)


def on_today(h: Harness) -> bool:
    return h.screen(ADMIN).text.startswith("📅")


# -- 2: a Today setup-question item does not leave a redirecting entry on the stack --------------
async def test_back_from_a_today_question_returns_to_today(runner: Runner) -> None:
    h = runner.h
    await question(h)
    await to_today(h)
    await open_item(h, "Aloe")
    assert "Its pot" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Back")
    assert on_today(h)


async def test_answering_a_today_question_returns_to_today_not_to_the_question(
    runner: Runner,
) -> None:
    h = runner.h
    occ = await question(h)
    await to_today(h)
    await open_item(h, "Aloe")
    await h.tap_and_pump(ADMIN, "I don't know")
    assert on_today(h)
    assert (await h.world.services.tasks.get(occ.id)).state is not TaskState.open
    await h.tap_and_pump(ADMIN, "Back")
    assert not h.screen(ADMIN).text.startswith("❓")


# -- 3: a stale setup-question item says so --------------------------------------------------------
async def test_an_item_for_an_answered_question_does_not_reopen_it(runner: Runner) -> None:
    h = runner.h
    occ = await question(h)
    await to_today(h)
    await open_item(h, "Aloe")
    await h.tap_and_pump(ADMIN, "I don't know")
    h.session.callback(ADMIN, h.screen(ADMIN).message_id, NaItem(occurrence_id=occ.id).pack())
    h.clock.advance(timedelta(seconds=2))
    await h.pump()
    text = h.screen(ADMIN).text
    assert QUESTION_DONE_LINE in text and "❓" not in text.split("\n")[0]


async def test_answering_a_question_withdrawn_meanwhile_is_a_plain_line(runner: Runner) -> None:
    h = runner.h
    occ = await question(h)
    await to_today(h)
    await open_item(h, "Aloe")
    await runner.world.services.tasks.supersede(SYSTEM, occ.id)  # lapse withdraws it
    await h.tap_and_pump(ADMIN, "I don't know")
    text = h.screen(ADMIN).text
    assert QUESTION_DONE_LINE in text and ERROR_LINE not in text


# -- 6: the action sheet opened from Today has Back ------------------------------------------------
async def test_the_action_sheet_from_today_has_back(runner: Runner) -> None:
    h = runner.h
    await h.make_due("fern", TaskKind.water)
    await to_today(h)
    await open_item(h, "Fern")
    assert any("Back" in b.text for b in h.buttons(ADMIN))
    await h.tap_and_pump(ADMIN, "Back")
    assert on_today(h)


# -- 7 and 8: an archived plant on a care message -------------------------------------------------
async def test_undo_after_the_plant_was_archived_still_redraws_the_page(runner: Runner) -> None:
    items, _ = await two_copies(runner, "monstera", "fern")
    await runner.open(HELPER, "Fern")
    await runner.tap(HELPER, "Watered")
    plant = items[1].plant_id
    await runner.world.services.inventory.archive(runner.actor("alex", Role.admin), plant)
    await runner.emit()
    assert any("Undo" in label for label in runner.labels(HELPER))
    await runner.tap(HELPER, "Undo")
    text = runner.text(HELPER)
    assert GONE_LINE not in text and "Plant round" in text  # the page, not an error screen
    assert "Fern" in text


async def test_an_item_withdrawn_by_archiving_is_not_called_handled(runner: Runner) -> None:
    await runner.sheet("fern", TaskKind.water)
    admin = runner.actor("alex", Role.admin)
    await runner.world.services.inventory.archive(admin, runner.plant("fern"))
    await runner.emit()
    text = runner.text(HELPER)
    assert "withdrawn" in text and "already handled" not in text


# -- 11: the "waiting too long" alert reads as a sentence -------------------------------------------
async def test_the_waiting_too_long_alert_names_the_task_as_a_noun_phrase(runner: Runner) -> None:
    item = await runner.item("fern", TaskKind.check, days_late=2)
    now = runner.h.clock.now()
    await runner.create(
        UrgentAlertContent(
            key="overdue_trouble:n1",
            plant_ids=(runner.plant("fern"),),
            payload=OverdueTroublePayload(
                occurrence_id=item.occurrence_id,
                task_kind=TaskKind.check,
                original_latest_on=now.date(),
                status=PlantStatus.stressed,
            ),
            raised_at=now,
        ),
        ["anna"],
        plant_id=runner.plant("fern"),
    )
    await runner.release()
    text = runner.text(HELPER)
    assert "has been waiting for a soil check since" in text


def test_every_task_kind_has_a_waiting_for_phrase() -> None:
    assert set(WAITING_FOR) == set(TaskKind)


# -- 12: a wall of cadence questions is split within both limits ----------------------------------
NAMES = [
    "Monstera deliciosa", "Golden pothos", "Fiddle leaf fig", "Snake plant", "Peace lily",
    "ZZ plant", "Calathea orbifolia", "Aloe vera", "Boston fern", "Rubber plant", "String of pearls",
]  # fmt: skip
KINDS = (TaskKind.rotate, TaskKind.clean_leaves, TaskKind.pest_check, TaskKind.repot_check)


async def wall(runner: Runner, names: list[str]) -> tuple[Any, Any, list[CadenceQuestion]]:
    inventory = runner.world.services.inventory
    admin = runner.actor("alex", Role.admin)
    questions: list[CadenceQuestion] = []
    for name in names:
        plant = await inventory.create_plant(
            admin, NewPlant(room_id=RoomId(runner.h.ids["living_room"]), nickname=name)
        )
        questions += [CadenceQuestion(plant_id=plant.id, kind=k) for k in KINDS]
    item = await runner.item("fern")
    content = await runner.care_content([item], cadence_questions=tuple(questions))
    nudge = await runner.create(content, ["anna"])
    await runner.release()
    return nudge, item, questions


def buttons_of(message: Any) -> int:
    return sum(len(row) for row in message.rows)


async def test_44_questions_are_delivered_over_pages_within_both_limits(runner: Runner) -> None:
    nudge, _, questions = await wall(runner, NAMES)
    messages = pages_of(runner, HELPER)
    assert len(messages) > 1
    for m in messages:
        assert rendered_length(m.text) <= MESSAGE_LIMIT and buttons_of(m) <= 100
    asked = sum(m.text.count("was left 3 times") for m in messages)
    assert asked == len(questions)  # every question once, none lost
    assert (await runner.state_of(nudge, "anna")).value == "sent"


async def test_a_page_with_questions_still_redraws_and_answering_stays_within_the_limit(
    runner: Runner,
) -> None:
    _, item, _ = await wall(runner, NAMES)
    first = pages_of(runner, HELPER)[0]
    await runner.world.services.tasks.complete(
        runner.actor("anna"),
        item.occurrence_id,
        (await runner.world.services.inventory.plant(item.plant_id)).care_state_revision,
        CompletionInput(response=TaskResponse.watered),
        operation_id="n1-done",
    )
    await runner.emit()
    await runner.settle()
    assert pages_of(runner, HELPER)[0].text != first.text  # not frozen
    last = runner.h.screen(HELPER)
    await runner.tap_data(
        HELPER,
        last.message_id,
        next(
            b.callback_data
            for b in runner.h.buttons(HELPER)
            if b.text.endswith("Keep") and b.callback_data
        ),
    )
    for m in pages_of(runner, HELPER):
        assert rendered_length(m.text) <= MESSAGE_LIMIT and buttons_of(m) <= 100


# -- 13: two members answer at once -----------------------------------------------------------------
async def test_two_answers_at_once_leave_one_answer_in_the_engine_and_in_both_copies(
    runner: Runner,
) -> None:
    h = runner.h
    item = await runner.item("fern")
    ask = CadenceQuestion(plant_id=runner.plant("fern"), kind=TaskKind.rotate)
    await runner.create(
        await runner.care_content([item], cadence_questions=(ask,)), ["alex", "anna"]
    )
    await runner.release()
    engine = runner.world.engine
    real, calls = engine.set_chore_cadence, []

    async def slow(*args: Any, **kwargs: Any) -> Any:
        calls.append(args[3])
        await asyncio.sleep(0.1)  # the second tap arrives while the first is in the engine
        return await real(*args, **kwargs)

    engine.set_chore_cadence = slow
    stop = next(b.callback_data for b in h.buttons(ADMIN) if b.text == "Stop for this plant")
    half = next(b.callback_data for b in h.buttons(HELPER) if b.text == "Half as often")
    assert stop is not None and half is not None
    h.session.callback(ADMIN, h.screen(ADMIN).message_id, stop)
    h.session.callback(HELPER, h.screen(HELPER).message_id, half)
    h.clock.advance(timedelta(seconds=2))
    await h.pump()
    await asyncio.sleep(0.2)
    await runner.emit()
    assert len(calls) == 1  # only the answer that won the claim reached the engine
    winner = (await engine.chore_cadences(runner.plant("fern")))[TaskKind.rotate]
    word = {ChoreCadence.stopped: "stopped for this plant.", ChoreCadence.half: "half as often."}[
        winner
    ]
    for uid in (ADMIN, HELPER):
        assert f"Rotate (Fern): {word}" in runner.text(uid)


async def test_a_refused_answer_gives_the_claim_back(runner: Runner) -> None:
    item = await runner.item("fern")
    ask = CadenceQuestion(plant_id=runner.plant("fern"), kind=TaskKind.rotate)
    await runner.create(await runner.care_content([item], cadence_questions=(ask,)), ["anna"])
    await runner.release()
    engine = runner.world.engine
    real = engine.set_chore_cadence

    async def refuse(*_a: Any, **_k: Any) -> None:
        raise NotFound("plant", 1)

    engine.set_chore_cadence = refuse
    await runner.tap(HELPER, "Half as often")
    engine.set_chore_cadence = real
    await runner.tap(HELPER, "Half as often")  # the question is open again, and now it works
    assert "Rotate (Fern): half as often." in runner.text(HELPER)
    assert (await engine.chore_cadences(runner.plant("fern"))) == {
        TaskKind.rotate: ChoreCadence.half
    }


# -- 14: a purged plant's answers go with it --------------------------------------------------------
async def test_a_purged_plants_cadence_answers_are_forgotten(runner: Runner) -> None:
    item = await runner.item("fern")
    ask = CadenceQuestion(plant_id=runner.plant("fern"), kind=TaskKind.rotate)
    await runner.create(await runner.care_content([item], cadence_questions=(ask,)), ["anna"])
    await runner.release()
    await runner.tap(HELPER, "Keep")
    state = runner.h.app.container.state_for("bot")
    key = answer_key(runner.plant("fern"), TaskKind.rotate)
    assert key in await state.list("cadence_answered:")
    await runner.deliver(
        PlantPurgedEvent(
            plant_id=runner.plant("fern"), blob_hashes=(), occurred_at=runner.h.clock.now()
        )
    )
    assert await state.list("cadence_answered:") == {}


# -- follow-ups: a retry after a failed send, an emptied page, a message without a record ------------
LONG_NAMES = [f"N{i:02d}" + "🌿" * 30 for i in range(12)]


def within_limits(runner: Runner) -> int:
    """Every message to the helper is inside both limits; returns the number of question lines."""
    total = 0
    for m in pages_of(runner, HELPER):
        assert rendered_length(m.text) <= MESSAGE_LIMIT and buttons_of(m) <= 100
        total += m.text.count("was left 3 times")
    return total


async def test_a_retry_after_a_failed_send_delivers_every_question_exactly_once(
    runner: Runner,
) -> None:
    inventory = runner.world.services.inventory
    admin = runner.actor("alex", Role.admin)
    questions: list[CadenceQuestion] = []
    for name in LONG_NAMES:
        plant = await inventory.create_plant(
            admin, NewPlant(room_id=RoomId(runner.h.ids["living_room"]), nickname=name)
        )
        questions += [CadenceQuestion(plant_id=plant.id, kind=k) for k in KINDS]
    items = await long_items(runner, 12)
    nudge = await runner.create(
        await runner.care_content(items, cadence_questions=tuple(questions)), ["anna"]
    )
    session = runner.h.session
    real = session.make_request
    sends = {"n": 0}

    async def flaky(bot: Any, method: Any, timeout: Any = None) -> Any:
        if isinstance(method, SendMessage) and method.chat_id == HELPER:
            sends["n"] += 1
            if sends["n"] == 4:  # the fourth page never arrives
                session.calls.append(method)
                raise TelegramNetworkError(method=method, message="Request timeout error")
        return await real(bot, method, timeout)

    session.make_request = flaky  # type: ignore[method-assign]
    await runner.release()
    runner.h.clock.advance(timedelta(minutes=5))
    await runner.release()
    assert within_limits(runner) == len(questions)  # every question once, none twice
    assert (await runner.state_of(nudge, "anna")).value == "sent"


async def test_a_page_planned_again_without_questions_forgets_the_old_plan(runner: Runner) -> None:
    rt = Nudges(runner.h.app.container)
    nudge, member = NudgeId(1), MemberId(runner.h.ids["anna"])
    ask = CadenceQuestion(plant_id=runner.plant("fern"), kind=TaskKind.rotate)
    await record_pages(rt, nudge, member, {1: (ask,), 2: ()})
    assert await sent_codes(rt, nudge, member, [1, 2]) == {f"{int(ask.plant_id)}:rotate"}
    await record_pages(rt, nudge, member, {1: ()})  # the retry planned no question for page 1
    assert await sent_codes(rt, nudge, member, [1, 2]) == set()


async def test_a_message_without_a_page_record_still_fits_its_limits(runner: Runner) -> None:
    _, item, _ = await wall(runner, NAMES)
    state = runner.h.app.container.state_for("bot")
    async with runner.h.app.container.db.transaction() as session:
        for key in await state.list("cadence_pages:"):
            await state.delete(session, key)  # as if it was sent before the record existed
    await runner.world.services.tasks.complete(
        runner.actor("anna"),
        item.occurrence_id,
        (await runner.world.services.inventory.plant(item.plant_id)).care_state_revision,
        CompletionInput(response=TaskResponse.watered),
        operation_id="n1-legacy",
    )
    await runner.emit()
    await runner.settle()
    assert 0 < within_limits(runner) < len(NAMES) * len(KINDS)  # some fit, none overflows


def test_an_estimate_in_any_case_is_not_labelled_twice() -> None:
    assert (
        estimate_sentence("Probably dry by Friday (Estimate).")
        == "Probably dry by Friday (Estimate)"
    )

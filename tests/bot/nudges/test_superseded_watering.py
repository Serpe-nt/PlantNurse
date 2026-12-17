"""A watering the engine superseded is "advice changed", not "handled" (care-rules 5.3 stale buttons)."""

from __future__ import annotations

from datetime import timedelta

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import CareKind, CheckKind, ReadingLevel, Role, TaskKind, TaskState
from plantnurse.domain.nudges import CareItem
from plantnurse.domain.services import CareInput, ReadingInput
from tests.bot.nudges.conftest import HELPER, Runner
from tests.bot.nudges.test_bulk_claims import question
from tests.bot.nudges.test_shared import two_copies, waterings


async def stale_sheet(runner: Runner, kind: TaskKind = TaskKind.water) -> CareItem:
    """Anna has the sheet open; Alex then records a wet reading and the engine supersedes the item."""
    items, _ = await two_copies(runner, "monstera", "fern")
    item = items[0]
    await runner.tap(HELPER, "2")
    await runner.world.services.care.record_reading(
        runner.actor("alex", Role.admin),
        item.plant_id,
        ReadingInput(check_kind=CheckKind.top_2cm, level=ReadingLevel.wet),
    )
    await runner.world.services.tasks.supersede(SYSTEM, item.occurrence_id)
    return item


async def test_a_superseded_watering_tap_shows_the_position_and_offers_i_already_watered_it(
    runner: Runner,
) -> None:
    await stale_sheet(runner)
    await runner.tap(HELPER, "Watered", emit=False)
    text = runner.text(HELPER)
    assert "no longer needed" not in text
    assert "The advice has changed" in text
    assert "wet" in text.lower() and "Alex" in text  # the engine's evidence, as given
    assert any("I already watered it" in label for label in runner.labels(HELPER))
    assert waterings(runner) == []


async def test_i_already_watered_it_records_one_watering_and_a_double_press_still_one(
    runner: Runner,
) -> None:
    item = await stale_sheet(runner)
    await runner.tap(HELPER, "Watered", emit=False)
    data = runner.h.button(HELPER, "I already watered it").callback_data
    assert data is not None and len(data.encode()) <= 64
    mid = runner.h.screen(HELPER).message_id
    await runner.tap_data(HELPER, mid, data)
    await runner.tap_data(HELPER, mid, data)
    entries = waterings(runner)
    assert len(entries) == 1
    assert entries[0].kind is CareKind.water and entries[0].member_id == runner.member("anna")
    occ = await runner.world.services.tasks.get(item.occurrence_id)
    assert occ.state is TaskState.superseded  # it stays superseded


async def test_a_superseded_refill_is_recorded_as_a_refill(runner: Runner) -> None:
    item = await runner.sheet("pothos_reservoir", TaskKind.refill)
    await runner.world.services.tasks.supersede(SYSTEM, item.occurrence_id)
    await runner.tap(HELPER, "Refilled", emit=False)
    await runner.tap(HELPER, "I already refilled it")
    assert [e.kind for e in runner.care() if e.voided_at is None] == [CareKind.refill]


async def test_a_superseded_check_and_a_cancelled_watering_still_say_no_longer_needed(
    runner: Runner,
) -> None:
    check = await runner.sheet("fern", TaskKind.check)
    await runner.world.services.tasks.supersede(SYSTEM, check.occurrence_id)
    await runner.tap(HELPER, "Still moist", emit=False)
    assert "This one is no longer needed." in runner.text(HELPER)
    assert not any("already watered" in label for label in runner.labels(HELPER))
    water = await runner.sheet("monstera")
    await runner.world.services.tasks.cancel(
        runner.actor("alex", Role.admin), water.occurrence_id, reason="plant moved"
    )
    await runner.tap(HELPER, "Watered", emit=False)
    assert "This one is no longer needed." in runner.text(HELPER)
    assert not any("watered" in label.lower() for label in runner.labels(HELPER))
    assert waterings(runner) == []


async def test_a_done_watering_still_shows_who_and_offers_i_watered_it_too(
    runner: Runner,
) -> None:
    await two_copies(runner)
    await runner.tap(HELPER, "2")
    await runner.world.services.care.log_care(
        runner.actor("alex", Role.admin), runner.plant("monstera"), CareInput(kind=CareKind.water)
    )
    await runner.tap(HELPER, "Watered", emit=False)
    assert "Alex" in runner.text(HELPER) and "The advice has changed" not in runner.text(HELPER)
    assert any("I watered it too" in label for label in runner.labels(HELPER))


async def test_yes_watered_on_a_superseded_claim_question_still_records_the_watering(
    runner: Runner,
) -> None:
    item = await runner.item("monstera")
    await runner.open_claim(item)
    runner.h.clock.advance(timedelta(hours=2, minutes=1))
    await runner.world.services.tasks.expire_claims(runner.h.clock.now())
    await runner.create(question(runner, item), ["anna"], key="claim:s")
    await runner.release()
    await runner.world.services.tasks.supersede(
        SYSTEM, item.occurrence_id
    )  # after the question went out
    await runner.tap(HELPER, "Yes, watered", emit=False)
    assert len(waterings(runner)) == 1


async def pending_question(runner: Runner) -> CareItem:
    """A claim question out to Anna for an open watering whose claim expired."""
    item = await runner.item("monstera")
    await runner.open_claim(item)
    runner.h.clock.advance(timedelta(hours=2, minutes=1))
    await runner.world.services.tasks.expire_claims(runner.h.clock.now())
    await runner.create(question(runner, item), ["anna"], key="claim:r")
    await runner.release()
    assert "Did you water Monstera?" in runner.text(HELPER)
    return item


async def test_a_claim_question_rerendered_after_supersession_offers_i_already_watered_it(
    runner: Runner,
) -> None:
    item = await pending_question(runner)
    await runner.world.services.tasks.supersede(SYSTEM, item.occurrence_id)
    await runner.emit()  # the event re-renders the question
    text = runner.text(HELPER)
    assert "The advice has changed" in text and "no longer on the list" not in text
    data = runner.h.button(HELPER, "I already watered it").callback_data
    assert data is not None and len(data.encode()) <= 64
    mid = runner.h.screen(HELPER).message_id
    await runner.tap_data(HELPER, mid, data)
    await runner.tap_data(HELPER, mid, data)
    assert len(waterings(runner)) == 1
    assert "is recorded" in runner.text(HELPER)
    assert not any("already watered" in label for label in runner.labels(HELPER))
    occ = await runner.world.services.tasks.get(item.occurrence_id)
    assert occ.state is TaskState.superseded


async def test_another_care_kind_does_not_hide_i_already_watered_it(runner: Runner) -> None:
    item = await pending_question(runner)
    await runner.world.services.tasks.supersede(SYSTEM, item.occurrence_id)
    await runner.world.services.care.log_care(
        runner.actor("anna"), item.plant_id, CareInput(kind=CareKind.mist)
    )
    await runner.emit()  # the re-render sees the mist, which is not a watering
    assert any("I already watered it" in label for label in runner.labels(HELPER))
    assert "is recorded" not in runner.text(HELPER)


async def test_a_claim_question_for_a_cancelled_watering_says_no_longer_on_the_list(
    runner: Runner,
) -> None:
    item = await pending_question(runner)
    await runner.world.services.tasks.cancel(
        runner.actor("alex", Role.admin), item.occurrence_id, reason="plant moved"
    )
    await runner.emit()
    assert "Monstera is no longer on the list." in runner.text(HELPER)
    assert runner.labels(HELPER) == []


async def test_a_claim_answer_for_a_vanished_occurrence_does_not_crash(runner: Runner) -> None:
    item = await pending_question(runner)
    data = runner.h.button(HELPER, "Yes, watered").callback_data
    assert data is not None
    runner.world.services.store.occurrences.pop(item.occurrence_id)
    await runner.tap_data(HELPER, runner.h.screen(HELPER).message_id, data)
    assert waterings(runner) == []


async def test_bulk_skips_a_superseded_watering_with_the_advice_changed_line(
    runner: Runner,
) -> None:
    items = [await runner.item("monstera"), await runner.item("sansevieria")]
    await runner.create(await runner.care_content(items), ["alex", "anna"])
    await runner.release()
    await runner.tap(HELPER, "Mark 2 waterings done")
    await runner.world.services.tasks.supersede(SYSTEM, items[0].occurrence_id)
    await runner.tap(HELPER, "Yes, mark", emit=False)
    text = runner.text(HELPER)
    assert "Skipped Monstera: the advice changed, check it first." in text
    assert "Marked 1 watering done." in text
    assert len(waterings(runner)) == 1

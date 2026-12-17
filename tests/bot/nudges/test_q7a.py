"""QA round 7: purged plants, claim and snooze notices, cadence answers, the More line and undo buttons."""

from __future__ import annotations

from datetime import timedelta

from plantnurse.bot.nudges.copy import COPY
from plantnurse.domain.enums import CareKind, ChoreCadence, Language, Role, TaskKind, TaskState
from plantnurse.domain.services import CareInput
from tests.bot.nudges.conftest import ADMIN, HELPER, Runner
from tests.bot.nudges.test_bulk_claims import question as claim_question
from tests.bot.nudges.test_cadence import cadences, send
from tests.bot.nudges.test_cadence import question as cadence_question
from tests.bot.nudges.test_more import sent
from tests.bot.nudges.test_shared import waterings


async def test_a_purge_redraws_every_copy_and_closes_a_sheet_open_on_the_purged_item(
    runner: Runner,
) -> None:
    items = [
        await runner.item("monstera"),
        await runner.item("monstera", TaskKind.clean_leaves),
        await runner.item("fern"),
    ]
    await runner.create(await runner.care_content(items), ["alex", "anna"])
    await runner.release()
    await runner.open(ADMIN, "Monstera")  # Alex has a sheet open on a Monstera item
    assert any("Watered" in label for label in runner.labels(ADMIN))
    await runner.world.services.inventory.purge(
        runner.actor("alex", Role.admin), runner.plant("monstera")
    )
    await runner.settle()
    for uid in (ADMIN, HELPER):
        assert "Monstera" not in runner.text(uid) and "Fern" in runner.text(uid)
        assert not any("Watered" in label or "Snooze" in label for label in runner.labels(uid))
        assert len([x for x in runner.labels(uid) if x[0].isdigit()]) == 1  # only the fern's number


async def test_a_claim_tap_after_the_claim_expired_does_not_say_someone_is_on_it(
    runner: Runner,
) -> None:
    item = await runner.sheet("monstera", uid=ADMIN)
    await runner.world.services.tasks.claim(runner.actor("anna"), item.occurrence_id)  # not relayed
    runner.h.clock.advance(timedelta(hours=2, minutes=5))
    await runner.world.services.tasks.expire_claims(runner.h.clock.now())
    await runner.tap(ADMIN, "I'll water this", emit=False)  # the button of before the claim
    text = runner.text(ADMIN)
    assert "is on it" not in text.split("\n")[0]
    assert "claimed by Anna, not confirmed" in text


async def test_a_repeated_snooze_tap_shows_no_error_after_the_first_one_worked(
    runner: Runner,
) -> None:
    item = await runner.sheet("monstera", TaskKind.rotate)
    data = runner.h.button(HELPER, "Snooze").callback_data
    assert data is not None
    mid = runner.h.screen(HELPER).message_id
    await runner.tap_data(HELPER, mid, data)
    await runner.tap_data(HELPER, mid, data)
    assert COPY.t(Language.en, "line.snooze_refused") not in runner.text(HELPER)
    occ = await runner.world.services.tasks.get(item.occurrence_id)
    assert occ.state is TaskState.snoozed


async def test_an_old_cadence_button_does_not_answer_for_a_plant_that_took_a_purged_ones_id(
    runner: Runner,
) -> None:
    await send(runner, cadence_question(runner, "fern"))
    fern = runner.plant("fern")
    later = runner.h.clock.now() + timedelta(
        hours=1
    )  # as if the plant were added after the message
    runner.world.services.store.set_plant(fern, added_at=later)
    await runner.tap(HELPER, "Stop for this plant", emit=False)
    assert cadences(runner) == {}
    assert COPY.t(Language.en, "line.cadence_gone") in runner.text(HELPER)


async def test_a_cadence_answer_lost_before_the_engine_write_can_be_given_again(
    runner: Runner,
) -> None:
    await send(runner, cadence_question(runner, "fern"))
    fern = runner.plant("fern")
    container = runner.h.app.container
    async with container.db.transaction() as session:  # what a crash after the claim leaves behind
        await container.state_for("bot").set(
            session, f"cadence_answered:{int(fern)}:rotate", "half"
        )
    assert "Half as often" in runner.labels(HELPER)  # still a question: the engine never heard it
    await runner.tap(HELPER, "Half as often")
    assert cadences(runner) == {(fern, TaskKind.rotate): ChoreCadence.half}
    assert "half as often" in runner.text(HELPER)


async def test_yes_watered_is_recorded_when_the_claim_was_dropped_meanwhile(runner: Runner) -> None:
    item = await runner.item("monstera")
    await runner.create(await runner.care_content([item]), ["alex", "anna"])
    await runner.release()
    await runner.open(HELPER, "Monstera")
    await runner.tap(HELPER, "I'll water this")
    runner.h.clock.advance(timedelta(hours=2, minutes=1))
    await runner.world.services.tasks.expire_claims(runner.h.clock.now())
    await runner.create(claim_question(runner, item), ["anna"], key="claim:q7")
    await runner.release()
    await runner.world.services.tasks.release_claim(
        runner.actor("alex", Role.admin), item.occurrence_id
    )  # the claim is gone (snoozed, done or cancelled would drop it as well)
    await runner.tap(HELPER, "Yes, watered", emit=False)
    assert len(waterings(runner)) == 1
    assert waterings(runner)[0].member_id == runner.member("anna")


async def test_the_more_line_of_an_archived_plant_does_not_say_all_done(runner: Runner) -> None:
    await sent(runner)
    await runner.world.services.inventory.archive(
        runner.actor("alex", Role.admin), runner.plant("monstera")
    )
    await runner.settle()
    text = runner.text(HELPER)
    assert "all done" not in text
    assert "3 more tasks, no longer needed" in text


async def test_the_more_line_counts_only_done_items_as_done(runner: Runner) -> None:
    _, behind = await sent(runner)
    tasks = runner.world.services.tasks
    await tasks.cancel(runner.actor("alex", Role.admin), behind[0].occurrence_id, reason="x")
    await runner.settle()
    assert "2 more tasks" in runner.text(HELPER) and "done)" not in runner.text(HELPER)


def test_the_withdrawn_more_line_has_every_ukrainian_plural_form() -> None:
    for count in (1, 2, 5, 11):
        text = COPY.n(Language.uk, "more.gone", count, mark="x", name="N")
        assert str(count) in text and "{" not in text


async def test_one_care_entry_that_resolved_two_items_gets_one_undo_button(runner: Runner) -> None:
    items = [await runner.item("fern"), await runner.item("fern", TaskKind.check)]
    await runner.create(await runner.care_content(items), ["alex", "anna"])
    await runner.release()
    await runner.world.services.care.log_care(
        runner.actor("anna"), runner.plant("fern"), CareInput(kind=CareKind.water)
    )
    await runner.settle()
    done = [
        (await runner.world.services.tasks.get(i.occurrence_id)).state is TaskState.done
        for i in items
    ]
    assert all(done), done  # the watering resolved the open check too
    assert len([x for x in runner.labels(HELPER) if x.startswith("↩ Undo")]) == 1

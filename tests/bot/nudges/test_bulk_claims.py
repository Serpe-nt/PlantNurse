"""Bulk completion and claims (brief criteria 14 and 15)."""

from __future__ import annotations

from datetime import timedelta

from plantnurse.domain.enums import ClaimState, ReadingLevel, TaskKind, TaskState
from plantnurse.domain.nudges import CareItem, ClaimQuestionContent
from plantnurse.domain.services import ReadingInput
from tests.bot.nudges.conftest import ADMIN, HELPER, Runner
from tests.bot.nudges.test_shared import waterings


def question(runner: Runner, item: CareItem) -> ClaimQuestionContent:
    now = runner.h.clock.now()
    return ClaimQuestionContent(
        occurrence_id=item.occurrence_id,
        plant_id=item.plant_id,
        member_id=runner.member("anna"),
        task_kind=TaskKind.water,
        claimed_at=now - timedelta(hours=2),
        expired_at=now,
    )


async def mixed(runner: Runner):  # type: ignore[no-untyped-def]
    items = [
        await runner.item("monstera"),
        await runner.item("sansevieria"),
        await runner.item("aloe"),
        await runner.item("monstera", TaskKind.rotate),
        await runner.item("fern", TaskKind.check),
    ]
    await runner.create(await runner.care_content(items), ["alex", "anna"])
    await runner.release()
    return items


async def test_bulk_lists_only_waterings_and_skips_what_changed_before_the_news_arrived(
    runner: Runner,
) -> None:
    items = await mixed(runner)
    await runner.tap(HELPER, "Mark 3 waterings done")
    preview = runner.text(HELPER)
    assert all(name in preview for name in ("Monstera", "Sansevieria", "Aloe"))
    assert "Fern" not in preview and "quarter turn" not in preview
    await runner.open(ADMIN, "Monstera")  # Alex completes one before Anna confirms
    await runner.tap(ADMIN, "Watered", emit=False)  # and the news has not reached Anna's copy yet
    await runner.tap(HELPER, "Yes, mark", emit=False)
    text = runner.text(HELPER)
    assert "Marked 2 waterings done." in text
    assert "Skipped Monstera: Alex already handled it." in text
    assert len(waterings(runner)) == 3  # Alex's one and the batch of two
    batches = {e.batch_id for e in waterings(runner) if e.batch_id is not None}
    assert len(batches) == 1
    tasks = runner.world.services.tasks
    assert (await tasks.get(items[3].occurrence_id)).state is TaskState.open  # the rotation
    assert (await tasks.get(items[4].occurrence_id)).state is TaskState.open  # the check
    await runner.tap(HELPER, "Undo the batch")
    assert [
        e for e in waterings(runner) if e.batch_id is not None
    ] == []  # one Undo voids the batch
    assert len(waterings(runner)) == 1


async def test_a_change_drops_a_pending_preview_and_says_so(runner: Runner) -> None:
    await mixed(runner)
    await runner.tap(HELPER, "Mark 3 waterings done")
    await runner.open(ADMIN, "Monstera")
    await runner.tap(ADMIN, "Watered")  # the news reaches Anna's copy
    text = runner.text(HELPER)
    assert "Mark 3 waterings done?" not in text
    assert "The list changed; tap again." in text and "Plant round" in text
    assert any(
        "Mark 2 waterings done" in label for label in runner.labels(HELPER)
    )  # a fresh preview is one tap away
    assert len(waterings(runner)) == 1  # nothing was recorded from the dropped preview


async def test_cancelling_the_preview_changes_nothing(runner: Runner) -> None:
    await mixed(runner)
    await runner.tap(HELPER, "Mark 3 waterings done")
    await runner.tap(HELPER, "Cancel")
    assert waterings(runner) == []
    assert "Plant round" in runner.text(HELPER)


async def test_a_claim_shows_in_both_copies_and_records_no_care(runner: Runner) -> None:
    items = [await runner.item("monstera"), await runner.item("sansevieria")]
    await runner.create(await runner.care_content(items), ["alex", "anna"])
    await runner.release()
    await runner.open(HELPER, "Monstera")
    await runner.tap(HELPER, "I'll water this")
    for uid in (ADMIN, HELPER):
        assert "Anna is on it" in runner.text(uid)
    assert waterings(runner) == []
    occ = await runner.world.services.tasks.get(items[0].occurrence_id)
    assert occ.claim is not None and occ.claim.state is ClaimState.active
    runner.h.session.text(ADMIN, "/today")  # the Today annotation says the same
    await runner.h.pump()
    assert "Anna is on it" in runner.text(ADMIN)


async def test_the_claim_question_goes_to_the_claimant_only_and_yes_records_the_watering(
    runner: Runner,
) -> None:
    item = await runner.item("monstera")
    await runner.create(await runner.care_content([item]), ["alex", "anna"])
    await runner.release()
    await runner.open(HELPER, "Monstera")
    await runner.tap(HELPER, "I'll water this")
    runner.h.clock.advance(timedelta(hours=2, minutes=1))
    await runner.world.services.tasks.expire_claims(runner.h.clock.now())
    await runner.emit()
    assert "not confirmed" in runner.text(ADMIN)
    claim = question(runner, item)
    before_alex = len(runner.h.session.messages(ADMIN))
    await runner.create(claim, ["anna"], key="claim:1")
    await runner.release()
    assert len(runner.h.session.messages(ADMIN)) == before_alex  # Alex gets nothing
    assert "Did you water the Monstera?" in runner.text(HELPER)
    await runner.tap(HELPER, "Yes, watered")
    assert len(waterings(runner)) == 1
    assert "done by Anna" in runner.text(ADMIN)


async def test_not_yet_releases_the_claim(runner: Runner) -> None:
    item = await runner.item("monstera")
    await runner.create(await runner.care_content([item]), ["alex", "anna"])
    await runner.release()
    await runner.open(HELPER, "Monstera")
    await runner.tap(HELPER, "I'll water this")
    runner.h.clock.advance(timedelta(hours=2, minutes=1))
    await runner.world.services.tasks.expire_claims(runner.h.clock.now())
    await runner.create(question(runner, item), ["anna"], key="claim:2")
    await runner.release()
    await runner.tap(HELPER, "Not yet")
    assert waterings(runner) == []
    await runner.emit()
    assert "on it" not in runner.text(ADMIN) and "not confirmed" not in runner.text(ADMIN)


async def test_a_not_ready_reading_from_someone_else_clears_the_claim_in_every_copy(
    runner: Runner,
) -> None:
    item = await runner.item("monstera")
    await runner.create(await runner.care_content([item]), ["alex", "anna"])
    await runner.release()
    await runner.open(HELPER, "Monstera")
    await runner.tap(HELPER, "I'll water this")
    assert "Anna is on it" in runner.text(ADMIN)
    from plantnurse.domain.enums import CheckKind, Role

    await runner.world.services.care.record_reading(
        runner.actor("alex", role=Role.admin),
        item.plant_id,
        ReadingInput(check_kind=CheckKind.top_2cm, level=ReadingLevel.wet),
    )
    await runner.emit()
    for uid in (ADMIN, HELPER):
        assert "is on it" not in runner.text(uid)

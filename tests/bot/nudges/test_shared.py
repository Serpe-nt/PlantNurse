"""Shared state of a care message: two copies, undo, stale buttons, claims, bulk (brief criteria 1, 13-16)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from plantnurse.bot.nudges.callbacks import NaAct
from plantnurse.domain.enums import CareKind, CheckKind, ReadingLevel, TaskState
from plantnurse.domain.nudges import CareItem, Nudge
from plantnurse.domain.services import CareInput, ReadingInput
from tests.bot.nudges.conftest import ADMIN, HELPER, Runner


async def two_copies(runner: Runner, *plants: str) -> tuple[list[CareItem], Nudge]:
    items = [await runner.item(p) for p in plants or ("monstera", "fern")]
    nudge = await runner.create(await runner.care_content(items), ["alex", "anna"])
    await runner.release()
    return items, nudge


def waterings(runner: Runner) -> list[Any]:
    """The watering entries that were not voided."""
    return [e for e in runner.care("water") if e.voided_at is None]


async def test_a_completion_shows_done_by_in_both_copies_and_undo_reopens_it(
    runner: Runner,
) -> None:
    items, _ = await two_copies(runner)
    await runner.tap(HELPER, "2")
    await runner.tap(HELPER, "Watered")
    assert len(waterings(runner)) == 1
    for uid in (ADMIN, HELPER):
        assert "done by Anna" in runner.text(uid)
    assert any("Undo" in label for label in runner.labels(HELPER))
    undo_data = runner.h.button(HELPER, "Undo").callback_data
    assert undo_data is not None
    await runner.tap(HELPER, "Undo")
    for uid in (ADMIN, HELPER):
        assert "done by" not in runner.text(uid)
        assert "2" in " ".join(runner.labels(uid))
    occ = await runner.world.services.tasks.get(items[0].occurrence_id)
    assert occ.state is TaskState.open
    assert waterings(runner) == []
    # replaying the same Undo callback changes nothing
    before = len(runner.world.services.store.events)
    mid = runner.h.screen(HELPER).message_id
    await runner.tap_data(HELPER, mid, undo_data)
    assert len(runner.world.services.store.events) == before
    assert (await runner.world.services.tasks.get(items[0].occurrence_id)).state is TaskState.open


async def test_the_old_completion_button_goes_through_can_complete_again(runner: Runner) -> None:
    await two_copies(runner)
    await runner.tap(HELPER, "2")
    data = runner.h.button(HELPER, "Watered").callback_data
    assert data is not None
    mid = runner.h.screen(HELPER).message_id
    await runner.tap_data(HELPER, mid, data)
    await runner.tap(HELPER, "Undo")
    await runner.tap_data(HELPER, mid, data)  # the stale button, after the undo
    assert "advice has changed" in runner.text(HELPER)
    assert waterings(runner) == []


async def test_a_stale_button_shows_who_watered_and_offers_to_record_too(runner: Runner) -> None:
    await two_copies(runner)
    await runner.tap(HELPER, "2")  # Anna opens the sheet of the monstera
    await runner.world.services.care.log_care(
        runner.actor("alex", role=ADMIN_ROLE),
        runner.plant("monstera"),
        CareInput(kind=CareKind.water),
    )
    await runner.tap(HELPER, "Watered", emit=False)
    text = runner.text(HELPER)
    assert "Alex" in text
    assert any("I watered it too" in label for label in runner.labels(HELPER))
    await runner.tap(HELPER, "I watered it too")
    assert len(waterings(runner)) == 2


async def test_newer_evidence_shows_the_position_and_still_records_the_watering(
    runner: Runner,
) -> None:
    await two_copies(runner)
    await runner.tap(HELPER, "2")
    await runner.world.services.care.record_reading(
        runner.actor("alex", role=ADMIN_ROLE),
        runner.plant("monstera"),
        ReadingInput(check_kind=CheckKind.top_2cm, level=ReadingLevel.wet),
    )
    await runner.tap(HELPER, "Watered", emit=False)
    labels = runner.labels(HELPER)
    assert any("I already watered it" in label for label in labels), (runner.text(HELPER), labels)
    assert waterings(runner) == []
    await runner.tap(HELPER, "I already watered it")
    assert len(waterings(runner)) == 1


async def test_two_simultaneous_completions_make_one_entry_and_one_handled_by_notice(
    runner: Runner,
) -> None:
    await two_copies(runner)
    await runner.tap(HELPER, "2")
    await runner.tap(ADMIN, "2")
    runner.h.tap(HELPER, "Watered")
    runner.h.tap(ADMIN, "Watered")
    runner.h.clock.advance(timedelta(seconds=2))
    await runner.h.pump()
    await runner.emit()
    assert len(waterings(runner)) == 1
    # either tap may win the race: read the winner from the one entry
    winner_id = waterings(runner)[0].member_id
    winner, loser = (HELPER, ADMIN) if winner_id == runner.member("anna") else (ADMIN, HELPER)
    name = "Anna" if winner == HELPER else "Alex"
    texts = {uid: runner.text(uid) for uid in (HELPER, ADMIN)}
    assert all(f"done by {name}" in t for t in texts.values())
    assert "already handled" not in texts[winner]  # the winner sees no notice
    assert texts[loser].count(f"{name} already handled Monstera.") == 1  # the other sees it once


async def test_an_old_item_button_still_acts_on_its_own_occurrence_after_renumbering(
    runner: Runner,
) -> None:
    await two_copies(runner)
    old = runner.h.button(HELPER, "2").callback_data  # the monstera
    assert old is not None
    mid = runner.h.screen(HELPER).message_id
    await runner.tap(ADMIN, "1")  # Alex waters the fern (item 1)
    await runner.tap(ADMIN, "Watered")
    await runner.tap_data(HELPER, mid, old)
    assert "Monstera" in runner.text(HELPER)


async def test_a_stranger_tapping_watered_is_refused_and_nothing_is_recorded(
    runner: Runner,
) -> None:
    items, _ = await two_copies(runner)
    data = NaAct(
        act="wat", occurrence_id=items[0].occurrence_id, rev=items[0].care_state_revision
    ).pack()
    runner.h.session.text(999, "hello")
    stranger = runner.h.session.messages(999)[-1].message_id
    runner.h.session.callback(999, stranger, data)
    await runner.h.pump()
    await runner.emit()
    refusals = [m.text for m in runner.h.session.messages(999) if m.from_bot]
    assert (
        refusals[-1]
        == "Sorry, I look after one household's plants. Ask the household admin for an invite link."
    )
    assert waterings(runner) == []
    assert (await runner.world.services.tasks.get(items[0].occurrence_id)).state is TaskState.open
    assert "done by" not in runner.text(HELPER)


from plantnurse.domain.enums import Role  # noqa: E402

ADMIN_ROLE = Role.admin

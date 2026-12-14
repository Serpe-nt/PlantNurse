"""Final QA round G4: a snooze the window refuses, and a photo waited for after its request was replaced."""

from __future__ import annotations

from datetime import timedelta

from plantnurse.bot.nudges.callbacks import NaAct
from plantnurse.bot.nudges.constants import PHOTO_KEPT_LINE, SNOOZE_REFUSED_LINE
from plantnurse.bot.ui.constants import ERROR_LINE
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import PhotoSource, TaskKind, TaskOrigin, TaskState
from plantnurse.domain.services import NewOccurrence
from tests.bot.nudges.conftest import HELPER, Runner
from tests.bot.nudges.test_photo import bridge_comparison


async def test_a_snooze_before_the_window_opens_shows_the_refusal_line_not_an_error(
    runner: Runner,
) -> None:
    item = await runner.sheet("monstera", TaskKind.rotate)
    store = runner.world.services.store
    occ = store.occurrences[item.occurrence_id]
    soon = occ.earliest_on + timedelta(days=5)  # the window has not opened: Refused("not_open_yet")
    store.occurrences[item.occurrence_id] = occ.model_copy(
        update={"earliest_on": soon, "latest_on": soon + timedelta(days=3)}
    )
    data = NaAct(
        act="snooze", occurrence_id=item.occurrence_id, rev=item.care_state_revision
    ).pack()
    await runner.tap_data(HELPER, runner.h.screen(HELPER).message_id, data)
    text = runner.text(HELPER)
    assert SNOOZE_REFUSED_LINE in text and ERROR_LINE not in text
    assert (await runner.world.services.tasks.get(item.occurrence_id)).state is TaskState.open


async def replaced_request(runner: Runner, *, newer: bool) -> tuple[int, int | None]:
    """ "Send photo" is tapped; the request is then superseded (and a newer one opened, or not)."""
    bridge_comparison(runner)
    first = await runner.sheet("basil", TaskKind.photo_request)
    await runner.tap(HELPER, "Send photo")
    tasks = runner.world.services.tasks
    await tasks.supersede(SYSTEM, first.occurrence_id)
    second = None
    if newer:
        today = runner.h.clock.now().date()
        second = await tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=first.plant_id,
                kind=TaskKind.photo_request,
                origin=TaskOrigin.recurrence,
                due_on=today,
                earliest_on=today,
                latest_on=today,
                idempotency_key="g4:photo:2",
            ),
        )
    await runner.emit()  # the pages see the replacement before the photo arrives
    runner.h.session.photo(HELPER)
    runner.h.clock.advance(timedelta(seconds=2))
    await runner.h.pump()
    await runner.emit()
    return int(first.occurrence_id), None if second is None else int(second.id)


async def test_a_photo_sent_after_its_request_was_replaced_answers_the_open_request(
    runner: Runner,
) -> None:
    first, second = await replaced_request(runner, newer=True)
    assert second is not None
    tasks = runner.world.services.tasks
    assert (await tasks.get(second)).state is TaskState.done
    assert (await tasks.get(first)).state is TaskState.superseded
    photos = list(runner.world.services.store.attachments.values())
    assert len(photos) == 1 and photos[0].source is PhotoSource.photo_request
    assert PHOTO_KEPT_LINE not in runner.text(HELPER)


async def test_a_photo_sent_after_its_request_was_replaced_for_good_is_kept_and_says_so(
    runner: Runner,
) -> None:
    await replaced_request(runner, newer=False)
    photos = list(runner.world.services.store.attachments.values())
    assert len(photos) == 1  # real care is never refused
    assert PHOTO_KEPT_LINE in runner.text(HELPER)
    assert (
        "replaced" not in PHOTO_KEPT_LINE and "already closed" in PHOTO_KEPT_LINE
    )  # K2: also true when completed

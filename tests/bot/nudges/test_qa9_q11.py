"""QA round 9, batch Q11 (nudges): the 'gone' line, a finished soil walk that skips withdrawn checks, a
multi-plant alert mapped to its subject plant, and a copy whose edit failed once being redrawn."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import EditMessageText

from plantnurse.bot.nudges.copy import COPY, line
from plantnurse.bot.nudges.pages import RedrawFailed
from plantnurse.bot.nudges.render import Unit, walk_shown
from plantnurse.domain.enums import Language, TaskState
from plantnurse.domain.nudges import SoilWalkLink, UrgentAlertContent
from tests.bot.nudges.conftest import ADMIN, HELPER, Runner
from tests.bot.nudges.test_shared import two_copies
from tests.contracts.nudges import frost


# -- M026.upgrade.1: line(lang, "gone") exists -------------------------------------------------------
@pytest.mark.parametrize("lang", [Language.en, Language.uk])
def test_the_gone_line_exists_in_both_languages(lang: Language) -> None:
    assert line(lang, "gone")


# -- M028.upgrade.1: withdrawn soil checks are not "all checked" -------------------------------------
class _Ctx:
    def __init__(self, lang: Language, states: list[TaskState]) -> None:
        self.lang = lang
        self.rooms = {1: "Kitchen"}
        self._occ = {i: SimpleNamespace(state=s) for i, s in enumerate(states, 1)}

    async def occ(self, occurrence_id: int) -> SimpleNamespace:
        return self._occ[occurrence_id]


async def _walk(states: list[TaskState], lang: Language = Language.en):  # type: ignore[no-untyped-def]
    ids = tuple(range(1, len(states) + 1))
    link = SoilWalkLink(room_id=1, occurrence_ids=ids, plant_ids=ids)
    return await walk_shown(
        _Ctx(lang, states),  # type: ignore[arg-type]
        Unit("walk", 1, link=link),  # type: ignore[arg-type]
    )


@pytest.mark.parametrize("withdrawn", [TaskState.cancelled, TaskState.superseded])
async def test_a_withdrawn_check_is_not_counted_as_checked(withdrawn: TaskState) -> None:
    shown = await _walk([TaskState.done, withdrawn])
    assert shown is not None and not shown.is_open
    assert shown.lines == [COPY.t(Language.en, "walk.done", room="Kitchen", total=1)]


async def test_a_walk_of_only_withdrawn_checks_has_no_line() -> None:
    assert await _walk([TaskState.cancelled]) is None


async def test_a_walk_with_a_check_left_still_counts_the_open_ones() -> None:
    shown = await _walk([TaskState.done, TaskState.cancelled, TaskState.open])
    assert shown is not None and shown.is_open
    assert "(1 of 2 checked)" in shown.lines[0]


# -- M050.upgrade.2: a multi-plant alert is mapped to its subject plant ------------------------------
async def test_a_multi_plant_alert_is_mapped_to_its_subject_plant(runner: Runner) -> None:
    now = runner.h.clock.now()
    nudge = await runner.create(
        UrgentAlertContent(
            key="pests:1",
            plant_ids=(runner.plant("basil"), runner.plant("monstera")),
            payload=frost(now),
            raised_at=now,
        ),
        ["alex", "anna"],
        plant_id=None,  # what the engine stores for an alert on two plants
    )
    await runner.release()
    pages = await runner.world.nudges.pages(nudge.id)
    assert len(pages) == 2
    for page in pages:
        found = await runner.world.services.message_map.lookup(page.chat_id, page.message_id)
        assert found == runner.plant("basil")


# -- B035.outage.1: a copy whose edit failed once is redrawn on the retry ----------------------------
async def test_a_copy_whose_edit_failed_is_redrawn_when_the_event_is_retried(
    runner: Runner,
) -> None:
    await two_copies(runner)
    runner.h.session.script_error(
        EditMessageText,
        TelegramNetworkError(method=EditMessageText(chat_id=0, text="x"), message="down"),
        chat_id=ADMIN,
        times=1,
    )
    await runner.tap(HELPER, "2", emit=False)
    await runner.tap(HELPER, "Watered", emit=False)
    events = runner.h.app.container.events
    store = runner.h.world.services.store
    failed = []
    for event in store.events[runner.cursor :]:
        for sub in events._by_type.get(event.event_type, []):
            try:
                await runner.pumped(sub.handler(event))
            except RedrawFailed:
                failed.append((sub, event))
    runner.cursor = len(store.events)
    await runner.h.pump()
    assert failed, "a failed edit must make the subscriber fail, so the outbox retries it"
    assert "done by Anna" not in runner.text(ADMIN)  # Alex's copy was not redrawn
    for sub, event in failed:  # the outbox's retry
        await runner.pumped(sub.handler(event))
    await runner.h.pump()
    assert "done by Anna" in runner.text(ADMIN)
    assert "done by Anna" in runner.text(HELPER)

"""A removed member's care message is left alone: the stub is the last edit (nudges.md section 8, Users removal)."""

from __future__ import annotations

from datetime import timedelta

from aiogram.methods import EditMessageText

from plantnurse.domain.enums import CareKind, Role
from plantnurse.domain.services import CareInput
from tests.bot.nudges.conftest import ADMIN, HELPER, Runner
from tests.bot.nudges.test_shared import two_copies, waterings


def edits_to(runner: Runner, uid: int) -> list[EditMessageText]:
    return [c for c in runner.h.calls_of(EditMessageText) if c.chat_id == uid]


async def remove_anna(runner: Runner) -> None:
    await runner.world.services.users.remove_member(
        runner.actor("alex", role=Role.admin), runner.member("anna"), purge_conversations=False
    )
    await runner.emit()  # the removal event itself reaches the subscribers


async def test_a_completion_after_the_removal_does_not_edit_her_copy_but_updates_the_others(
    runner: Runner,
) -> None:
    await two_copies(runner)
    await remove_anna(runner)
    before = len(edits_to(runner, HELPER))
    await runner.tap(ADMIN, "2")  # Alex opens the sheet of the second plant
    await runner.tap(ADMIN, "Watered")
    assert len(waterings(runner)) == 1
    assert len(edits_to(runner, HELPER)) == before  # nothing more reached her chat
    assert "done by Alex" in runner.text(ADMIN)  # the other member's copy still updates


async def test_a_later_day_does_not_edit_her_copy_either(runner: Runner) -> None:
    await two_copies(runner)
    await remove_anna(runner)
    before = len(edits_to(runner, HELPER))
    runner.h.clock.advance(timedelta(days=1))
    await runner.world.services.care.log_care(
        runner.actor("alex", role=Role.admin),
        runner.plant("monstera"),
        CareInput(kind=CareKind.water),
    )
    await runner.emit()
    assert len(edits_to(runner, HELPER)) == before

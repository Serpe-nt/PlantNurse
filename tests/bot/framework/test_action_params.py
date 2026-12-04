"""A screen action opens with the target's own params model (bot-framework.md, card_actions)."""

from __future__ import annotations

from typing import Any

from plantnurse.domain.enums import TaskKind
from tests.bot.conftest import ADMIN, Harness

PKG = ["tests.bot.framework.pkg_params"]


async def test_a_room_action_opens_its_screen_with_the_targets_params_and_the_room_id(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    h.session.text(ADMIN, "/start")
    await h.pump()
    await h.tap_and_pump(ADMIN, "Rooms")
    await h.tap_and_pump(ADMIN, "Bedroom")
    await h.tap_and_pump(ADMIN, "Paged room tool")
    text = h.screen(ADMIN).text
    assert text.startswith("room tool ") and text.endswith(
        " page 0"
    )  # not refused, starts on page 0


async def test_a_today_item_opens_the_task_sheet_with_its_params_and_the_occurrence_id(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    occ = await h.make_due("fern", TaskKind.water)
    h.session.text(ADMIN, "/start")
    await h.pump()
    await h.tap_and_pump(ADMIN, "Today")
    await h.tap_and_pump(ADMIN, "Fern")
    assert h.screen(ADMIN).text == f"sheet {occ.id} page 0"

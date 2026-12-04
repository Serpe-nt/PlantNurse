"""Loading states: while Render is slow, the live screen shows the working line and chat actions repeat."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest
from aiogram.methods import SendChatAction

from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.bot.ui.constants import WORKING_ACTION_INTERVAL_S, WORKING_AFTER_S, WORKING_LINE
from plantnurse.domain.bot_framework import PagedPlantParams, PlantParams
from plantnurse.domain.ids import PlantId
from plantnurse.domain.render import Render
from tests.bot.insights.conftest import ADMIN, Harness, open_screen, prime_render, say

MONSTERA = 1


@pytest.mark.parametrize(
    ("method", "code", "paged"),
    [("sun_chart", "il", False), ("health_timeline", "iy", True), ("plant_card", "cc", False)],
    ids=["light", "history", "card image"],
)
async def test_a_slow_render_shows_the_working_line_and_repeats_the_chat_action(
    ih: Harness, method: str, code: str, paged: bool
) -> None:
    await ih.arrange_light("monstera")
    await prime_render(ih, MONSTERA)
    params = (
        PagedPlantParams(plant_id=PlantId(MONSTERA))
        if paged
        else PlantParams(plant_id=PlantId(MONSTERA))
    )
    if code == "cc":
        await open_screen(ih, ADMIN, code, params)  # the first open asks an intake question
    render: Any = ih.app.container.get(Render)
    original = getattr(render, method)
    entered = asyncio.Event()
    gate = asyncio.Event()

    async def held(*args: Any, **kwargs: Any) -> Any:
        entered.set()
        await gate.wait()
        return await original(*args, **kwargs)

    setattr(render, method, held)
    await say(ih, ADMIN, "/home")  # the live screen is Home, and it is the newest message
    live = ih.screen(ADMIN).text
    ih.session.callback(ADMIN, ih.screen(ADMIN).message_id, pack_screen(code, params))
    await asyncio.wait_for(entered.wait(), 5)
    assert WORKING_LINE not in ih.screen(ADMIN).text  # fast renders never flash it
    ih.clock.advance(timedelta(seconds=WORKING_AFTER_S + 1))
    await asyncio.sleep(0.2)
    assert WORKING_LINE in ih.screen(ADMIN).text and live.split("\n")[0] in ih.screen(ADMIN).text
    first = len(ih.calls_of(SendChatAction))
    assert first >= 1
    ih.clock.advance(timedelta(seconds=WORKING_ACTION_INTERVAL_S + 1))
    await asyncio.sleep(0.2)
    assert len(ih.calls_of(SendChatAction)) > first  # repeated while it waits
    gate.set()
    await ih.pump()
    assert WORKING_LINE not in ih.screen(ADMIN).text  # the finished screen replaced it
    assert ih.screen(ADMIN).photo

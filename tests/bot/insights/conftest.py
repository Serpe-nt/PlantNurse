"""Fixtures of the insights tests: the harness with every bot sub-package, and small helpers."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest

from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.bot_framework import ScreenParams
from plantnurse.domain.render import Render
from tests.bot.conftest import ADMIN, HELPER, Harness
from tests.fakes.render import FakeRender

__all__ = [
    "ADMIN",
    "ALL",
    "HELPER",
    "Harness",
    "ih",
    "labels",
    "open_screen",
    "press",
    "prime_render",
    "say",
]

ALL = ["flows", "plants", "nudges", "chat", "insights"]


@pytest.fixture
async def ih(make_harness: Callable[..., Any]) -> Harness:
    h: Harness = await make_harness(subpackages=ALL)
    return h


async def settle(h: Harness) -> None:
    h.clock.advance(timedelta(seconds=2))  # past the callback throttle
    await h.pump()


async def press(h: Harness, user: int, data: str) -> None:
    """Tap raw callback data on the member's newest bot message."""
    h.session.callback(user, h.screen(user).message_id, data)
    await settle(h)


async def open_screen(h: Harness, user: int, code: str, params: ScreenParams) -> None:
    if not [m for m in h.session.messages(user) if m.from_bot]:
        await say(h, user, "/home")  # a live screen to tap on
    await press(h, user, pack_screen(code, params))


async def say(h: Harness, user: int, text: str) -> None:
    h.session.text(user, text)
    await settle(h)


async def prime_render(h: Harness, *plant_ids: int, room_id: int | None = None) -> None:
    """Make the Render fake know the canonical plants (and a room): its IDs are its own counters."""
    render = h.app.container.get(Render)
    assert isinstance(render, FakeRender)
    for target in plant_ids:
        while render._next_plant < target:
            await render.arrange.plant(f"Plant {render._next_plant + 1}")
    while room_id is not None and render._next_room < room_id:
        await render.arrange.room()


def labels(h: Harness, user: int) -> list[str]:
    return [b.text for b in h.buttons(user)]

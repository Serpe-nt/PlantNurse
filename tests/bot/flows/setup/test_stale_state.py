"""A typed-text flow state whose screen the member walked away from is dropped, and the text is not taken."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import pytest

from tests.bot.conftest import ADMIN, Harness
from tests.bot.flows.setup.conftest import (
    HOME_MARK,
    flow_of,
    say,
    tap,
    text_of,
    weather,
)


async def _city(h: Harness) -> None:
    await say(h, ADMIN, "/home")
    await tap(h, ADMIN, "Settings")
    await tap(h, ADMIN, "City")
    await tap(h, ADMIN, "Change city")


async def _room(h: Harness) -> None:
    await say(h, ADMIN, "/home")
    await tap(h, ADMIN, "Rooms")
    await tap(h, ADMIN, "Add room")
    await tap(h, ADMIN, "Type another name")


async def _time(h: Harness) -> None:
    await say(h, ADMIN, "/home")
    await tap(h, ADMIN, "Settings")
    await tap(h, ADMIN, "Times")
    await tap(h, ADMIN, "Evening reminder")
    await tap(h, ADMIN, "Type a time")


@pytest.mark.parametrize("start", [_city, _room, _time], ids=["city", "room", "time"])
async def test_text_after_leaving_a_flow_screen_is_not_taken_by_the_flow(
    home: Harness, start: Callable[[Harness], Awaitable[None]]
) -> None:
    h = home
    await start(h)
    state, _ = await flow_of(h, ADMIN)
    assert state is not None
    await tap(h, ADMIN, "Home")  # the bottom row does not clear flow state
    await say(h, ADMIN, "how often should I water my monstera?")
    state, data = await flow_of(h, ADMIN)
    assert state is None and "room" not in data  # the text did not become a room name
    assert not [
        c for c in weather(h).calls if c[0] == "search"
    ]  # private text never reached the geocoder
    assert HOME_MARK in text_of(h, ADMIN)  # it reached the ordinary fallback

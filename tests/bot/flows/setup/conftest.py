"""Fixtures and helpers of the setup-flow tests: the real bot with the flows package, on the fakes."""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest

from plantnurse.bot.container import BotRuntime
from plantnurse.domain.enums import Compass8
from plantnurse.domain.light_weather import GeocodeCandidate, Weather
from plantnurse.domain.presets import COMPASS8_AZIMUTH
from tests.bot.conftest import ADMIN, Harness
from tests.fakes.light_weather import FakeWeather

FLOWS = ["flows"]
BERLIN = GeocodeCandidate(
    city="Berlin",
    region="Berlin",
    country="Germany",
    country_code="DE",
    latitude=52.52,
    longitude=13.41,
    elevation_m=34.0,
    time_zone="Europe/Berlin",
)
BERLIN_CT = BERLIN.model_copy(
    update={
        "region": "Connecticut",
        "country": "United States",
        "latitude": 41.62,
        "longitude": -72.75,
    }
)
HOME_MARK = "🌿 <b>PlantNurse</b>"  # the first line of Home
INVITE_LINK = re.compile(r"^https://t\.me/test_plant_bot\?start=(inv_[A-Za-z0-9_-]+)$")


@pytest.fixture
async def fresh(make_harness: Callable[..., Any]) -> Harness:
    """An empty household whose only member is the admin."""
    h: Harness = await make_harness(subpackages=FLOWS, household=False)
    await h.world.admin()
    return h


@pytest.fixture
async def home(make_harness: Callable[..., Any]) -> Harness:
    """The canonical household (Alex admin, Anna helper) with the flows package."""
    h: Harness = await make_harness(subpackages=FLOWS)
    return h


def weather(h: Harness) -> FakeWeather:
    found = h.app.container.get(Weather)
    assert isinstance(found, FakeWeather)
    return found


async def say(h: Harness, user: int, text: str) -> None:
    h.session.text(user, text)
    await h.pump()


async def tap(h: Harness, user: int, label: str) -> None:
    await h.tap_and_pump(user, label)


async def tap_exact(h: Harness, user: int, label: str) -> None:
    """Tap the button whose whole label is given (compass labels overlap as substrings)."""
    found = [b for b in h.buttons(user) if b.text == label]
    assert found, f"no button {label!r} on {[b.text for b in h.buttons(user)]}"
    assert found[0].callback_data is not None
    h.session.callback(user, h.screen(user).message_id, found[0].callback_data)
    h.clock.advance(timedelta(seconds=2))
    await h.pump()


async def craft(h: Harness, user: int, data: str) -> None:
    """Send callback data no button of the screen carries (a stale or crafted tap)."""
    h.clock.advance(timedelta(seconds=2))  # past the callback throttle
    h.session.callback(user, h.screen(user).message_id, data)
    await h.pump()


def text_of(h: Harness, user: int) -> str:
    return h.screen(user).text


def said(h: Harness, user: int) -> str:
    """The screen text as a person reads it: character references resolved."""
    return html.unescape(h.screen(user).text)


def labels(h: Harness, user: int) -> list[str]:
    return [b.text for b in h.buttons(user)]


def bot_messages(h: Harness, user: int) -> list[Any]:
    return [m for m in h.session.messages(user) if m.from_bot]


async def flow_of(h: Harness, user: int) -> tuple[str | None, dict[str, Any]]:
    storage = h.app.container.get(BotRuntime).storage
    key = storage.key(user, "default")
    return await storage.get_state(key), await storage.get_data(key)


async def assert_no_flow_state(h: Harness, user: int) -> None:
    state, data = await flow_of(h, user)
    assert state is None and not data, (state, data)


def assert_one_screen(h: Harness, user: int, *, pushed: int = 0) -> None:
    """One live screen: the only bot message with chrome; pushed messages are counted by the test."""
    screens = [m for m in bot_messages(h, user) if m.rows and not _is_pushed(m)]
    assert len(screens) == 1, [m.text[:40] for m in screens]
    assert len(bot_messages(h, user)) == 1 + pushed


def _is_pushed(message: Any) -> bool:
    return all(b.copy_text is not None for row in message.rows for b in row)


async def add_city(h: Harness, user: int = ADMIN, city: str = "Berlin") -> None:
    weather(h).arrange.geocoder([BERLIN, BERLIN_CT])
    await say(h, user, city)


async def add_room(
    h: Harness,
    *,
    name: str = "Living room",
    facing: Compass8 = Compass8.s,
    window: str = "Large",
    obstruction: str = "Open sky",
) -> None:
    """From a screen showing the room questions' first step, answer all of them (indoor)."""
    await tap(h, ADMIN, name)
    await tap(h, ADMIN, "Indoor")
    await tap_exact(h, ADMIN, compass_label(facing))
    await tap(h, ADMIN, window)
    await tap(h, ADMIN, obstruction)


def compass_label(c: Compass8) -> str:
    return f"{c.value.upper()} · {int(COMPASS8_AZIMUTH[c])}°"

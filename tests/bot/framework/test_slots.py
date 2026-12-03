"""Slots: a sub-package adds everything through register_bot and no T13 file changes (section 4)."""

from __future__ import annotations

from typing import Any

import pytest

from plantnurse.domain.bot_framework import BotRegistry, HomeMenuEntry
from plantnurse.domain.errors import ValidationFailed
from tests.bot.conftest import ADMIN, Harness
from tests.bot.framework.test_navigation import PKG


async def test_a_package_adds_a_router_screens_menu_entries_and_actions(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    h.session.text(ADMIN, "/start")
    h.session.text(ADMIN, "ping")
    await h.pump()
    assert [m.text for m in h.session.messages(ADMIN) if m.from_bot][-1] == "pong"
    h.session.text(ADMIN, "/start")
    await h.pump()
    labels = [b.text for b in h.buttons(ADMIN)]
    assert labels.index("Photo screen") < labels.index("Text screen") < labels.index("Long caption")
    await h.tap_and_pump(ADMIN, "Text screen")
    assert h.screen(ADMIN).text == "text screen"
    await h.tap_and_pump(ADMIN, "Back")
    await h.tap_and_pump(ADMIN, "Rooms")
    await h.tap_and_pump(ADMIN, "Bedroom")
    await h.tap_and_pump(ADMIN, "Room tool")
    assert h.screen(ADMIN).text.startswith("room tool ")


async def test_the_registry_is_closed_after_startup_but_still_readable(make_harness: Any) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    registry = h.app.container.get(BotRegistry)
    with pytest.raises(ValidationFailed):
        registry.extensions("late").home_menu.add(
            HomeMenuEntry(key="late", label="Late", screen="home", order=1)
        )
    assert registry.screen("tphoto") is not None
    assert registry.screen("home") is not None


async def test_a_subpackage_without_register_bot_is_refused(make_harness: Any) -> None:
    with pytest.raises(ValidationFailed) as caught:
        await make_harness(subpackages=["tests.bot.framework.test_ui_units"])
    assert caught.value.field == "subpackages"

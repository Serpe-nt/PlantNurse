"""Screen.on_open: awaited once when a screen is opened from another one (bot-framework.md section 8 rule 13)."""

from __future__ import annotations

from typing import Any

import pytest
from aiogram.methods import EditMessageText, SendMessage

from plantnurse.bot.screens.home import HomeScreen
from plantnurse.bot.ui.constants import ERROR_LINE
from plantnurse.bot.ui.text import esc
from plantnurse.domain.bot_framework import NoParams, ScreenContext
from tests.bot.conftest import ADMIN, Harness
from tests.bot.framework.pkg_open import OPENED
from tests.fakes.telegram import bad_request

PKG = ["tests.bot.framework.pkg_open"]


@pytest.fixture
async def oh(make_harness: Any) -> Harness:
    OPENED.clear()
    h: Harness = await make_harness(subpackages=PKG)
    h.session.text(ADMIN, "/start")
    await h.pump()
    return h


async def test_open_from_another_screen_awaits_on_open_once(oh: Harness) -> None:
    await oh.tap_and_pump(ADMIN, "Screen A")
    assert OPENED == ["topena"]
    await oh.tap_and_pump(ADMIN, "To B")
    assert OPENED == ["topena", "topenb"]
    assert oh.screen(ADMIN).text == "screen B"


async def test_paging_refresh_and_back_never_call_on_open(oh: Harness) -> None:
    await oh.tap_and_pump(ADMIN, "Screen A")
    await oh.tap_and_pump(ADMIN, "Next page")  # same name: paging
    assert oh.screen(ADMIN).text == "screen A page 1"
    await oh.tap_and_pump(ADMIN, "Redraw")  # refresh
    await oh.tap_and_pump(ADMIN, "To B")
    assert OPENED == ["topena", "topenb"]
    await oh.tap_and_pump(ADMIN, "Back")
    assert oh.screen(ADMIN).text == "screen A page 1"
    assert OPENED == ["topena", "topenb"]


async def test_a_re_send_after_a_failed_edit_does_not_call_on_open_again(oh: Harness) -> None:
    await oh.tap_and_pump(ADMIN, "Screen A")
    oh.session.script_error(EditMessageText, bad_request("message to edit not found"))
    sends = len(oh.calls_of(SendMessage))
    await oh.tap_and_pump(ADMIN, "To B")  # the edit fails, the screen is sent anew
    assert len(oh.calls_of(SendMessage)) == sends + 1
    assert oh.screen(ADMIN).text == "screen B"
    assert OPENED == ["topena", "topenb"]  # once for B, however it was delivered
    oh.session.script_error(EditMessageText, bad_request("message to edit not found"))
    await oh.tap_and_pump(ADMIN, "To A")
    assert OPENED == ["topena", "topenb", "topena"]
    oh.session.script_error(EditMessageText, bad_request("message to edit not found"))
    await oh.tap_and_pump(ADMIN, "Next page")  # a paging tap whose edit fails: still no on_open
    assert OPENED == ["topena", "topenb", "topena"]


async def test_home_from_another_screen_calls_homes_on_open_and_home_on_home_does_not(
    oh: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def home_open(self: HomeScreen, ctx: ScreenContext, params: NoParams) -> None:
        OPENED.append("home")

    monkeypatch.setattr(HomeScreen, "on_open", home_open)
    await oh.tap_and_pump(ADMIN, "Screen A")
    await oh.tap_and_pump(ADMIN, "Home")
    assert OPENED == ["topena", "home"]
    await oh.tap_and_pump(ADMIN, "Home")  # already on Home
    assert OPENED == ["topena", "home"]


async def test_an_exception_from_on_open_is_handled_like_one_from_render(oh: Harness) -> None:
    await oh.tap_and_pump(ADMIN, "Screen A")
    await oh.tap_and_pump(ADMIN, "To B")
    await oh.tap_and_pump(ADMIN, "Render fails")
    from_render = oh.screen(ADMIN).text
    assert from_render.startswith(esc(ERROR_LINE))
    await oh.tap_and_pump(ADMIN, "Open fails")  # the error line sits on B, which stays live
    assert oh.screen(ADMIN).text == from_render

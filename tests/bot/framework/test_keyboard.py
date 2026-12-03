"""Keyboards: capability flags, the lock mark, no reply keyboard, the bottom row (sections 8.7 and 12)."""

from __future__ import annotations

from typing import Any

import pytest
from aiogram.methods import EditMessageText, SendMessage
from aiogram.types import InlineKeyboardMarkup

from plantnurse.bot.ui.keyboard import to_markup
from plantnurse.domain.bot_framework import Button, ButtonIntent
from tests.bot.conftest import ADMIN, HELPER, Harness
from tests.bot.framework.test_navigation import PKG

INTENTS = (
    Button(label="Go", intent=ButtonIntent.main, callback_data="a"),
    Button(label="Done", intent=ButtonIntent.done, callback_data="b"),
    Button(label="Delete", intent=ButtonIntent.destructive, callback_data="c"),
    Button(label="Plain", callback_data="d"),
    Button(label="Soon", intent=ButtonIntent.unavailable, key="soon", reason="Not yet."),
)


def test_styles_on_map_intents_and_disable_the_unavailable_button() -> None:
    markup = to_markup((INTENTS,), styles=True)
    assert markup is not None
    row = markup.inline_keyboard[0]
    assert [b.style for b in row] == ["primary", "success", "danger", None, None]
    assert row[4].text == "🔒 Soon"
    assert row[4].disabled is not None and row[4].callback_data is None


def test_styles_off_send_no_style_or_disabled_and_the_lock_button_still_answers() -> None:
    markup = to_markup((INTENTS,), styles=False)
    assert markup is not None
    dumped = markup.model_dump(exclude_none=True)
    assert "style" not in str(dumped) and "disabled" not in str(dumped)
    lock = markup.inline_keyboard[0][4]
    assert lock.text == "🔒 Soon" and lock.callback_data == "cun:soon"


def test_empty_rows_mean_no_keyboard() -> None:
    assert to_markup((), styles=True) is None


@pytest.mark.parametrize("styles", [True, False])
async def test_no_request_carries_a_reply_keyboard_and_the_last_row_is_the_chrome(
    make_harness: Any, styles: bool
) -> None:
    h: Harness = await make_harness(subpackages=PKG, tg_button_styles=styles)
    for user in (ADMIN, HELPER):
        h.session.text(user, "/start")
    await h.pump()
    for label in ("Plants", "Rooms", "Today"):
        await h.tap_and_pump(ADMIN, label)
        await h.tap_and_pump(ADMIN, "Home")
    for call in [*h.calls_of(SendMessage), *h.calls_of(EditMessageText)]:
        assert call.reply_markup is None or isinstance(call.reply_markup, InlineKeyboardMarkup)
    for user in (ADMIN, HELPER):
        last = h.screen(user).rows[-1]
        assert [b.text for b in last] == [
            "🏠 Home",
            "📅 Today",
            "🔒 🌱 Add plant",
        ]
    dumped = str([c.model_dump(exclude_none=True) for c in h.session.calls])
    assert ("'disabled'" in dumped) is styles
    if not styles:
        assert "style" not in dumped


async def test_the_lock_button_without_styles_redraws_the_screen_with_the_reason(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(tg_button_styles=False)
    h.session.text(ADMIN, "/start")
    await h.pump()
    before = h.screen(ADMIN).message_id
    await h.tap_and_pump(ADMIN, "Add plant")
    assert h.screen(ADMIN).message_id == before
    assert "not available" in h.screen(ADMIN).text

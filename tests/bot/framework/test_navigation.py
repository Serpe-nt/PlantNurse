"""Navigation rules: one live screen per chat (bot-framework.md section 8)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from aiogram.methods import DeleteMessage, EditMessageMedia, EditMessageText, SendMessage

from plantnurse.bot.ui.constants import SCREEN_STUB
from tests.bot.conftest import ADMIN, Harness
from tests.fakes.telegram import bad_request

PKG = ["tests.bot.framework.pkg_slots"]


def bot_messages(h: Harness, user: int = ADMIN) -> list:  # type: ignore[type-arg]
    return [m for m in h.session.messages(user) if m.from_bot]


async def test_home_plants_card_back_home_sends_one_message_then_edits(harness: Harness) -> None:
    h = harness
    h.session.text(ADMIN, "/start")
    await h.pump()
    assert len(bot_messages(h)) == 1
    await h.tap_and_pump(ADMIN, "Plants")
    await h.tap_and_pump(ADMIN, "Fern")
    assert "Fern" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Back")
    assert "Plants" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Home")
    assert "PlantNurse" in h.screen(ADMIN).text
    assert len(bot_messages(h)) == 1
    assert len(h.calls_of(SendMessage)) == 1
    assert len(h.calls_of(EditMessageText)) >= 4
    assert h.calls_of(DeleteMessage) == []


async def test_a_text_below_the_screen_sends_a_new_screen_and_deletes_the_old_one(
    harness: Harness,
) -> None:
    h = harness
    h.session.text(ADMIN, "/start")
    await h.pump()
    first = h.screen(ADMIN).message_id
    h.session.text(ADMIN, "hello there")
    await h.pump()
    assert [m.message_id for m in bot_messages(h)] == [h.screen(ADMIN).message_id]
    assert h.screen(ADMIN).message_id != first
    assert [c.message_id for c in h.calls_of(DeleteMessage)] == [first]


async def test_an_old_screen_is_stubbed_not_deleted_after_47_hours(harness: Harness) -> None:
    h = harness
    h.session.text(ADMIN, "/start")
    await h.pump()
    first = h.screen(ADMIN).message_id
    h.clock.advance(timedelta(hours=48))
    h.session.text(ADMIN, "hello there")
    await h.pump()
    assert h.calls_of(DeleteMessage) == []
    old = next(m for m in h.session.messages(ADMIN) if m.message_id == first)
    assert (old.text, old.rows) == (SCREEN_STUB, ())
    assert h.screen(ADMIN).message_id != first
    live = [m for m in bot_messages(h) if m.rows]
    assert len(live) == 1


async def test_text_to_photo_is_one_edit_media_and_photo_to_text_is_a_new_screen(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    h.session.text(ADMIN, "/start")
    await h.pump()
    home_id = h.screen(ADMIN).message_id
    await h.tap_and_pump(ADMIN, "Photo screen")
    assert len(h.calls_of(EditMessageMedia)) == 1
    assert h.screen(ADMIN).message_id == home_id and h.screen(ADMIN).photo
    assert len(bot_messages(h)) == 1
    await h.tap_and_pump(ADMIN, "Home")  # photo to text: never an edit
    assert len(h.calls_of(EditMessageMedia)) == 1
    assert h.screen(ADMIN).message_id != home_id and not h.screen(ADMIN).photo
    assert len(bot_messages(h)) == 1


async def test_a_long_caption_is_shown_as_a_text_screen(make_harness: Any) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    h.session.text(ADMIN, "/start")
    await h.pump()
    await h.tap_and_pump(ADMIN, "Long caption")
    assert not h.screen(ADMIN).photo
    assert h.screen(ADMIN).text.startswith("xxx")


async def test_not_modified_makes_no_new_message(harness: Harness) -> None:
    h = harness
    h.session.text(ADMIN, "/start")
    await h.pump()
    await h.tap_and_pump(ADMIN, "Home")  # the same screen again
    assert len(bot_messages(h)) == 1
    assert len(h.calls_of(SendMessage)) == 1


async def test_message_to_edit_not_found_sends_exactly_one_new_screen(harness: Harness) -> None:
    h = harness
    h.session.text(ADMIN, "/start")
    await h.pump()
    h.session.script_error(EditMessageText, bad_request("message to edit not found"))
    await h.tap_and_pump(ADMIN, "Plants")
    assert len(h.calls_of(SendMessage)) == 2
    assert h.calls_of(DeleteMessage) == []
    assert "Plants" in h.screen(ADMIN).text

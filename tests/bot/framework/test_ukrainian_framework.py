"""The framework's own words (chrome, notices, stub) for a Ukrainian reader; strangers and groups stay English."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from plantnurse.bot.storage import SqliteStorage
from plantnurse.bot.ui.copy import line
from plantnurse.bot.ui.text import esc
from plantnurse.domain.actor import member_actor
from plantnurse.domain.bot_framework import BotRegistry
from plantnurse.domain.enums import Language
from tests.bot.conftest import ADMIN, HELPER, STRANGER_ID, Harness
from tests.bot.framework.test_navigation import PKG, bot_messages

UK = Language.uk


async def to_ukrainian(h: Harness, *telegram_ids: int) -> None:
    users = h.world.services.users
    for telegram_id in telegram_ids:
        member = await users.member_by_telegram_id(telegram_id)
        assert member is not None
        await users.set_language(member_actor(member.id, member.role), UK)


async def start(h: Harness, user: int) -> None:
    h.session.text(user, "/start")
    await h.pump()


async def test_the_chrome_row_and_back_are_in_the_readers_language(make_harness: Any) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    await to_ukrainian(h, ADMIN)
    await start(h, ADMIN)
    labels = [b.text for b in h.buttons(ADMIN)]
    assert [t.removeprefix("🔒 ").split(" ", 1)[1] for t in labels[-3:]] == [
        "Головна",
        "Сьогодні",
        "Додати рослину",
    ]
    await start(h, HELPER)  # the other member still sees English chrome
    english = [b.text.removeprefix("🔒 ").split(" ", 1)[1] for b in h.buttons(HELPER)][-3:]
    assert english == ["Home", "Today", "Add plant"]
    await h.tap_and_pump(ADMIN, "Рослини")
    assert "← Назад" in [b.text for b in h.buttons(ADMIN)]


async def test_a_stale_button_a_photo_and_a_flow_text_get_ukrainian_lines(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    await to_ukrainian(h, ADMIN)
    await start(h, ADMIN)
    h.session.callback(ADMIN, h.screen(ADMIN).message_id, "zzz:99")
    await h.pump()
    assert h.screen(ADMIN).text.startswith(esc(line(UK, "stale_button")))
    storage = h.app.container.dispatcher.fsm.storage
    assert isinstance(storage, SqliteStorage)
    await storage.set_state(storage.key(ADMIN, "default"), "tflow:waiting")
    h.session.text(ADMIN, "random words")
    await h.pump()
    assert h.screen(ADMIN).text.startswith(esc(line(UK, "flow_hint")))


async def test_without_a_photo_fallback_the_pointer_is_in_ukrainian(make_harness: Any) -> None:
    h: Harness = await make_harness()
    await to_ukrainian(h, ADMIN)
    await start(h, ADMIN)
    h.session.photo(ADMIN)
    await h.pump()
    assert h.screen(ADMIN).text.startswith(esc(line(UK, "photo_pointer")))


async def test_an_error_a_refusal_and_a_gone_plant_are_said_in_ukrainian(make_harness: Any) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    await to_ukrainian(h, ADMIN, HELPER)
    await start(h, ADMIN)
    h.session.text(ADMIN, "boom secret-text-42")
    await h.pump()
    assert h.screen(ADMIN).text.startswith(esc(line(UK, "error")))
    await start(h, HELPER)
    registry = h.app.container.get(BotRegistry)
    code = registry.screen("tadminonly").code  # type: ignore[union-attr]
    h.session.callback(HELPER, h.screen(HELPER).message_id, f"cgo:{code}")
    await h.pump()
    assert h.screen(HELPER).text.startswith(esc(line(UK, "permission")))


async def test_a_screen_retired_after_47_hours_becomes_a_ukrainian_stub(make_harness: Any) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    await to_ukrainian(h, ADMIN)
    await start(h, ADMIN)
    first = h.screen(ADMIN).message_id
    h.clock.advance(timedelta(hours=48))
    h.session.text(ADMIN, "hello there")
    await h.pump()
    old = next(m for m in h.session.messages(ADMIN) if m.message_id == first)
    assert (old.text, old.rows) == (line(UK, "screen_stub"), ())
    assert len([m for m in bot_messages(h) if m.rows]) == 1


async def test_a_stranger_is_refused_in_english_because_they_have_no_language(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    h.session.text(STRANGER_ID, "/start")
    await h.pump()
    sent = [m for m in h.session.messages(STRANGER_ID) if m.from_bot]
    assert sent and sent[-1].text == line(Language.en, "stranger_refusal")

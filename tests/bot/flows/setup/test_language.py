"""Language: each member picks English or Ukrainian; their screens, commands and menu button follow."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import DeleteMyCommands, SetChatMenuButton, SetMyCommands
from aiogram.types import BotCommandScopeChat, MenuButtonDefault, MenuButtonWebApp

from plantnurse.bot.runner import startup_hook
from plantnurse.domain.enums import Language
from plantnurse.domain.events import MemberUpdatedEvent
from tests.bot.conftest import ADMIN, HELPER, Harness
from tests.bot.flows.setup.conftest import FLOWS, assert_one_screen, labels, say, tap, text_of

APP = "https://app.example.test/"


@pytest.fixture
async def uk_home(make_harness: Callable[..., Any]) -> Harness:
    """The canonical household with the flows package and a Mini App address (so a menu button exists)."""
    h: Harness = await make_harness(subpackages=FLOWS, miniapp_url=APP)
    del h.session.calls[:]  # the startup hook already set every member's commands and button
    return h


async def language_of(h: Harness, telegram_id: int) -> Language:
    member = await h.world.services.users.member_by_telegram_id(telegram_id)
    assert member is not None
    return member.language


def menu_calls(h: Harness, chat_id: int) -> list[Any]:
    """The per-chat commands and menu button calls made for one chat, in order."""
    found: list[Any] = []
    for call in h.session.calls:
        if isinstance(call, SetMyCommands | DeleteMyCommands) and isinstance(
            call.scope, BotCommandScopeChat
        ):
            if call.scope.chat_id == chat_id:
                found.append(call)
        elif isinstance(call, SetChatMenuButton) and call.chat_id == chat_id:
            found.append(call)
    return found


async def test_the_picker_names_each_language_in_itself_and_marks_the_current_one(
    uk_home: Harness,
) -> None:
    h = uk_home
    await say(h, HELPER, "/home")
    await tap(h, HELPER, "My nudges")
    assert "Language: English" in text_of(h, HELPER)
    await tap(h, HELPER, "Language")
    assert labels(h, HELPER)[:2] == ["✓ English", "Українська"]
    assert_one_screen(h, HELPER)


async def test_choosing_ukrainian_redraws_the_screen_underneath_in_ukrainian(
    uk_home: Harness,
) -> None:
    h = uk_home
    before = len(h.world.services.store.events_of(MemberUpdatedEvent))
    await say(h, HELPER, "/home")
    await tap(h, HELPER, "My nudges")
    await tap(h, HELPER, "Language")
    await tap(h, HELPER, "Українська")
    assert await language_of(h, HELPER) is Language.uk
    assert await language_of(h, ADMIN) is Language.en  # only this member changed
    text = text_of(h, HELPER)
    assert "Мої нагадування" in text and "Мова: Українська" in text
    assert "Мова: Українська." in text  # the notice, in the new language
    assert "🌐 Мова" in labels(h, HELPER)
    assert_one_screen(h, HELPER)
    events = h.world.services.store.events_of(MemberUpdatedEvent)
    assert len(events) == before + 1  # member_updated, once
    helper = await h.world.services.users.member_by_telegram_id(HELPER)
    assert helper is not None and events[-1].member_id == helper.id


async def test_settings_leads_to_the_same_picker_and_comes_back_in_the_new_language(
    uk_home: Harness,
) -> None:
    h = uk_home
    await say(h, ADMIN, "/home")
    await tap(h, ADMIN, "Settings")
    assert "Language: English" in text_of(h, ADMIN)
    await tap(h, ADMIN, "Language")
    await tap(h, ADMIN, "Українська")
    text = text_of(h, ADMIN)
    assert "Налаштування" in text and "Мова: Українська" in text
    assert "Settings" not in text
    await tap(h, ADMIN, "Мова")
    await tap(h, ADMIN, "English")  # and back
    assert "Settings" in text_of(h, ADMIN) and await language_of(h, ADMIN) is Language.en


async def test_picking_the_current_language_changes_nothing_and_sends_no_event(
    uk_home: Harness,
) -> None:
    h = uk_home
    before = len(h.world.services.store.events_of(MemberUpdatedEvent))
    await say(h, HELPER, "/home")
    await tap(h, HELPER, "My nudges")
    await tap(h, HELPER, "Language")
    await tap(h, HELPER, "English")
    assert await language_of(h, HELPER) is Language.en
    assert len(h.world.services.store.events_of(MemberUpdatedEvent)) == before


async def test_commands_and_menu_button_are_set_for_this_chat_in_ukrainian_then_dropped(
    uk_home: Harness,
) -> None:
    h = uk_home
    await say(h, HELPER, "/home")
    await tap(h, HELPER, "My nudges")
    await tap(h, HELPER, "Language")
    await tap(h, HELPER, "Українська")
    calls = menu_calls(h, HELPER)
    commands = [c for c in calls if isinstance(c, SetMyCommands)]
    buttons = [c for c in calls if isinstance(c, SetChatMenuButton)]
    assert len(commands) == 1 and len(buttons) == 1
    assert [c.command for c in commands[0].commands] == ["start", "home", "today", "add", "help"]
    assert commands[0].commands[1].description == "Головна"
    assert isinstance(buttons[0].menu_button, MenuButtonWebApp)
    assert buttons[0].menu_button.text == "Відкрити застосунок"
    assert buttons[0].menu_button.web_app.url == APP
    assert menu_calls(h, ADMIN) == []  # nobody else's chat is touched
    await tap(h, HELPER, "Мова")
    await tap(h, HELPER, "English")
    calls = menu_calls(h, HELPER)
    assert isinstance(calls[2], DeleteMyCommands)
    assert isinstance(calls[3], SetChatMenuButton) and isinstance(
        calls[3].menu_button, MenuButtonDefault
    )


async def test_without_a_mini_app_address_only_the_commands_change(
    make_harness: Callable[..., Any],
) -> None:
    h: Harness = await make_harness(subpackages=FLOWS, miniapp_url="")
    del h.session.calls[:]
    await say(h, HELPER, "/home")
    await tap(h, HELPER, "My nudges")
    await tap(h, HELPER, "Language")
    await tap(h, HELPER, "Українська")
    calls = menu_calls(h, HELPER)
    assert [type(c) for c in calls] == [SetMyCommands]


async def test_at_startup_each_non_english_member_gets_their_own_commands_and_button(
    uk_home: Harness,
) -> None:
    h = uk_home
    users = h.world.services.users
    helper = await users.member_by_telegram_id(HELPER)
    assert helper is not None
    from plantnurse.domain.actor import member_actor

    await users.set_language(member_actor(helper.id, helper.role), Language.uk)
    await startup_hook(h.app.container)()
    await h.pump()
    assert [type(c) for c in menu_calls(h, HELPER)] == [SetMyCommands, SetChatMenuButton]
    # an English member's own list and button are dropped, so a failed switch back is repaired
    assert [type(c) for c in menu_calls(h, ADMIN)] == [DeleteMyCommands, SetChatMenuButton]


async def test_a_failed_command_reset_still_resets_the_button_and_startup_repairs_the_chat(
    uk_home: Harness,
) -> None:
    h = uk_home
    await say(h, HELPER, "/home")
    await tap(h, HELPER, "My nudges")
    await tap(h, HELPER, "Language")
    await tap(h, HELPER, "Українська")
    # the fake matches chat_id on method.chat_id, which DeleteMyCommands lacks: no chat_id here
    h.session.script_error(
        DeleteMyCommands,
        TelegramNetworkError(method=DeleteMyCommands(), message="network down"),
        times=1,
    )
    await tap(h, HELPER, "Мова")
    await tap(h, HELPER, "English")
    assert await language_of(h, HELPER) is Language.en
    calls = menu_calls(h, HELPER)
    # the button went back to the default although the command reset failed
    assert isinstance(calls[-1], SetChatMenuButton)
    assert isinstance(calls[-1].menu_button, MenuButtonDefault)
    before = len(h.session.calls)
    await startup_hook(h.app.container)()
    await h.pump()
    again = [c for c in h.session.calls[before:] if isinstance(c, DeleteMyCommands)]
    assert {c.scope.chat_id for c in again if isinstance(c.scope, BotCommandScopeChat)} == {
        HELPER,
        ADMIN,
    }

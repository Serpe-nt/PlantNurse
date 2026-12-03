"""Fixtures of the chat tests: the harness with the chat sub-package and the AI world bridged.

The AI fakes keep their own plants and attachments (ai-routes.md section 13); the bot creates plants and
photos through the services fakes. The kit copies them into the AI world just before each AI call, logs the
requests the bot makes, and moves the manual clock between streamed deltas so draft timing can be asserted.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime, timedelta
from html.parser import HTMLParser
from typing import Any

import pytest
from aiogram.methods import SendMessage, SendMessageDraft, TelegramMethod
from aiogram.types import InlineKeyboardButton

from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.actor import Actor, member_actor
from plantnurse.domain.ai import (
    ChatEvent,
    ChatTurnRequest,
    RouteRequest,
    TextDelta,
)
from plantnurse.domain.bot_framework import ScreenParams
from plantnurse.domain.enums import Role
from plantnurse.domain.ids import MemberId, PlantId
from tests.bot.chat import probe
from tests.bot.conftest import ADMIN, HELPER, Harness
from tests.fakes.ai_routes import AttachmentRec, PlantRec
from tests.fakes.telegram import RecordedMessage

__all__ = ["ADMIN", "HELPER", "ChatKit", "assert_valid_html", "bare_kit", "kit", "make_kit"]

Script = list[ChatEvent | float]


class _Checker(HTMLParser):
    """Raises on a tag that is closed out of order or never closed."""

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str] = []

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        assert self.stack and self.stack[-1] == tag, f"closing {tag} with {self.stack}"
        self.stack.pop()


def assert_valid_html(text: str) -> None:
    checker = _Checker()
    checker.feed(text)
    checker.close()
    assert not checker.stack, f"never closed: {checker.stack}"


class ChatKit:
    def __init__(self, h: Harness) -> None:
        self.h = h
        self.requests: list[ChatTurnRequest] = []
        self.routed: list[RouteRequest] = []
        self.script: Script | None = None
        self.step = 0.4  # seconds of clock between two streamed deltas
        self.calls_at: list[tuple[datetime, TelegramMethod[Any]]] = []
        self._install()

    # -- bridging and logging ------------------------------------------------------------------
    async def sync(self) -> None:
        world = self.h.ai.world
        services = self.h.world.services
        for plant in await services.inventory.plants(include_archived=True):
            world.plants[plant.id] = PlantRec(
                plant.nickname,
                plant.species_key,
                None,
                plant.status,
                plant.revision,
                plant.archived_at is not None,
            )
            for att in await services.photos.attachments(plant.id):
                world.attachments[att.id] = AttachmentRec(
                    att.plant_id, att.view_type, att.attached_at
                )

    async def _pause(self, seconds: float) -> None:
        self.h.clock.advance(timedelta(seconds=seconds))
        await asyncio.sleep(0.005)  # let the tasks the clock woke (typing repeats) run

    def _install(self) -> None:
        ai = self.h.ai
        chat_turn, route = ai.chat.turn, ai.router.route
        kit = self

        async def turn(request: ChatTurnRequest, actor: Actor) -> AsyncIterator[ChatEvent]:
            kit.requests.append(request)
            await kit.sync()
            if kit.script is not None:
                script, kit.script = kit.script, None
                for item in script:
                    if isinstance(item, float | int):
                        await kit._pause(float(item))
                    else:
                        yield item
                return
            async for event in chat_turn(request, actor):
                if isinstance(event, TextDelta):
                    await kit._pause(kit.step)
                yield event

        async def routed(request: RouteRequest) -> Any:
            kit.routed.append(request)
            await kit.sync()
            return await route(request)

        ai.chat.turn = turn  # type: ignore[method-assign]
        ai.router.route = routed  # type: ignore[method-assign]
        original = self.h.session.make_request

        async def recording(
            bot: Any, method: TelegramMethod[Any], timeout: int | None = None
        ) -> Any:
            kit.calls_at.append((kit.h.clock.now(), method))
            return await original(bot, method, timeout)

        self.h.session.make_request = recording  # type: ignore[method-assign]

    # -- driving the bot -----------------------------------------------------------------------
    async def settle(self) -> None:
        self.h.clock.advance(timedelta(seconds=2))  # past the callback throttle
        await self.h.pump()

    async def say(self, user: int, text: str) -> None:
        self.h.session.text(user, text)
        await self.settle()

    async def reply(self, user: int, message_id: int, text: str) -> None:
        self.h.session.reply_to(user, message_id, text)
        await self.settle()

    async def press(self, user: int, data: str, message_id: int | None = None) -> None:
        mid = message_id if message_id is not None else self.h.screen(user).message_id
        self.h.session.callback(user, mid, data)
        await self.settle()

    async def open_home(self, user: int) -> int:
        """Make sure the member has a live screen; returns its message ID."""
        await self.say(user, "/home")
        return self.h.screen(user).message_id

    async def open_screen(self, user: int, code: str, params: ScreenParams) -> None:
        await self.press(user, pack_screen(code, params))

    def bot_messages(self, user: int) -> list[RecordedMessage]:
        return [m for m in self.h.session.messages(user) if m.from_bot]

    def buttons_of(self, message: RecordedMessage) -> list[InlineKeyboardButton]:
        return [b for row in message.rows for b in row]

    async def tap(self, user: int, message: RecordedMessage, label: str) -> None:
        found = [b for b in self.buttons_of(message) if label in b.text]
        assert found, f"no button {label!r} on {[b.text for b in self.buttons_of(message)]}"
        assert found[0].callback_data is not None
        await self.press(user, found[0].callback_data, message.message_id)

    def sent(self, user: int) -> list[SendMessage]:
        return [c for c in self.h.session.calls if isinstance(c, SendMessage) and c.chat_id == user]

    def drafts(self) -> list[tuple[datetime, SendMessageDraft]]:
        return [(t, c) for t, c in self.calls_at if isinstance(c, SendMessageDraft)]

    def actor(self, key: str, role: Role) -> Actor:
        return member_actor(MemberId(self.h.ids[key]), role)

    def plant(self, key: str) -> PlantId:
        return PlantId(self.h.ids[key])


@pytest.fixture
async def make_kit(make_harness: Callable[..., Any]) -> Callable[..., Awaitable[ChatKit]]:
    """A factory: the harness with plants and chat registered (T26's Diagnose screen is real)."""

    async def make(**options: Any) -> ChatKit:
        return ChatKit(await make_harness(subpackages=["plants", "chat"], **options))

    return make


@pytest.fixture
async def kit(make_kit: Callable[..., Awaitable[ChatKit]]) -> ChatKit:
    return await make_kit()


@pytest.fixture
async def bare_kit(make_harness: Callable[..., Any]) -> ChatKit:
    """Chat alone, with a stand-in for T26's photo handler at priority 50."""
    probe.SEEN.clear()
    return ChatKit(await make_harness(subpackages=["chat", "tests.bot.chat.probe"]))

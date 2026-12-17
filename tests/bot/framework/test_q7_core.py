"""QA round 7: a demoted admin's Back, late-landing sends, and edits queued behind a delete."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from aiogram.methods import DeleteMessage, EditMessageText, SendMessage
from aiogram.types import Chat, Message

from plantnurse.bot.ui.constants import PERMISSION_LINE
from plantnurse.bot.ui.out import EditOutcome, TelegramOut
from plantnurse.bot.ui.text import esc
from plantnurse.domain.bot_framework import View
from tests.bot.conftest import ADMIN, HELPER, Harness
from tests.bot.framework.test_navigation import PKG
from tests.fakes.telegram import bad_request

CHAT = 42


async def test_back_never_redraws_an_admin_screen_for_a_demoted_admin(make_harness: Any) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    h.session.text(ADMIN, "/start")
    await h.pump()
    await h.tap_and_pump(ADMIN, "Admin only")
    assert "admin screen" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Today")  # the admin screen stays behind on the back stack
    await h.world.services.users.ensure_admin(HELPER)  # the other member takes over as admin

    await h.tap_and_pump(ADMIN, "Back")

    assert "admin screen" not in h.screen(ADMIN).text
    assert h.screen(ADMIN).text.startswith(esc(PERMISSION_LINE))
    assert "Admin only" not in [b.text for b in h.buttons(ADMIN)]


# -- the render queue, with a bot that answers when the test says so ---------------------------------
class GatedBot:
    def __init__(self) -> None:
        self.calls: list[Any] = []
        self.gate: asyncio.Event | None = None
        self.deleted: set[int] = set()
        self.next_id = 500

    async def __call__(self, method: Any, request_timeout: Any = None) -> Any:
        self.calls.append(method)
        chat = Chat(id=CHAT, type="private")
        now = datetime.now(UTC)
        if isinstance(method, SendMessage):
            if self.gate is not None:
                await self.gate.wait()
            self.next_id += 1
            return Message(message_id=self.next_id, date=now, chat=chat)
        if isinstance(method, DeleteMessage):
            self.deleted.add(method.message_id)
            return True
        if isinstance(method, EditMessageText):
            if method.message_id in self.deleted:
                raise bad_request("Bad Request: message to edit not found")
            return Message(message_id=method.message_id or 0, date=now, chat=chat)
        return True


class MemoryStore:
    async def read_record(self, chat_id: int, kind: str) -> None:
        return None

    async def write_record(self, chat_id: int, kind: str, data: object) -> None:
        return None


class RealClock:
    """Real time for the coalescing window; the delivery timeout fires at once."""

    def __init__(self, timeout_now: bool = False) -> None:
        self.timeout_now = timeout_now

    def now(self) -> datetime:
        return datetime.now(UTC)

    async def sleep_until(self, at: datetime) -> None:
        await asyncio.sleep(max(0.0, (at - self.now()).total_seconds()))

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(0 if self.timeout_now else seconds)


class Plain:
    tg_button_styles = False


def out_of(bot: GatedBot, *, timeout_now: bool = False) -> TelegramOut:
    return TelegramOut(bot, RealClock(timeout_now), Plain(), MemoryStore())  # type: ignore[arg-type]


async def test_a_send_that_lands_after_its_timeout_is_still_recorded() -> None:
    bot = GatedBot()
    bot.gate = asyncio.Event()
    out = out_of(bot, timeout_now=True)
    result = await out.send(CHAT, View(text="screen"))
    assert result.state.value == "uncertain"
    bot.gate.set()  # Telegram answers late: the message exists
    await asyncio.sleep(0.05)
    assert await out.latest_message_id(CHAT) == 501


async def test_an_edit_queued_behind_a_delete_is_not_merged_in_front_of_it() -> None:
    bot = GatedBot()
    out = out_of(bot)
    sent = await out.send(CHAT, View(text="start"))
    assert sent.message_id is not None
    mid = sent.message_id
    first = out.edit(CHAT, mid, View(text="a"))  # goes out at once
    await asyncio.sleep(0.05)
    waiting = out.edit(CHAT, mid, View(text="b"))  # held for the coalescing window
    delete = asyncio.ensure_future(out.delete(CHAT, mid))  # queued behind it
    await asyncio.sleep(0)
    late = out.edit(CHAT, mid, View(text="c"))  # queued behind the delete
    await asyncio.gather(first, waiting, delete, late)

    order = [c.text if isinstance(c, EditMessageText) else type(c).__name__ for c in bot.calls[1:]]
    assert order == ["a", "b", "DeleteMessage", "c"]
    assert late.result() is EditOutcome.not_found
    assert waiting.result() is EditOutcome.edited
    assert out.shown(CHAT, mid) is None  # nothing is remembered for a deleted message

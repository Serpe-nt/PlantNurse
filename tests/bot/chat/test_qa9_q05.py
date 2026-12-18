"""QA round 9, batch Q05: photo choices that are tapped twice, fetched badly, left or deleted, and a lost pick list."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import aiohttp
import pytest
from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import SendMessage

from plantnurse.bot.chat.callbacks import AskCb
from plantnurse.bot.chat.store import ChatStore
from plantnurse.domain.ai import RouterOutput
from plantnurse.domain.enums import Role, Route
from tests.bot.chat.conftest import ADMIN, ChatKit
from tests.fakes.claude_client import ok

FILE_FAILED = "I could not fetch that photo. It may be too large; please send it again."


async def chatting(kit: ChatKit) -> None:
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("monstera")).pack())


async def attached(kit: ChatKit) -> list[int]:
    found = await kit.h.world.services.photos.attachments(kit.plant("monstera"))
    return sorted(int(a.id) for a in found)


def member_id(kit: ChatKit) -> Any:
    return kit.actor("alex", Role.admin).member_id


async def test_a_second_ask_tap_while_the_photo_is_attaching_makes_one_chat_turn(
    kit: ChatKit,
) -> None:
    await chatting(kit)
    kit.h.ai.arrange.script(Route.chat, ok("Those look like spider mites."), repeat=True)
    kit.h.session.photo(ADMIN, caption="what are these spots?")
    await kit.settle()
    offer = kit.bot_messages(ADMIN)[-1]
    data = next(b.callback_data for b in kit.buttons_of(offer) if "Ask about" in b.text)
    assert data is not None

    photos = kit.h.world.services.photos
    original = photos.add
    entered, gate = asyncio.Event(), asyncio.Event()

    async def slow_add(*args: Any, **kwargs: Any) -> Any:
        if not entered.is_set():  # only the first tap is held up (the download, in life)
            entered.set()
            await gate.wait()
        return await original(*args, **kwargs)

    photos.add = slow_add  # type: ignore[method-assign]
    try:
        kit.h.session.callback(ADMIN, offer.message_id, data)
        await asyncio.wait_for(entered.wait(), 5)
        kit.h.clock.advance(timedelta(seconds=2))  # past the callback throttle
        kit.h.session.callback(ADMIN, offer.message_id, data)
        while kit.h.session.pending_updates():  # noqa: ASYNC110 - no event to wait on in the fake
            await asyncio.sleep(0.002)
        await asyncio.sleep(0.05)
        gate.set()
        await kit.settle()
    finally:
        photos.add = original  # type: ignore[method-assign]

    assert len(kit.requests) == 1
    assert len(await attached(kit)) == 1


@pytest.mark.parametrize("error", [aiohttp.ClientConnectionError("reset"), TimeoutError()])
async def test_a_network_error_while_fetching_the_photo_is_reported_and_keeps_the_offer(
    kit: ChatKit, error: Exception
) -> None:
    await chatting(kit)
    kit.h.session.photo(ADMIN)
    await kit.settle()
    offer = kit.bot_messages(ADMIN)[-1]

    async def broken(*args: Any, **kwargs: Any) -> None:
        raise error

    kit.h.app.container.bot.download_file = broken  # type: ignore[method-assign]
    await kit.tap(ADMIN, offer, "Diagnose")

    shown = next(m for m in kit.bot_messages(ADMIN) if m.message_id == offer.message_id)
    assert shown.text == FILE_FAILED
    assert await attached(kit) == []
    assert await ChatStore(kit.h.app.container).photo(member_id(kit)) is not None  # tap again later


async def test_an_album_with_an_unfetchable_part_stores_nothing_so_a_resend_adds_each_once(
    kit: ChatKit,
) -> None:
    await chatting(kit)
    files = kit.h.session._files
    before = set(files)
    kit.h.session.album(ADMIN, 2)
    await kit.settle()
    parts = [k for k in files if k not in before and k.startswith("in-photo-")]
    for key in parts[-2:]:  # Telegram will not hand over the second part
        del files[key]

    await kit.tap(ADMIN, kit.bot_messages(ADMIN)[-1], "Diagnose")
    assert await attached(kit) == []
    assert kit.bot_messages(ADMIN)[-1].text == FILE_FAILED

    kit.h.session.album(ADMIN, 2)  # the member sends it again, as asked
    await kit.settle()
    await kit.tap(ADMIN, kit.bot_messages(ADMIN)[-1], "Diagnose")
    assert len(await attached(kit)) == 2


async def test_leave_cancels_a_waiting_photo_question_about_that_plant(kit: ChatKit) -> None:
    await chatting(kit)
    header = kit.bot_messages(ADMIN)[-1]
    kit.h.session.photo(ADMIN)
    await kit.settle()
    await kit.tap(ADMIN, kit.bot_messages(ADMIN)[-1], "Ask about this photo")
    store = ChatStore(kit.h.app.container)
    assert await store.photo(member_id(kit)) is not None

    await kit.tap(ADMIN, header, "Leave")
    assert await store.photo(member_id(kit)) is None

    kit.h.ai.arrange.script(
        Route.router, ok(RouterOutput(choice="ask", plant_number=None)), repeat=True
    )
    await kit.say(ADMIN, "any tips for the dark months?")
    assert kit.requests == []  # not sent to the monstera's chat, with or without the photo


async def test_deleting_the_awaited_photo_keeps_the_plant_and_still_answers(
    kit: ChatKit,
) -> None:
    await chatting(kit)
    kit.h.ai.arrange.script(Route.chat, ok("Plant answer."), repeat=True)
    kit.h.session.photo(ADMIN)
    await kit.settle()
    await kit.tap(ADMIN, kit.bot_messages(ADMIN)[-1], "Ask about this photo")
    (photo_id,) = await attached(kit)
    from plantnurse.domain.ids import AttachmentId

    await kit.h.world.services.photos.delete(kit.actor("alex", Role.admin), AttachmentId(photo_id))

    await kit.say(ADMIN, "what is this spot?")

    store = ChatStore(kit.h.app.container)
    assert await store.active(member_id(kit)) == kit.plant("monstera")
    assert [(r.plant_id, r.text, r.attachment_id) for r in kit.requests] == [
        (kit.plant("monstera"), "what is this spot?", None)
    ]


async def test_a_pick_list_posted_but_reported_as_a_failed_send_still_answers_its_tap(
    kit: ChatKit,
) -> None:
    kit.h.ai.arrange.script(
        Route.router, ok(RouterOutput(choice="ask", plant_number=None)), repeat=True
    )
    kit.h.ai.arrange.script(Route.chat, ok("Fine."))
    await kit.open_home(ADMIN)

    session = kit.h.session
    original = session._handle
    armed = {"left": 1}

    async def post_then_fail(bot: Any, method: Any) -> Any:
        result = await original(bot, method)
        if isinstance(method, SendMessage) and method.chat_id == ADMIN and armed["left"] > 0:
            armed["left"] -= 1
            raise TelegramNetworkError(method=method, message="connection reset after the post")
        return result

    session._handle = post_then_fail  # type: ignore[method-assign,assignment]
    await kit.say(ADMIN, "any tips for the dark months?")
    session._handle = original  # type: ignore[method-assign]

    pick = kit.bot_messages(ADMIN)[-1]
    await kit.tap(ADMIN, pick, "Basil")

    assert [(r.plant_id, r.text) for r in kit.requests] == [
        (kit.plant("basil"), "any tips for the dark months?")
    ]

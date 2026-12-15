"""Entering and leaving a plant's chat, and who reaches the assistant."""

from __future__ import annotations

from plantnurse.bot.chat.callbacks import AskCb
from plantnurse.bot.chat.store import ChatStore
from plantnurse.bot.registry import registry_of
from plantnurse.domain.ids import MemberId
from tests.bot.chat.conftest import ADMIN, HELPER, ChatKit
from tests.bot.conftest import STRANGER_ID


async def test_ask_is_a_card_action_for_every_member(kit: ChatKit) -> None:
    entries = registry_of(kit.h.app.container).entries("card_actions")
    ask = next(e for e in entries if e.key == "ask")
    assert ask.callback is not None
    assert ask.visible is not None  # only an archived plant has no Ask


async def test_ask_sets_the_active_plant_for_that_member_only(kit: ChatKit) -> None:
    h = kit.h
    store = ChatStore(h.app.container)
    alex, anna = MemberId(h.ids["alex"]), MemberId(h.ids["anna"])
    await kit.open_home(ADMIN)
    await kit.open_home(HELPER)

    await kit.press(ADMIN, AskCb(plant_id=kit.plant("monstera")).pack())
    header = kit.bot_messages(ADMIN)[-1]
    assert header.text == "Talking about Monstera. Send a message or a photo."
    assert [b.text for b in kit.buttons_of(header)] == ["👋 Leave"]
    assert await store.active(alex) == kit.plant("monstera")
    assert await store.active(anna) is None

    await kit.press(HELPER, AskCb(plant_id=kit.plant("fern")).pack())
    assert await store.active(anna) == kit.plant("fern")
    assert await store.active(alex) == kit.plant("monstera")  # unchanged

    await kit.tap(ADMIN, header, "Leave")
    assert await store.active(alex) is None
    assert await store.active(anna) == kit.plant("fern")  # another member's chat is never affected
    left = next(m for m in kit.bot_messages(ADMIN) if m.message_id == header.message_id)
    assert left.text == "Left the chat about Monstera."
    assert left.rows == ()


async def test_an_old_leave_button_keeps_a_newer_choice(kit: ChatKit) -> None:
    store = ChatStore(kit.h.app.container)
    alex = MemberId(kit.h.ids["alex"])
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("monstera")).pack())
    old_header = kit.bot_messages(ADMIN)[-1]
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("fern")).pack())
    await kit.tap(ADMIN, old_header, "Leave")
    assert await store.active(alex) == kit.plant("fern")


async def test_the_active_plant_survives_in_package_state(kit: ChatKit) -> None:
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("basil")).pack())
    handle = kit.h.app.container.state_for("bot")
    async with kit.h.app.container.db.session() as session:
        value = await handle.get(session, f"active_plant:{kit.h.ids['alex']}")
    assert value == {"plant_id": int(kit.plant("basil"))}


async def test_a_stranger_reaches_neither_the_router_nor_the_chat(kit: ChatKit) -> None:
    kit.h.session.text(STRANGER_ID, "my fern is drooping")
    await kit.settle()
    assert kit.routed == []
    assert kit.requests == []
    assert not kit.drafts()

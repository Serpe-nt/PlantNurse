"""Members and invites: links, joining, refusals, pending invites, removal."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from aiogram.methods import EditMessageText, SendMessage

from plantnurse.bot.container import BotRuntime
from plantnurse.bot.flows.join import REFUSAL
from plantnurse.bot.flows.members import (
    INVITE_LINE,
    REMOVED_STUB,
    InviteNew,
    InviteRevoke,
    MemberRemoveDo,
)
from plantnurse.bot.storage import clear_chat
from plantnurse.bot.ui.constants import PERMISSION_LINE, STRANGER_REFUSAL
from plantnurse.domain.events import MemberRemovedEvent
from plantnurse.domain.ids import MemberId
from tests.bot.conftest import ADMIN, HELPER, STRANGER_ID, Harness
from tests.bot.flows.setup.conftest import (
    HOME_MARK,
    INVITE_LINK,
    assert_one_screen,
    bot_messages,
    craft,
    labels,
    said,
    say,
    tap,
    text_of,
)
from tests.fakes.telegram import forbidden

SECOND_STRANGER = 777002


async def open_members(h: Harness) -> None:
    await say(h, ADMIN, "/home")
    await tap(h, ADMIN, "Settings")
    await tap(h, ADMIN, "Members")
    assert "Members" in text_of(h, ADMIN)


async def new_link(h: Harness) -> tuple[str, Any]:
    """Tap Invite someone; the link message and its copy button."""
    await tap(h, ADMIN, "Invite someone")
    pushed = [m for m in bot_messages(h, ADMIN) if INVITE_LINE in m.text][-1]
    copy = pushed.rows[0][0]
    assert copy.copy_text is not None
    return copy.copy_text.text, pushed


async def test_the_admin_gets_a_link_with_a_copy_button(home: Harness) -> None:
    h = home
    await open_members(h)
    link, pushed = await new_link(h)
    match = INVITE_LINK.match(link)
    assert match is not None and len(match[1]) == 36  # inv_ + 32 characters
    assert link in pushed.text and INVITE_LINE in pushed.text
    assert pushed.rows[0][0].text == "📋 Copy link"
    assert "expires" in text_of(h, ADMIN) and "Revoke" in " ".join(labels(h, ADMIN))
    assert_one_screen(h, ADMIN, pushed=1)


async def test_a_stranger_joins_as_a_helper_and_sees_the_tour(home: Harness) -> None:
    h = home
    await open_members(h)
    link, _ = await new_link(h)
    code = link.split("start=")[1]
    await say(h, STRANGER_ID, f"/start {code}")
    actor = await h.world.services.users.resolve(STRANGER_ID)
    assert actor.kind.value == "helper"
    assert "1 of 3" in text_of(h, STRANGER_ID)
    await tap(h, STRANGER_ID, "Next")
    assert "2 of 3" in text_of(h, STRANGER_ID)
    await tap(h, STRANGER_ID, "Next")
    assert "3 of 3" in text_of(h, STRANGER_ID) and "My nudges" in text_of(h, STRANGER_ID)
    await tap(h, STRANGER_ID, "Go to Home")
    assert text_of(h, STRANGER_ID).startswith(HOME_MARK)
    joined = [m for m in bot_messages(h, ADMIN) if "joined as a helper" in m.text]
    assert len(joined) == 1
    assert_one_screen(h, STRANGER_ID)
    h.session.assert_private_only()


async def test_the_same_link_fails_the_second_time(home: Harness) -> None:
    h = home
    await open_members(h)
    link, _ = await new_link(h)
    code = link.split("start=")[1]
    await say(h, STRANGER_ID, f"/start {code}")
    await say(h, SECOND_STRANGER, f"/start {code}")
    msgs = bot_messages(h, SECOND_STRANGER)
    assert [m.text for m in msgs] == [REFUSAL] and not msgs[0].rows
    assert (await h.world.services.users.resolve(SECOND_STRANGER)).kind.value == "none"
    storage = h.app.container.get(BotRuntime).storage
    assert await storage.read_record(SECOND_STRANGER, "nav") is None  # nothing stored for them
    assert len([m for m in bot_messages(h, ADMIN) if "joined as a helper" in m.text]) == 1


async def test_a_member_who_opens_a_link_lands_on_home(home: Harness) -> None:
    h = home
    await open_members(h)
    link, _ = await new_link(h)
    await say(h, HELPER, f"/start {link.split('start=')[1]}")
    assert text_of(h, HELPER).startswith(HOME_MARK)
    assert not [m for m in bot_messages(h, ADMIN) if "joined" in m.text]


async def test_an_expired_link_is_refused_once(home: Harness) -> None:
    h = home
    await open_members(h)
    link, _ = await new_link(h)
    h.clock.advance(timedelta(hours=49))
    await say(h, STRANGER_ID, f"/start {link.split('start=')[1]}")
    assert [m.text for m in bot_messages(h, STRANGER_ID)] == [REFUSAL]
    assert (await h.world.services.users.resolve(STRANGER_ID)).kind.value == "none"


async def test_a_revoked_link_is_refused_and_the_pending_list_follows(home: Harness) -> None:
    h = home
    await open_members(h)
    link, _ = await new_link(h)
    assert any(x.startswith("Revoke") for x in labels(h, ADMIN))
    await tap(h, ADMIN, "Revoke")
    assert not any(x.startswith("Revoke") for x in labels(h, ADMIN))
    assert "Waiting to be used" not in text_of(h, ADMIN)
    await say(h, STRANGER_ID, f"/start {link.split('start=')[1]}")
    assert [m.text for m in bot_messages(h, STRANGER_ID)] == [REFUSAL]


async def test_an_unknown_start_payload_is_the_stranger_refusal(home: Harness) -> None:
    h = home
    await say(h, STRANGER_ID, "/start inv_" + "A" * 32)
    assert [m.text for m in bot_messages(h, STRANGER_ID)] == [REFUSAL]
    await say(h, SECOND_STRANGER, "/start whatever")
    assert [m.text for m in bot_messages(h, SECOND_STRANGER)] == [STRANGER_REFUSAL]


async def test_a_helper_cannot_reach_invites_even_by_a_crafted_callback(home: Harness) -> None:
    h = home
    await say(h, ADMIN, "/home")
    await open_members(h)
    await new_link(h)
    invites = dict(h.world.services.store.invites)
    await say(h, HELPER, "/home")
    assert "Settings" not in " ".join(labels(h, HELPER))
    message_id = h.screen(HELPER).message_id
    invite_id = next(iter(invites))
    for data in (
        "cgo:fm",
        InviteNew().pack(),
        InviteRevoke(invite_id=int(invite_id)).pack(),
        MemberRemoveDo(member_id=1, purge=True).pack(),
    ):
        await craft(h, HELPER, data)
        assert PERMISSION_LINE in text_of(h, HELPER), data
    assert h.screen(HELPER).message_id >= message_id
    assert {k: v.revoked for k, v in h.world.services.store.invites.items()} == {
        k: v.revoked for k, v in invites.items()
    }
    assert len(h.world.services.store.invites) == len(invites)
    assert all(m.removed_at is None for m in h.world.services.store.members.values())


# -- removing a member -------------------------------------------------------------------------


def chat_calls(h: Harness) -> list[tuple[MemberId, bool]]:
    calls: list[tuple[MemberId, bool]] = []
    original = h.ai.chat.end_member_sessions

    async def wrapper(member_id: MemberId, purge: bool) -> Any:
        calls.append((member_id, purge))
        return await original(member_id, purge)

    h.ai.chat.end_member_sessions = wrapper  # type: ignore[method-assign]
    return calls


async def deliver(h: Harness, event: MemberRemovedEvent) -> int:
    """Through the real outbox, as the Users service would have written it; the event's ID."""
    container = h.app.container
    async with container.db.transaction() as session:
        event_id = await container.events.emit(session, event)
    await container.events.drain()
    await h.drain.drain()
    return event_id


async def redeliver(h: Harness, event: MemberRemovedEvent, event_id: int) -> None:
    """The outbox delivering the same event again (at-least-once): same event ID."""
    handler = h.app.container.events._subs["bot.flows.member_removed"].handler
    await handler(event.model_copy(update={"event_id": event_id}))
    await h.drain.drain()


async def remove_helper(h: Harness, *, purge_label: str) -> MemberRemovedEvent:
    await open_members(h)
    await tap(h, ADMIN, "Remove Anna")
    assert "Remove <b>Anna</b>?" in text_of(h, ADMIN)
    await tap(h, ADMIN, "Remove Anna")
    assert "Their name stays on care history." in text_of(h, ADMIN)
    await tap(h, ADMIN, purge_label)
    events = h.world.services.store.events_of(MemberRemovedEvent)
    assert len(events) == 1
    return events[0]


async def test_removing_a_member_cleans_up_their_chat(home: Harness) -> None:
    h = home
    calls = chat_calls(h)
    await say(h, HELPER, "/home")  # the helper has a live screen with a keyboard
    await say(h, HELPER, "/today")
    storage = h.app.container.get(BotRuntime).storage
    await storage.set_state(storage.key(HELPER, "default"), "SetupFlow:city_text")
    assert len([m for m in bot_messages(h, HELPER) if m.rows]) >= 1
    event = await remove_helper(h, purge_label="Delete their chats too")
    assert event.purge_conversations is True
    await deliver(h, event)
    assert await storage.get_state(storage.key(HELPER, "default")) is None
    assert await storage.read_record(HELPER, "nav") is None
    assert calls == [(event.member_id, True)]
    helper_msgs = bot_messages(h, HELPER)
    assert helper_msgs and all(m.text == REMOVED_STUB and not m.rows for m in helper_msgs)
    await say(h, HELPER, "hello?")
    assert bot_messages(h, HELPER)[-1].text == STRANGER_REFUSAL
    h.session.assert_private_only()


async def test_keeping_their_chats_is_passed_on(home: Harness) -> None:
    h = home
    calls = chat_calls(h)
    event = await remove_helper(h, purge_label="Keep their chats")
    assert event.purge_conversations is False
    await deliver(h, event)
    assert calls == [(event.member_id, False)]
    assert "Anna was removed." in text_of(h, ADMIN)


async def test_delivering_the_event_twice_changes_nothing_more(home: Harness) -> None:
    h = home
    await say(h, HELPER, "/home")
    event = await remove_helper(h, purge_label="Keep their chats")
    calls = chat_calls(h)
    event_id = await deliver(h, event)
    edits = len(h.calls_of(EditMessageText))
    stubs = [(m.message_id, m.text, m.rows) for m in bot_messages(h, HELPER)]
    await redeliver(h, event, event_id)
    await redeliver(h, event, event_id)
    assert calls == [(event.member_id, False)]
    assert len(h.calls_of(EditMessageText)) == edits
    assert [(m.message_id, m.text, m.rows) for m in bot_messages(h, HELPER)] == stubs
    storage = h.app.container.get(BotRuntime).storage
    assert await storage.read_record(HELPER, "nav") is None
    # the marker belongs to the event, not the member: a later removal is handled in full
    await deliver(h, event)
    assert calls == [(event.member_id, False), (event.member_id, False)]


async def test_the_admin_is_never_offered_remove_for_themselves(home: Harness) -> None:
    h = home
    await open_members(h)
    assert "Alex (you) · admin" in text_of(h, ADMIN)
    assert not any("Remove Alex" in x for x in labels(h, ADMIN))
    assert any("Remove Anna" in x for x in labels(h, ADMIN))
    admin_id = (await h.world.services.users.admin()).id
    await craft(h, ADMIN, f"cgo:fmr:{admin_id}:chats")
    assert "You can't remove yourself." in said(h, ADMIN)
    assert "Remove" not in " ".join(labels(h, ADMIN))
    await craft(h, ADMIN, MemberRemoveDo(member_id=admin_id, purge=False).pack())
    assert "You can't remove yourself." in said(h, ADMIN)
    assert (await h.world.services.users.resolve(ADMIN)).kind.value == "admin"


async def test_cancel_in_the_removal_questions_removes_nobody(home: Harness) -> None:
    h = home
    await open_members(h)
    await tap(h, ADMIN, "Remove Anna")
    await tap(h, ADMIN, "Cancel")
    assert "Members" in text_of(h, ADMIN)
    await tap(h, ADMIN, "Remove Anna")
    await tap(h, ADMIN, "Remove Anna")
    await tap(h, ADMIN, "Cancel")
    assert (await h.world.services.users.resolve(HELPER)).kind.value == "helper"
    assert_one_screen(h, ADMIN)


async def test_clear_chat_removes_the_onboarding_record(fresh: Harness) -> None:
    h = fresh
    await say(h, ADMIN, "/start")
    await tap(h, ADMIN, "Let's start")
    storage = h.app.container.get(BotRuntime).storage
    assert await storage.read_record(ADMIN, "onboarding") == {"welcomed": True}
    await clear_chat(h.app.container, ADMIN, MemberId(1))
    assert await storage.read_record(ADMIN, "onboarding") is None


async def test_a_long_telegram_name_is_cut_to_64_and_the_member_still_joins(home: Harness) -> None:
    h = home
    original = h.session._user
    h.session._user = lambda uid: (  # type: ignore[method-assign,assignment]
        {**original(uid), "first_name": "N" * 90} if uid == STRANGER_ID else original(uid)
    )
    await open_members(h)
    link, _ = await new_link(h)
    await say(h, STRANGER_ID, f"/start {link.split('start=')[1]}")
    member = await h.world.services.users.member_by_telegram_id(STRANGER_ID)
    assert member is not None and member.display_name == "N" * 64
    assert "1 of 3" in text_of(h, STRANGER_ID)


async def test_a_blocked_admin_chat_does_not_undo_a_join(home: Harness) -> None:
    h = home
    await open_members(h)
    link, _ = await new_link(h)
    h.session.script_error(SendMessage, forbidden(), chat_id=ADMIN)
    await say(h, STRANGER_ID, f"/start {link.split('start=')[1]}")
    assert (await h.world.services.users.resolve(STRANGER_ID)).kind.value == "helper"
    assert "1 of 3" in text_of(h, STRANGER_ID)
    assert not [m for m in bot_messages(h, ADMIN) if "joined as a helper" in m.text]
    h.session.assert_private_only()

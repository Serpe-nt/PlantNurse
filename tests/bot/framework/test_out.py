"""TelegramOut: the per-chat queue, coalescing, retry-after and uncertain sends (sections 9.2, 10)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest
from aiogram.methods import EditMessageText, SendMessage, SendPhoto

from plantnurse.bot.ui.out import EditOutcome, SendState, TelegramOut
from plantnurse.bot.ui.text import CAPTION_LIMIT, MESSAGE_LIMIT
from plantnurse.bot.ui.working import working
from plantnurse.domain.bot_framework import PhotoRef, View
from tests.bot.conftest import ADMIN, HELPER, Harness
from tests.fakes.telegram import retry_after


def out_of(h: Harness) -> TelegramOut:
    return h.app.container.get(TelegramOut)


async def settle() -> None:
    """Let the chat worker reach its wait (the out record is read from the database first)."""
    await asyncio.sleep(0.1)


async def test_a_lone_edit_goes_out_without_waiting(harness: Harness) -> None:
    h, out = harness, out_of(harness)
    sent = await out.send(ADMIN, View(text="start"))
    assert sent.message_id is not None
    # the clock is not advanced: the first edit of a message is sent at once
    assert await asyncio.wait_for(out.edit(ADMIN, sent.message_id, View(text="now")), 5) is (
        EditOutcome.edited
    )
    assert [e.text for e in h.calls_of(EditMessageText)] == ["now"]


async def test_ten_edits_in_a_window_make_at_most_two_requests_with_the_last_state(
    harness: Harness,
) -> None:
    h, out = harness, out_of(harness)
    sent = await out.send(ADMIN, View(text="start"))
    assert sent.state is SendState.sent and sent.message_id is not None
    first = out.edit(ADMIN, sent.message_id, View(text="state 0"))
    await asyncio.wait_for(first, 5)  # leading edge: out at once
    futures = [out.edit(ADMIN, sent.message_id, View(text=f"state {n}")) for n in range(1, 10)]
    await settle()
    # inside the window: exactly one request so far, and the pending edit is held
    assert [e.text for e in h.calls_of(EditMessageText)] == ["state 0"]
    assert not futures[-1].done()
    h.clock.advance(timedelta(seconds=1))
    outcomes = await asyncio.wait_for(asyncio.gather(*futures), 5)
    assert outcomes.count(EditOutcome.edited) == 1
    assert outcomes.count(EditOutcome.superseded) == 8
    edits = h.calls_of(EditMessageText)
    assert [e.text for e in edits] == ["state 0", "state 9"]
    assert h.screen(ADMIN).text == "state 9"


async def test_an_edit_after_a_trailing_send_waits_for_that_sends_window(harness: Harness) -> None:
    h, out = harness, out_of(harness)
    sent = await out.send(ADMIN, View(text="start"))
    assert sent.message_id is not None
    await asyncio.wait_for(out.edit(ADMIN, sent.message_id, View(text="a")), 5)  # t=0
    held = out.edit(ADMIN, sent.message_id, View(text="b"))
    await settle()
    h.clock.advance(timedelta(seconds=1))  # t=1: the trailing send
    await asyncio.wait_for(held, 5)
    h.clock.advance(timedelta(seconds=0.5))  # t=1.5
    late = out.edit(ADMIN, sent.message_id, View(text="c"))
    await settle()
    assert not late.done()
    h.clock.advance(timedelta(seconds=0.4))  # t=1.9: window of the send at t=1 still open
    await settle()
    assert not late.done()
    assert [e.text for e in h.calls_of(EditMessageText)] == ["a", "b"]
    h.clock.advance(timedelta(seconds=0.1))  # t=2
    assert await asyncio.wait_for(late, 5) is EditOutcome.edited
    assert [e.text for e in h.calls_of(EditMessageText)] == ["a", "b", "c"]


async def test_a_drain_counts_the_coalescing_window_as_elapsed(harness: Harness) -> None:
    h, out = harness, out_of(harness)
    sent = await out.send(ADMIN, View(text="start"))
    assert sent.message_id is not None
    await asyncio.wait_for(out.edit(ADMIN, sent.message_id, View(text="a")), 5)
    second = out.edit(ADMIN, sent.message_id, View(text="b"))  # clock not advanced: held
    await asyncio.wait_for(h.drain.drain(), 5)
    assert second.done() and second.result() is EditOutcome.edited
    assert [e.text for e in h.calls_of(EditMessageText)] == ["a", "b"]


async def test_retry_after_pauses_only_that_chat(harness: Harness) -> None:
    h, out = harness, out_of(harness)
    h.session.script_error(SendMessage, retry_after(3), chat_id=ADMIN)
    slow = asyncio.ensure_future(out.send(ADMIN, View(text="for admin")))
    other = await out.send(HELPER, View(text="for helper"))
    assert other.state is SendState.sent
    await settle()
    assert not slow.done()
    h.clock.advance(timedelta(seconds=2))
    await settle()
    assert not slow.done()
    h.clock.advance(timedelta(seconds=1))
    result = await asyncio.wait_for(slow, 2)
    assert result.state is SendState.sent
    assert [m.text for m in h.session.messages(ADMIN)] == ["for admin"]


async def test_a_send_with_no_answer_is_uncertain_not_failed(harness: Harness) -> None:
    h, out = harness, out_of(harness)
    h.session.script_timeout(SendMessage, chat_id=ADMIN)
    result = await asyncio.wait_for(out.send(ADMIN, View(text="maybe")), 2)
    assert result.state is SendState.uncertain


async def test_a_message_over_the_limit_is_refused_before_any_request(harness: Harness) -> None:
    h, out = harness, out_of(harness)
    with pytest.raises(Exception) as caught:
        await out.send(ADMIN, View(text="x" * 4097))
    assert getattr(caught.value, "field", None) == "text"
    assert h.calls_of(SendMessage) == []


async def test_a_group_chat_is_never_a_target(harness: Harness) -> None:
    out: Any = out_of(harness)
    with pytest.raises(Exception) as caught:
        await out.send(-100123, View(text="hi"))
    assert getattr(caught.value, "field", None) == "chat_id"


@pytest.mark.parametrize(
    ("text_len", "photo"),
    [(MESSAGE_LIMIT - 5, None), (CAPTION_LIMIT, PhotoRef(file_id="AgACfake"))],
    ids=["text", "caption"],
)
async def test_working_on_a_nearly_full_screen_still_runs_the_work(
    harness: Harness, text_len: int, photo: PhotoRef | None
) -> None:
    out = out_of(harness)
    view = View(text="x" * text_len, photo=photo)
    sent = await out.send(ADMIN, view)
    assert sent.message_id is not None
    ran: list[str] = []
    async with working(out, ADMIN, message_id=sent.message_id, view=view):
        ran.append("work")
    assert ran == ["work"]


async def test_silent_sets_disable_notification_on_a_message_and_on_a_photo(
    harness: Harness,
) -> None:
    out = out_of(harness)
    await out.send(ADMIN, View(text="quiet"), silent=True)
    await out.send(ADMIN, View(text="quiet photo", photo=PhotoRef(file_id="AgACfake")), silent=True)
    await out.send(ADMIN, View(text="loud"))
    await out.send(ADMIN, View(text="loud photo", photo=PhotoRef(file_id="AgACfake")))
    sent = [c for c in harness.session.calls if isinstance(c, SendMessage | SendPhoto)]
    assert [bool(c.disable_notification) for c in sent] == [True, True, False, False]

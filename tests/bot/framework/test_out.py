"""TelegramOut: the per-chat queue, coalescing, retry-after and uncertain sends (sections 9.2, 10)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest
from aiogram.methods import EditMessageText, SendMessage

from plantnurse.bot.ui.out import EditOutcome, SendState, TelegramOut
from plantnurse.domain.bot_framework import View
from tests.bot.conftest import ADMIN, HELPER, Harness
from tests.fakes.telegram import retry_after


def out_of(h: Harness) -> TelegramOut:
    return h.app.container.get(TelegramOut)


async def settle() -> None:
    """Let the chat worker reach its wait (the out record is read from the database first)."""
    await asyncio.sleep(0.1)


async def test_ten_edits_in_a_second_make_one_request_with_the_last_state(
    harness: Harness,
) -> None:
    h, out = harness, out_of(harness)
    sent = await out.send(ADMIN, View(text="start"))
    assert sent.state is SendState.sent and sent.message_id is not None
    futures = [out.edit(ADMIN, sent.message_id, View(text=f"state {n}")) for n in range(10)]
    h.clock.advance(timedelta(seconds=1))
    outcomes = await asyncio.gather(*futures)
    assert outcomes.count(EditOutcome.edited) == 1
    assert outcomes.count(EditOutcome.superseded) == 9
    edits = h.calls_of(EditMessageText)
    assert [e.text for e in edits] == ["state 9"]
    assert h.screen(ADMIN).text == "state 9"


async def test_a_drain_counts_the_coalescing_window_as_elapsed(harness: Harness) -> None:
    h, out = harness, out_of(harness)
    sent = await out.send(ADMIN, View(text="start"))
    assert sent.message_id is not None
    future = out.edit(ADMIN, sent.message_id, View(text="later"))
    await h.drain.drain()
    assert future.done() and future.result() is EditOutcome.edited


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

"""P7b: fewer waits and less rendering per tap (nudges.md section 6, bot-framework.md section 9.2)."""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import timedelta
from typing import Any, cast

from aiogram.methods import (
    AnswerCallbackQuery,
    EditMessageMedia,
    EditMessageText,
    SendMessage,
)

from plantnurse.bot.flows.members import REMOVED_STUB, removed_subscriber
from plantnurse.bot.nudges.pages import put, rerender_occurrences
from plantnurse.bot.nudges.render import care_page
from plantnurse.bot.nudges.runtime import Memory, Nudges
from plantnurse.bot.ui.out import EditOutcome
from plantnurse.bot.ui.text import MESSAGE_LIMIT
from plantnurse.bot.ui.working import working
from plantnurse.domain.bot_framework import Button, PhotoRef, View
from plantnurse.domain.enums import DeliveryState
from plantnurse.domain.events import MemberRemovedEvent
from tests.bot.nudges.conftest import ADMIN, HELPER, Runner
from tests.bot.nudges.test_more import sent as more_sent
from tests.bot.nudges.test_paging import long_items, pages_of
from tests.bot.nudges.test_removed_member import remove_anna
from tests.bot.nudges.test_shared import two_copies


async def idle(seconds: float = 0.2) -> None:
    """Real time for the bot's tasks to run; the fake clock does not move and nothing is flushed."""
    await asyncio.sleep(seconds)


# -- 1: each item is read once per page build ---------------------------------------------------------
async def test_a_care_message_reads_each_occurrence_once_and_loads_the_plants_in_one_call(
    runner: Runner,
) -> None:
    items = [await runner.item(p) for p in ("monstera", "fern", "aloe")]
    await runner.create(await runner.care_content(items), ["anna"])
    services = runner.world.services
    gets: Counter[int] = Counter()
    single_plants: Counter[int] = Counter()
    all_plants: list[int] = []
    real_get, real_plant, real_plants = (
        services.tasks.get,
        services.inventory.plant,
        services.inventory.plants,
    )

    async def get(occurrence_id: Any) -> Any:
        gets[int(occurrence_id)] += 1
        return await real_get(occurrence_id)

    async def plant(plant_id: Any) -> Any:
        single_plants[int(plant_id)] += 1
        return await real_plant(plant_id)

    async def plants(*a: Any, **k: Any) -> Any:
        all_plants.append(1)
        return await real_plants(*a, **k)

    services.tasks.get, services.inventory.plant, services.inventory.plants = get, plant, plants

    async def no_events() -> None:  # the redraws that events cause are other builds
        return None

    runner.emit = no_events  # type: ignore[method-assign]
    await runner.release()
    assert pages_of(runner, HELPER)  # it was delivered
    assert {i: gets[int(i.occurrence_id)] for i in items} == dict.fromkeys(items, 1), gets
    assert not single_plants, single_plants  # no plant was fetched one by one
    assert len(all_plants) == 1  # the active plants came from one call


# -- 2: one edit per message per tap ------------------------------------------------------------------------
async def emit_without_flushing(runner: Runner) -> None:
    """Relay the recorded events to the subscribers as the bus would, never counting a coalescing window as over."""
    events = runner.h.app.container.events
    store = runner.world.services.store
    work = []
    while runner.cursor < len(store.events):
        event = store.events[runner.cursor]
        runner.cursor += 1
        work += [
            asyncio.ensure_future(s.handler(event))
            for s in events._by_type.get(event.event_type, [])
        ]
    await idle()
    for task in work:
        if not task.done():  # held back by the coalescing window; the checks below report it
            task.cancel()
    await asyncio.gather(*work, return_exceptions=True)


async def test_a_watering_from_a_page_edits_each_copy_once_and_nothing_waits_for_the_window(
    runner: Runner,
) -> None:
    await two_copies(runner, "monstera", "fern")
    await runner.tap(HELPER, "2")  # the sheet
    h = runner.h
    messages = {uid: h.screen(uid).message_id for uid in (HELPER, ADMIN)}
    session = h.session
    before = len(session.calls)
    button = h.button(HELPER, "Watered")
    assert button.callback_data is not None
    session.callback(HELPER, messages[HELPER], button.callback_data)
    h.clock.advance(timedelta(seconds=2))  # past the throttle only
    await idle()
    await emit_without_flushing(runner)
    await idle()
    sent = [c for c in session.calls[before:] if isinstance(c, EditMessageText)]
    per_message = Counter((c.chat_id, c.message_id) for c in sent)
    assert per_message == {(uid, messages[uid]): 1 for uid in (HELPER, ADMIN)}, per_message
    assert not cast(Any, runner.sink)._rt.out.busy()  # no edit is held back by the window
    for uid in (HELPER, ADMIN):
        assert "done by Anna" in h.screen(uid).text


# -- 3: the answer does not hold up the work --------------------------------------------------------------------
async def test_the_work_starts_before_the_answer_round_trip_ends(runner: Runner) -> None:
    await two_copies(runner, "monstera", "fern")
    h = runner.h
    session = h.session
    real = session.make_request
    gate = asyncio.Event()
    order: list[str] = []

    async def slow_answer(bot: Any, method: Any, timeout: Any = None) -> Any:
        if isinstance(method, AnswerCallbackQuery):
            order.append("answer started")
            await gate.wait()
            order.append("answer finished")
        elif isinstance(method, EditMessageText):
            order.append("edit")
        return await real(bot, method, timeout)

    session.make_request = slow_answer  # type: ignore[method-assign]
    button = h.button(HELPER, "2")
    assert button.callback_data is not None
    session.callback(HELPER, h.screen(HELPER).message_id, button.callback_data)
    h.clock.advance(timedelta(seconds=2))
    await idle(0.4)  # the answer is still out; the handler went on without it
    assert order[:2] == ["answer started", "edit"], order
    assert "answer finished" not in order
    gate.set()
    await idle()
    assert "answer finished" in order


# -- 4: page 1 goes out before the later pages are drawn ---------------------------------------------------------
async def test_page_one_is_sent_before_page_two_is_rendered(
    runner: Runner, monkeypatch: Any
) -> None:
    order: list[str] = []
    real = care_page

    async def traced(c: Any, nudge: Any, chat_id: int, page_no: int, *a: Any, **k: Any) -> Any:
        order.append(f"render {page_no}")
        return await real(c, nudge, chat_id, page_no, *a, **k)

    monkeypatch.setattr("plantnurse.bot.nudges.sink.care_page", traced)
    session = runner.h.session
    inner = session.make_request

    async def traced_send(bot: Any, method: Any, timeout: Any = None) -> Any:
        if isinstance(method, SendMessage) and method.chat_id == HELPER:
            order.append("send")
        return await inner(bot, method, timeout)

    session.make_request = traced_send  # type: ignore[method-assign]
    items = await long_items(runner)
    nudge = await runner.create(await runner.care_content(items), ["anna"])
    await runner.release()
    pages = len(pages_of(runner, HELPER))
    assert pages >= 3
    assert order[:3] == ["render 1", "send", "render 2"], order
    assert order.count("send") == pages
    assert (await runner.state_of(nudge, "anna")) is DeliveryState.sent


async def test_a_later_page_that_cannot_be_drawn_keeps_the_page_already_sent(
    runner: Runner, monkeypatch: Any
) -> None:
    real = care_page

    async def breaks_on_two(
        c: Any, nudge: Any, chat_id: int, page_no: int, *a: Any, **k: Any
    ) -> Any:
        if page_no == 2:
            raise RuntimeError("cannot draw")
        return await real(c, nudge, chat_id, page_no, *a, **k)

    monkeypatch.setattr("plantnurse.bot.nudges.sink.care_page", breaks_on_two)
    items = await long_items(runner)
    nudge = await runner.create(await runner.care_content(items), ["anna"])
    await runner.release()
    assert len(pages_of(runner, HELPER)) == 1  # page 1 arrived and is not sent again
    assert (await runner.state_of(nudge, "anna")) is DeliveryState.uncertain


# -- review: a redraw is skipped only when the view is already on the message or on its way ---------------------
def runtime(runner: Runner) -> Nudges:
    return cast(Any, runner.sink)._rt  # type: ignore[no-any-return]


def drawing(view: View) -> Any:
    async def build(_compact: bool) -> View:
        return view

    return build


def edit_texts(runner: Runner, since: int, chat: int | None = None) -> list[str]:
    return [
        str(c.text)
        for c in runner.h.session.calls[since:]
        if isinstance(c, EditMessageText) and chat in (None, c.chat_id)
    ]


async def test_a_redraw_back_to_the_shown_view_is_not_skipped_while_another_edit_waits(
    runner: Runner,
) -> None:
    await two_copies(runner)
    rt, mid = runtime(runner), runner.h.screen(HELPER).message_id
    a, b = View(text="A"), View(text="B")
    assert await runner.pumped(put(rt, HELPER, mid, drawing(a))) is EditOutcome.edited
    since = len(runner.h.session.calls)
    to_b = asyncio.ensure_future(put(rt, HELPER, mid, drawing(b)))
    await idle(0.05)
    assert edit_texts(runner, since) == []  # B waits out the coalescing window
    back_to_a = asyncio.ensure_future(put(rt, HELPER, mid, drawing(a)))  # undo, unclaim, a revert
    await idle(0.05)
    runner.h.clock.advance(timedelta(seconds=3))
    await runner.h.pump()
    assert await asyncio.wait_for(to_b, 5) is EditOutcome.superseded
    await asyncio.wait_for(back_to_a, 5)
    assert edit_texts(runner, since) == ["A"]  # B never went out; A replaced it in the queue
    assert "B" not in runner.text(HELPER)


async def test_a_redraw_of_the_view_already_on_its_way_is_one_edit(runner: Runner) -> None:
    await two_copies(runner)
    rt, mid = runtime(runner), runner.h.screen(HELPER).message_id
    since = len(runner.h.session.calls)
    first = asyncio.ensure_future(put(rt, HELPER, mid, drawing(View(text="C"))))
    await idle(0.05)
    second = await put(rt, HELPER, mid, drawing(View(text="C")))
    assert second is EditOutcome.not_modified  # skipped, not queued
    await runner.pumped(first)
    assert edit_texts(runner, since) == ["C"]


async def test_a_working_line_edit_makes_the_next_redraw_of_the_old_view_go_out(
    runner: Runner,
) -> None:
    await two_copies(runner)
    rt, mid = runtime(runner), runner.h.screen(HELPER).message_id
    v = View(text="V")
    await runner.pumped(put(rt, HELPER, mid, drawing(v)))

    async def hold() -> None:
        async with working(rt.out, HELPER, message_id=mid, view=v):
            pass

    await runner.pumped(hold())
    runner.h.clock.advance(timedelta(seconds=3))
    await runner.h.pump()
    assert (
        "Working" in runner.text(HELPER) or runner.text(HELPER) != "V"
    )  # the working line is on it
    since = len(runner.h.session.calls)
    await runner.pumped(put(rt, HELPER, mid, drawing(v)))
    assert edit_texts(runner, since) == ["V"]  # not skipped as "already shown"


async def test_the_removal_stub_is_what_the_next_redraw_is_compared_with(runner: Runner) -> None:
    rt = runtime(runner)
    await rt.out.member_seen(HELPER)  # her chat is on record, so its keyboard messages get stubbed
    await two_copies(runner)
    mid = runner.h.screen(HELPER).message_id
    v = View(text="V", rows=((Button(label="ok", callback_data="x"),),), back=False)
    await runner.pumped(put(rt, HELPER, mid, drawing(v)))  # a keyboard message, so removal stubs it
    await remove_anna(runner)
    event = runner.world.services.store.events_of(MemberRemovedEvent)[0]
    handler = removed_subscriber(runner.h.app.container)
    await runner.pumped(handler(event))  # the stub edit is queued by the removal handler
    runner.h.clock.advance(timedelta(seconds=3))
    await runner.h.pump()
    shown = rt.out.shown(HELPER, mid)
    assert shown is not None and shown.text == REMOVED_STUB
    since = len(runner.h.session.calls)
    await runner.pumped(put(rt, HELPER, mid, drawing(v)))
    assert edit_texts(runner, since) == ["V"]


async def test_a_copy_goes_back_to_its_old_text_after_another_member_reverts(
    runner: Runner,
) -> None:
    await two_copies(runner, "monstera", "fern")
    before = runner.text(ADMIN)
    await runner.tap(HELPER, "2")
    await runner.tap(HELPER, "Watered")
    assert "done by Anna" in runner.text(ADMIN)
    await runner.tap(HELPER, "Undo")
    assert runner.text(ADMIN) == before
    assert "done by" not in runner.text(HELPER)


async def test_the_compact_fallback_is_what_is_remembered(runner: Runner) -> None:
    await two_copies(runner)
    rt, mid = runtime(runner), runner.h.screen(HELPER).message_id
    calls = 0

    async def build(compact: bool) -> View:
        nonlocal calls
        calls += 1
        return View(text="short" if compact else "x" * (MESSAGE_LIMIT + 10))

    assert await runner.pumped(put(rt, HELPER, mid, build)) is EditOutcome.edited
    assert calls == 2 and runner.text(HELPER) == "short"
    since = len(runner.h.session.calls)
    assert await runner.pumped(put(rt, HELPER, mid, build)) is EditOutcome.not_modified
    assert edit_texts(runner, since) == []  # the second round found the compact view in place


async def test_a_photo_message_is_skipped_only_when_the_photo_and_caption_are_the_same(
    runner: Runner,
) -> None:
    rt = runtime(runner)
    view = View(text="caption", photo=PhotoRef(file_id="AgACfake"))
    sent = await rt.out.send(HELPER, view)
    assert sent.message_id is not None
    mid = sent.message_id
    session = runner.h.session

    def media(since: int) -> list[Any]:
        return [c for c in session.calls[since:] if isinstance(c, EditMessageMedia)]

    since = len(session.calls)
    await runner.pumped(put(rt, HELPER, mid, drawing(View(text="two", photo=view.photo))))
    assert len(media(since)) == 1
    again = len(session.calls)
    outcome = await runner.pumped(put(rt, HELPER, mid, drawing(View(text="two", photo=view.photo))))
    assert outcome is EditOutcome.not_modified and media(again) == []
    runner.h.clock.advance(timedelta(seconds=3))
    await runner.pumped(put(rt, HELPER, mid, drawing(View(text="three", photo=view.photo))))
    assert len(media(again)) == 1


async def test_the_more_list_is_redrawn_only_when_something_in_it_changed(runner: Runner) -> None:
    shown, behind = await more_sent(runner)
    rt = runtime(runner)
    await runner.tap(HELPER, "More for Monstera")
    since = len(runner.h.session.calls)
    await runner.pumped(rerender_occurrences(rt, [behind[0].occurrence_id]))  # nothing changed
    await runner.h.pump()
    assert edit_texts(runner, since, HELPER) == []  # her list is what it was
    await runner.tap(ADMIN, "More for Monstera")
    await runner.tap(ADMIN, "Clean the leaves")
    await runner.tap(ADMIN, "Done")  # a change inside the list she is looking at
    assert len(edit_texts(runner, since, HELPER)) == 1
    assert "done by Alex" in runner.text(HELPER)
    assert "More for Monstera" in runner.text(HELPER)
    assert shown


async def test_after_a_restart_with_empty_memory_the_first_redraw_is_sent(runner: Runner) -> None:
    items, _ = await two_copies(runner)
    rt = runtime(runner)
    await runner.pumped(rerender_occurrences(rt, [items[0].occurrence_id]))
    since = len(runner.h.session.calls)
    await runner.pumped(rerender_occurrences(rt, [items[0].occurrence_id]))
    assert edit_texts(runner, since) == []  # remembered: nothing changed
    rt.mem = Memory()  # what a restart leaves
    cast(Any, rt.out)._chats.clear()
    await runner.pumped(rerender_occurrences(rt, [items[0].occurrence_id]))
    assert len(edit_texts(runner, since)) == 2  # one per copy: unknown is not "unchanged"

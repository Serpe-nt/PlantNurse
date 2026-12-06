"""The update pipeline: private chats, strangers, roles, answers, errors and the throttle (section 7)."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

import pytest
from aiogram.exceptions import TelegramForbiddenError
from aiogram.methods import AnswerCallbackQuery, EditMessageText, LeaveChat, SendMessage
from aiogram.types import Update
from sqlalchemy import func, select

from plantnurse.bot.middlewares.errors import ErrorBoundary
from plantnurse.bot.storage import SqliteStorage
from plantnurse.bot.ui.constants import (
    ERROR_LINE,
    FLOW_HINT_LINE,
    GROUP_NOTICE,
    PERMISSION_LINE,
    PHOTO_POINTER_LINE,
    STALE_BUTTON_LINE,
    STRANGER_REFUSAL,
)
from plantnurse.bot.ui.text import esc
from plantnurse.db.models.bot import FsmStateRow
from plantnurse.domain.bot_framework import BotRegistry
from plantnurse.domain.ids import PlantId
from tests.bot.conftest import ADMIN, HELPER, STRANGER_ID, Harness
from tests.bot.framework import pkg_slots
from tests.bot.framework.test_navigation import PKG

GROUP = -100123


def group_update(update_id: int, **fields: Any) -> Update:
    return Update.model_validate({"update_id": update_id, **fields})


def group_chat() -> dict[str, Any]:
    return {"id": GROUP, "type": "supergroup", "title": "Plants"}


@pytest.fixture(autouse=True)
def _clear_events() -> None:
    pkg_slots.EVENTS.clear()
    pkg_slots.DIRECT_ON[0] = False


async def fsm_rows(h: Harness, chat_id: int) -> int:
    async with h.app.container.db.session() as session:
        stmt = select(func.count()).select_from(FsmStateRow).where(FsmStateRow.chat_id == chat_id)
        return int((await session.execute(stmt)).scalar_one())


async def test_a_group_message_reaches_no_handler_and_the_bot_joining_gets_one_notice(
    harness: Harness,
) -> None:
    h = harness
    sender = {"id": ADMIN, "is_bot": False, "first_name": "Alex"}
    h.session.enqueue(
        group_update(
            9001,
            message={
                "message_id": 5,
                "date": 1,
                "chat": group_chat(),
                "from": sender,
                "text": "/start",
            },
        )
    )
    joined = {
        "chat": group_chat(),
        "from": sender,
        "date": 1,
        "old_chat_member": {
            "status": "left",
            "user": {"id": 1, "is_bot": True, "first_name": "Bot"},
        },
        "new_chat_member": {
            "status": "member",
            "user": {"id": 1, "is_bot": True, "first_name": "Bot"},
        },
    }
    h.session.enqueue(group_update(9002, my_chat_member=joined))
    h.session.enqueue(group_update(9003, my_chat_member=joined))
    await h.pump()
    sent = [c for c in h.calls_of(SendMessage) if c.chat_id == GROUP]
    assert [c.text for c in sent] == [GROUP_NOTICE]
    assert len([c for c in h.calls_of(LeaveChat) if c.chat_id == GROUP]) == 1
    h.session.assert_private_only(allow_notice_chat=GROUP)


async def test_the_bot_leaves_a_group_even_when_the_notice_fails(harness: Harness) -> None:
    h = harness
    sender = {"id": ADMIN, "is_bot": False, "first_name": "Alex"}
    bot = {"id": 1, "is_bot": True, "first_name": "Bot"}
    joined = {
        "chat": group_chat(),
        "from": sender,
        "date": 1,
        "old_chat_member": {"status": "left", "user": bot},
        "new_chat_member": {"status": "member", "user": bot},
    }
    h.session.script_error(
        SendMessage,
        TelegramForbiddenError(method=SendMessage(chat_id=GROUP, text="x"), message="Forbidden"),
        chat_id=GROUP,
    )
    h.session.enqueue(group_update(9002, my_chat_member=joined))
    await h.pump()
    assert len([c for c in h.calls_of(LeaveChat) if c.chat_id == GROUP]) == 1


async def test_a_stranger_gets_one_refusal_a_day_and_nothing_is_stored(make_harness: Any) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    h.session.text(STRANGER_ID, "ping")
    await h.pump()
    h.session.text(STRANGER_ID, "ping again")
    await h.pump()
    replies = [m.text for m in h.session.messages(STRANGER_ID) if m.from_bot]
    assert replies == [STRANGER_REFUSAL]
    assert await fsm_rows(h, STRANGER_ID) == 0
    h.clock.advance(timedelta(days=1))
    h.session.text(STRANGER_ID, "hello")
    await h.pump()
    assert [m.text for m in h.session.messages(STRANGER_ID) if m.from_bot] == [STRANGER_REFUSAL] * 2


async def test_a_stranger_start_with_a_registered_payload_reaches_the_slot(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    h.session.text(STRANGER_ID, "/start tst_abc123")
    await h.pump()
    assert ("payload", "abc123") in pkg_slots.EVENTS
    assert [m.text for m in h.session.messages(STRANGER_ID) if m.from_bot] == ["payload handled"]
    h.session.text(STRANGER_ID, "/start nothing_registered")
    await h.pump()
    assert [m.text for m in h.session.messages(STRANGER_ID) if m.from_bot][-1] == STRANGER_REFUSAL


async def test_a_helper_never_sees_admin_only_entries_or_actions(make_harness: Any) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    h.session.text(HELPER, "/start")
    h.session.text(ADMIN, "/start")
    await h.pump()
    assert "Admin only" not in [b.text for b in h.buttons(HELPER)]
    assert "Admin only" in [b.text for b in h.buttons(ADMIN)]
    for user in (HELPER, ADMIN):
        await h.tap_and_pump(user, "Plants")
        await h.tap_and_pump(user, "Fern")
    assert "Archive (admin)" not in [b.text for b in h.buttons(HELPER)]
    assert "Everyone action" in [b.text for b in h.buttons(HELPER)]
    assert "Archive (admin)" in [b.text for b in h.buttons(ADMIN)]


async def test_an_admin_callback_by_hand_is_refused_by_the_service_and_the_screen_says_so(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    h.session.text(HELPER, "/start")
    await h.pump()
    await h.tap_and_pump(HELPER, "Plants")
    await h.tap_and_pump(HELPER, "Fern")
    plant = h.ids["fern"]
    h.clock.advance(timedelta(seconds=2))
    h.session.callback(HELPER, h.screen(HELPER).message_id, f"tcb:{plant}")
    await h.pump()
    assert h.screen(HELPER).text.startswith(esc(PERMISSION_LINE))
    assert ("archive_attempt", str(plant)) in pkg_slots.EVENTS
    plain = await h.world.services.inventory.plant(PlantId(plant))
    assert plain.archived_at is None


async def test_a_helper_cannot_open_an_admin_screen_by_hand(make_harness: Any) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    h.session.text(HELPER, "/start")
    await h.pump()
    registry = h.app.container.get(BotRegistry)
    code = registry.screen("tadminonly").code  # type: ignore[union-attr]
    h.session.callback(HELPER, h.screen(HELPER).message_id, f"cgo:{code}")
    await h.pump()
    assert h.screen(HELPER).text.startswith(esc(PERMISSION_LINE))
    assert "PlantNurse" in h.screen(HELPER).text
    assert ("admin_render", "") not in pkg_slots.EVENTS


def log_archive_calls(h: Harness, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Wrap the Inventory fake: each archive call logs how many transport calls came before it."""
    marks: list[int] = []
    inventory = h.world.services.inventory
    real = inventory.archive

    async def archive(*args: Any, **kwargs: Any) -> Any:
        marks.append(len(h.session.calls))  # position in the transport's ordered call list
        return await real(*args, **kwargs)

    monkeypatch.setattr(inventory, "archive", archive)
    return marks


def answer_position(h: Harness, update: Update) -> int:
    assert update.callback_query is not None
    qid = update.callback_query.id
    return next(
        i
        for i, c in enumerate(h.session.calls)
        if isinstance(c, AnswerCallbackQuery) and c.callback_query_id == qid
    )


@pytest.mark.parametrize("user, raises", [(ADMIN, False), (HELPER, True)])
async def test_a_callback_is_answered_before_the_handler_calls_a_service(
    make_harness: Any, monkeypatch: pytest.MonkeyPatch, user: int, raises: bool
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    marks = log_archive_calls(h, monkeypatch)
    h.session.text(user, "/start")
    await h.pump()
    await h.tap_and_pump(user, "Plants")
    await h.tap_and_pump(user, "Fern")
    h.clock.advance(timedelta(seconds=2))
    update = h.session.callback(user, h.screen(user).message_id, f"tcb:{h.ids['fern']}")
    await h.pump()
    assert len(marks) == 1  # the handler did call the service (and then succeeded or raised)
    assert answer_position(h, update) < marks[0]
    refused = h.screen(user).text.startswith(esc(PERMISSION_LINE))
    assert refused is raises


async def test_the_error_boundary_is_first_in_the_outer_update_chain(harness: Harness) -> None:
    chain = harness.app.container.dispatcher.update.outer_middleware
    assert isinstance(chain[0], ErrorBoundary)  # text order depends on it (aiogram 3.34.0)


async def test_the_error_boundary_logs_ids_and_types_but_never_text(
    make_harness: Any, caplog: pytest.LogCaptureFixture
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    h.session.text(ADMIN, "/start")
    await h.pump()
    caplog.set_level(logging.INFO)
    update = h.session.text(ADMIN, "boom secret-text-42")
    await h.pump()
    failed = [r for r in caplog.records if r.getMessage() == "update failed"]
    assert len(failed) == 1
    record = failed[0].__dict__
    assert record["update_id"] == update.update_id and record["error_type"] == "RuntimeError"
    for r in caplog.records:
        assert "secret-text-42" not in r.getMessage()
        assert all("secret-text-42" not in str(v) for v in r.__dict__.values())
    assert h.screen(ADMIN).text.startswith(esc(ERROR_LINE))


async def test_two_callbacks_in_one_second_run_one_handler_and_answer_both(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    h.session.text(ADMIN, "/start")
    await h.pump()
    await h.tap_and_pump(ADMIN, "Plants")
    await h.tap_and_pump(ADMIN, "Fern")
    h.clock.advance(timedelta(seconds=2))
    data = h.button(ADMIN, "Everyone action").callback_data
    assert data is not None
    mid = h.screen(ADMIN).message_id
    first = h.session.callback(ADMIN, mid, data)
    second = h.session.callback(ADMIN, mid, data)
    await h.pump()
    assert sum(1 for k, _ in pkg_slots.EVENTS if k == "archive_attempt") == 1
    for update in (first, second):
        assert update.callback_query is not None
        assert len(h.session.callback_answers(update.callback_query.id)) == 1


async def test_an_album_of_six_reaches_the_photo_handlers_six_times_and_the_fallback_once(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    h.session.text(ADMIN, "/start")
    await h.pump()
    pkg_slots.DIRECT_ON[0] = True
    h.session.album(ADMIN, 6)
    await h.pump()
    assert sum(1 for k, _ in pkg_slots.EVENTS if k == "direct") == 6
    pkg_slots.DIRECT_ON[0] = False
    h.session.album(ADMIN, 6)
    await h.pump()
    assert [v for k, v in pkg_slots.EVENTS if k == "batch"] == ["6"]


async def test_three_texts_in_a_second_are_handled_one_at_a_time_in_order(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    h.session.text(ADMIN, "/start")
    await h.pump()
    for n in (1, 2, 3):
        h.session.text(ADMIN, f"slow {n}")
    await h.pump()
    assert pkg_slots.EVENTS == [
        ("start", "slow 1"),
        ("end", "slow 1"),
        ("start", "slow 2"),
        ("end", "slow 2"),
        ("start", "slow 3"),
        ("end", "slow 3"),
    ]


async def test_fallbacks_run_by_priority_then_home(make_harness: Any) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    h.session.text(ADMIN, "/start")
    await h.pump()
    h.session.text(ADMIN, "claim me")
    await h.pump()
    assert pkg_slots.EVENTS == [("text_fallback_10", "claim me")]
    pkg_slots.EVENTS.clear()
    h.session.text(ADMIN, "something else")
    await h.pump()
    assert [k for k, _ in pkg_slots.EVENTS] == ["text_fallback_10", "text_fallback_20"]
    assert "PlantNurse" in h.screen(ADMIN).text


async def test_without_a_photo_fallback_a_photo_gets_the_pointer(harness: Harness) -> None:
    h = harness
    h.session.text(ADMIN, "/start")
    await h.pump()
    h.session.photo(ADMIN)
    await h.pump()
    assert h.screen(ADMIN).text.startswith(esc(PHOTO_POINTER_LINE))
    assert [b.text for b in h.buttons(ADMIN)][-3:] == ["🏠 Home", "📅 Today", "🔒 🌱 Add plant"]


async def test_text_while_a_flow_is_set_redraws_with_the_hint(harness: Harness) -> None:
    h = harness
    h.session.text(ADMIN, "/start")
    await h.pump()
    storage = h.app.container.dispatcher.fsm.storage
    assert isinstance(storage, SqliteStorage)
    await storage.set_state(storage.key(ADMIN, "default"), "tflow:waiting")
    h.session.text(ADMIN, "random words")
    await h.pump()
    assert h.screen(ADMIN).text.startswith(esc(FLOW_HINT_LINE))
    h.session.text(ADMIN, "/home")  # a command clears the flow
    await h.pump()
    assert await storage.get_state(storage.key(ADMIN, "default")) is None


async def test_stale_buttons_redraw_the_live_screen(harness: Harness) -> None:
    h = harness
    h.session.text(ADMIN, "/start")
    await h.pump()
    h.session.callback(ADMIN, h.screen(ADMIN).message_id, "zzz:99")
    await h.pump()
    assert h.screen(ADMIN).text.startswith(esc(STALE_BUTTON_LINE))
    assert h.calls_of(EditMessageText)

"""QA round 8, bot navigation and render queue: stored records that no longer fit, uncertain screen
sends, out-record reads that fail, timed calls that land late (bot-framework.md 8, 9.2, 11)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import SendMessage
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from plantnurse.bot.ui.copy import line
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.domain.bot_framework import PlantParams, View
from plantnurse.domain.enums import Language
from tests.bot.conftest import ADMIN, Harness
from tests.bot.framework.test_q7_core import CHAT, GatedBot, Plain, RealClock, out_of

KB = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="a", callback_data="a")]])


# -- A51: a stored screen that no longer fits its params is dropped, not fatal -----------------------
class _PlantCard:
    name = "plant_card"
    params_model = PlantParams


def test_a_stored_screen_that_no_longer_fits_its_params_is_dropped() -> None:
    nav = Navigator.__new__(Navigator)
    registry = SimpleNamespace(screen=lambda n: _PlantCard() if n == "plant_card" else None)
    nav._rt = SimpleNamespace(registry=registry)  # type: ignore[assignment]
    rec = {
        "message_id": 1,
        "screen": {"name": "plant_card", "params": {"plant": 5}},  # an older release's key
        "stack": [
            {"name": "plant_card", "params": {}},
            {"name": "plant_card", "params": {"plant_id": 7}},
        ],
    }
    assert nav._ref(rec) is None  # no live screen: /start and home send a fresh one
    kept = nav._stack(rec)
    assert [getattr(r.params, "plant_id", None) for r in kept] == [7]


# -- A52: an uncertain screen send must not leave the old screen live next to a landed one ----------
async def _tap_plants_on(h: Harness, message_id: int) -> None:
    msg = next(m for m in h.session.messages(ADMIN) if m.message_id == message_id)
    data = next(b.callback_data for row in msg.rows for b in row if "Plants" in b.text)
    assert data is not None
    h.session.callback(ADMIN, message_id, data)
    h.clock.advance(timedelta(seconds=2))  # past the callback throttle
    await h.pump()


async def _push_below(h: Harness) -> None:
    """A pushed message after the live screen: the next screen is a send, not an edit."""
    await h.app.container.get(TelegramOut).send(ADMIN, View(text="pushed"))


def _live(h: Harness) -> list[Any]:
    return [m for m in h.session.messages(ADMIN) if m.from_bot and m.rows]


async def test_an_uncertain_screen_send_that_landed_leaves_one_live_screen(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = harness
    h.session.text(ADMIN, "/start")
    await h.pump()
    home_id = h.screen(ADMIN).message_id
    await _push_below(h)  # the screen is no longer the latest message
    original = h.session._handle
    armed = {"left": 1}

    async def posted_then_error(bot: Any, method: Any, timeout: Any = None) -> Any:
        if isinstance(method, SendMessage) and method.reply_markup is not None and armed["left"]:
            armed["left"] -= 1
            await original(bot, method)  # Telegram posts the screen...
            raise TelegramNetworkError(
                method=method, message="Request timeout error"
            )  # ...reply lost
        return await original(bot, method)

    monkeypatch.setattr(h.session, "_handle", posted_then_error)
    await _tap_plants_on(h, home_id)
    live = _live(h)
    assert len(live) == 1, [m.text for m in live]
    assert live[0].message_id != home_id
    old = next(m for m in h.session.messages(ADMIN) if m.message_id == home_id)
    assert (old.text, old.rows) == (line(Language.en, "screen_stub_unsure"), ())


async def test_an_uncertain_screen_send_that_did_not_land_says_so_on_the_old_screen(
    harness: Harness,
) -> None:
    h = harness
    h.session.text(ADMIN, "/start")
    await h.pump()
    home_id = h.screen(ADMIN).message_id
    await _push_below(h)
    h.session.script_timeout(SendMessage, chat_id=ADMIN)
    await _tap_plants_on(h, home_id)
    old = next(m for m in h.session.messages(ADMIN) if m.message_id == home_id)
    assert "/start" in old.text and old.rows == ()  # the member is told how to get the menu back


# -- A53: a failed out-record read is retried and never overwrites the stored keyboards -------------
class FlakyStore:
    def __init__(self, record: dict[str, Any]) -> None:
        self.record = record
        self.fail_reads = 1
        self.writes: list[Any] = []

    async def read_record(self, chat_id: int, kind: str) -> Any:
        if self.fail_reads:
            self.fail_reads -= 1
            raise RuntimeError("database is locked")
        return self.record

    async def write_record(self, chat_id: int, kind: str, data: Any) -> None:
        self.writes.append(data)
        self.record = data


async def test_a_failed_out_record_read_is_retried_and_keeps_stored_keyboards() -> None:
    stored = {
        "latest_message_id": 20,
        "keyboards": [
            {"message_id": 10, "sent_at": "2026-12-10T10:00:00+00:00", "photo": False},
            {"message_id": 11, "sent_at": "2026-12-11T10:00:00+00:00", "photo": False},
        ],
    }
    store = FlakyStore(stored)
    out = TelegramOut(GatedBot(), RealClock(), Plain(), store)  # type: ignore[arg-type]
    await out.member_seen(CHAT)  # the read fails here
    assert store.writes == []
    await out.call(CHAT, SendMessage(chat_id=CHAT, text="new", reply_markup=KB))
    assert [k["message_id"] for k in store.writes[-1]["keyboards"]] == [10, 11, 501]
    assert store.writes[-1]["latest_message_id"] == 501


async def test_nothing_is_written_while_the_stored_record_cannot_be_read() -> None:
    store = FlakyStore({"latest_message_id": 20, "keyboards": []})
    store.fail_reads = 99
    out = TelegramOut(GatedBot(), RealClock(), Plain(), store)  # type: ignore[arg-type]
    await out.member_seen(CHAT)
    await out.call(CHAT, SendMessage(chat_id=CHAT, text="new", reply_markup=KB))
    assert store.writes == []  # a write would erase the stored keyboards
    assert [k.message_id for k in await out.keyboard_messages(CHAT)] == [501]  # kept in memory


# -- A54: a timed call that lands after its timeout is recorded like a late send ---------------------
async def test_a_timed_call_that_lands_late_is_recorded_like_a_send() -> None:
    bot = GatedBot()
    bot.gate = asyncio.Event()
    out = out_of(bot, timeout_now=True)
    with pytest.raises(TelegramNetworkError):
        await out.call(CHAT, SendMessage(chat_id=CHAT, text="rich", reply_markup=KB), timed=True)
    bot.gate.set()  # Telegram answers late: the message exists and carries buttons
    await asyncio.sleep(0.05)
    assert await out.latest_message_id(CHAT) == 501
    assert [k.message_id for k in await out.keyboard_messages(CHAT)] == [501]

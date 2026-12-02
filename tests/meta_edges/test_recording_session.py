"""The recording Telegram transport behaves like Telegram where the bot tests depend on it."""

from __future__ import annotations

import io
from datetime import UTC, datetime

import pytest
from aiogram import Bot
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramConflictError,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramNotFound,
    TelegramRetryAfter,
)
from aiogram.methods import DeleteMessage, EditMessageText, GetUpdates, LeaveChat, SendMessage
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from PIL import Image

from plantnurse.clock import ManualClock
from tests.fakes.telegram import (
    GROUP_NOTICE,
    RecordingSession,
    bad_request,
    conflict,
    forbidden,
    not_found,
    retry_after,
)

START = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)
KEYBOARD = InlineKeyboardMarkup(
    inline_keyboard=[[InlineKeyboardButton(text="Go", callback_data="cbk")]]
)


@pytest.fixture
def session() -> RecordingSession:
    return RecordingSession(ManualClock(START))


@pytest.fixture
def bot(session: RecordingSession) -> Bot:
    return Bot("1:TEST", session=session)


async def test_ids_are_shared_and_edits_and_deletes_show(
    session: RecordingSession, bot: Bot
) -> None:
    session.text(5, "hello")
    sent = await bot.send_message(5, "<b>hi</b>", reply_markup=KEYBOARD)
    assert sent.message_id == 2
    assert [(m.message_id, m.from_bot) for m in session.messages(5)] == [(1, False), (2, True)]
    await bot.edit_message_text("changed", chat_id=5, message_id=2)
    last = session.messages(5)[-1]
    assert (last.text, last.rows) == ("changed", ())
    await bot.delete_message(5, 2)
    assert [m.message_id for m in session.messages(5)] == [1]
    assert session.calls[-1].__class__ is DeleteMessage


async def test_telegram_edit_refusals(session: RecordingSession, bot: Bot) -> None:
    sent = await bot.send_message(5, "same", reply_markup=KEYBOARD)
    with pytest.raises(TelegramBadRequest, match="not modified"):
        await bot.edit_message_text(
            "same", chat_id=5, message_id=sent.message_id, reply_markup=sent.reply_markup
        )
    with pytest.raises(TelegramBadRequest, match="not found"):
        await bot.edit_message_text("x", chat_id=5, message_id=99)
    with pytest.raises(TelegramBadRequest, match="not found"):
        await bot.delete_message(5, 99)
    assert [type(c) for c in session.calls] == [
        SendMessage,
        EditMessageText,
        EditMessageText,
        DeleteMessage,
    ]


async def test_updates_are_served_once_and_repeat_adds_one(
    session: RecordingSession, bot: Bot
) -> None:
    update = session.text(5, "/start")
    session.repeat(update)
    first = await bot.get_updates()
    assert [u.update_id for u in first] == [update.update_id, update.update_id]
    assert first[0].message is not None
    assert first[0].message.bot is bot
    assert await bot.get_updates() == []
    assert isinstance(session.calls[0], GetUpdates)


def test_an_album_shares_one_group_id_and_the_caption_is_on_the_first(
    session: RecordingSession,
) -> None:
    updates = session.album(7, 6, caption="six")
    groups = {u.message.media_group_id for u in updates if u.message}
    assert len(updates) == 6
    assert len(groups) == 1
    assert [bool(u.message.caption) for u in updates if u.message] == [
        True,
        False,
        False,
        False,
        False,
        False,
    ]
    assert [m.message_id for m in session.messages(7)] == [1, 2, 3, 4, 5, 6]


async def test_document_photo_carries_exif_gps(session: RecordingSession, bot: Bot) -> None:
    update = session.document_photo(7)
    assert update.message is not None
    assert update.message.document is not None
    file = await bot.get_file(update.message.document.file_id)
    assert file.file_path is not None
    buffer = io.BytesIO()
    await bot.download_file(file.file_path, buffer)
    gps = Image.open(io.BytesIO(buffer.getvalue())).getexif().get_ifd(0x8825)
    assert gps[1] == "N"
    assert gps[3] == "E"


async def test_callback_and_reply_builders(session: RecordingSession, bot: Bot) -> None:
    sent = await bot.send_message(5, "menu", reply_markup=KEYBOARD)
    tap = session.callback(5, sent.message_id, "cbk")
    reply = session.reply_to(5, sent.message_id, "answer")
    assert tap.callback_query is not None
    assert tap.callback_query.data == "cbk"
    assert tap.callback_query.message is not None
    assert reply.message is not None
    assert reply.message.reply_to_message is not None
    assert reply.message.reply_to_message.message_id == sent.message_id
    with pytest.raises(AssertionError):
        session.callback(5, 999, "x")


async def test_scripted_errors_and_timeouts(session: RecordingSession, bot: Bot) -> None:
    session.script_error(SendMessage, retry_after(3), chat_id=5, times=2)
    for _ in range(2):
        with pytest.raises(TelegramRetryAfter) as caught:
            await bot.send_message(5, "x")
        assert caught.value.retry_after == 3
    await bot.send_message(6, "other chat is fine")
    await bot.send_message(5, "third works")
    session.script_timeout(SendMessage)
    with pytest.raises(TelegramNetworkError):
        await bot.send_message(5, "x")
    assert session.messages(5)[-1].text == "third works"
    assert len(session.calls) == 5


async def test_private_only_assertion(session: RecordingSession, bot: Bot) -> None:
    await bot.send_message(5, "fine")
    session.assert_private_only()
    await bot.send_message(-100123, GROUP_NOTICE)
    await bot.leave_chat(-100123)
    session.assert_private_only(allow_notice_chat=-100123)
    assert isinstance(session.calls[-1], LeaveChat)
    with pytest.raises(AssertionError, match="-100123"):
        session.assert_private_only()
    await bot.send_message(-100123, "something else")
    with pytest.raises(AssertionError, match="SendMessage"):
        session.assert_private_only(allow_notice_chat=-100123)


async def test_callback_answers_are_recorded(session: RecordingSession, bot: Bot) -> None:
    await bot.answer_callback_query("cb1")
    assert len(session.callback_answers("cb1")) == 1
    assert session.callback_answers("nope") == ()


@pytest.mark.parametrize(
    ("method", "make_error", "expected"),
    [
        (GetUpdates, conflict, TelegramConflictError),
        (SendMessage, forbidden, TelegramForbiddenError),
        (DeleteMessage, lambda: bad_request("message can't be deleted"), TelegramBadRequest),
        (SendMessage, lambda: not_found("chat not found"), TelegramNotFound),
    ],
)
async def test_scripted_errors_raise_the_matching_aiogram_type(
    session: RecordingSession,
    bot: Bot,
    method: type,
    make_error: object,
    expected: type[TelegramAPIError],
) -> None:
    session.script_error(method, make_error())  # type: ignore[operator]
    with pytest.raises(expected):
        if method is GetUpdates:
            await bot.get_updates()
        elif method is SendMessage:
            await bot.send_message(5, "x")
        else:
            await bot.delete_message(5, 1)
    assert isinstance(session.calls[-1], method)

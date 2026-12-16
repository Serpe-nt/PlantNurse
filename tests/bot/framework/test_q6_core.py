"""QA round 6: stale-data parsing, rejected stored file IDs, rich pages on the keyboard record."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import SendPhoto, SendRichMessage
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto

from plantnurse.bot.middlewares.stale import forged
from plantnurse.bot.ui.copy import line
from plantnurse.bot.ui.out import SendState, TelegramOut
from plantnurse.bot.ui.photo import StoredPhotoRef
from plantnurse.bot.ui.text import esc
from plantnurse.domain.bot_framework import PhotoRef, View
from plantnurse.domain.enums import Language
from plantnurse.domain.ids import MAX_ID
from tests.bot.conftest import ADMIN, Harness
from tests.bot.framework.test_navigation import PKG


@pytest.mark.parametrize("data", ["pab:²", "pab:-¹", "cgo:cc:²", "pab:٣", "x:١٢٣"])
def test_non_ascii_digits_are_not_ids_and_never_raise(data: str) -> None:
    assert forged(data) is False


def test_a_forged_ascii_id_is_still_stale() -> None:
    assert forged(f"pab:{MAX_ID + 1}") and forged("pab:-99999999999999999999")
    assert not forged("pab:12:-3")


async def test_superscript_callback_data_does_not_reach_the_error_boundary(
    make_harness: Callable[..., Any], caplog: pytest.LogCaptureFixture
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    h.session.text(ADMIN, "/start")
    await h.pump()
    caplog.set_level(logging.ERROR)
    h.session.callback(ADMIN, h.screen(ADMIN).message_id, "zzz:²")
    await h.pump()
    assert esc(line(Language.en, "error")) not in h.screen(ADMIN).text
    assert not [r for r in caplog.records if r.getMessage() == "update failed"]


def stored(forgotten: list[str], remembered: list[str], file_id: str = "STALE") -> StoredPhotoRef:
    async def forget() -> None:
        forgotten.append(file_id)

    async def remember(new: str) -> None:
        remembered.append(new)

    return StoredPhotoRef(
        file_id=file_id,
        forget=forget,
        reload=lambda: PhotoRef(data=b"PNG", filename="card.png", remember=remember),
    )


@pytest.mark.parametrize(
    "message",
    [
        "Bad Request: wrong file identifier/HTTP URL specified",
        "Bad Request: wrong file_id or the file is temporarily unavailable",
    ],
)
async def test_a_rejected_file_id_is_forgotten_and_the_file_uploaded_once_more(
    make_harness: Callable[..., Any], message: str
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    out = h.app.container.get(TelegramOut)
    h.session.script_error(
        SendPhoto,
        TelegramBadRequest(
            method=SendPhoto(chat_id=ADMIN, photo="x"),
            message=message,
        ),
        times=1,
    )
    forgotten: list[str] = []
    remembered: list[str] = []
    sent = await out.send(ADMIN, View(text="card", photo=stored(forgotten, remembered)))
    assert sent.state is SendState.sent
    photos = h.calls_of(SendPhoto)
    assert [isinstance(c.photo, str) for c in photos] == [True, False]
    assert forgotten == ["STALE"] and len(remembered) == 1


async def test_a_rejected_file_id_edit_is_uploaded_again_too(
    make_harness: Callable[..., Any],
) -> None:
    from aiogram.methods import EditMessageMedia

    h: Harness = await make_harness(subpackages=PKG)
    out = h.app.container.get(TelegramOut)
    first = await out.send(ADMIN, View(text="card", photo=PhotoRef(data=b"PNG")))
    assert first.message_id is not None
    h.session.script_error(
        EditMessageMedia,
        TelegramBadRequest(
            method=EditMessageMedia(
                chat_id=ADMIN, message_id=first.message_id, media=InputMediaPhoto(media="x")
            ),
            message="Bad Request: wrong file identifier/HTTP URL specified",
        ),
        times=1,
    )
    forgotten: list[str] = []
    remembered: list[str] = []
    outcome = await asyncio.wait_for(
        out.edit(ADMIN, first.message_id, View(text="card 2", photo=stored(forgotten, remembered))),
        5,
    )
    assert outcome.value == "edited"
    assert forgotten == ["STALE"] and len(remembered) == 1


async def test_other_bad_requests_do_not_forget_the_file_id(
    make_harness: Callable[..., Any],
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    out = h.app.container.get(TelegramOut)
    h.session.script_error(
        SendPhoto,
        TelegramBadRequest(method=SendPhoto(chat_id=ADMIN, photo="x"), message="Bad Request: nope"),
        times=1,
    )
    forgotten: list[str] = []
    sent = await out.send(ADMIN, View(text="card", photo=stored(forgotten, [])))
    assert sent.state is SendState.failed and forgotten == []
    assert len(h.calls_of(SendPhoto)) == 1


async def test_a_rich_page_with_buttons_is_on_the_keyboard_record(
    make_harness: Callable[..., Any],
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    out = h.app.container.get(TelegramOut)
    markup = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Done", callback_data="x:1")]]
    )
    from plantnurse.bot.insights.rich import rich_message

    with_keys = await out.call(
        ADMIN, SendRichMessage(chat_id=ADMIN, rich_message=rich_message("hi"), reply_markup=markup)
    )
    bare = await out.call(ADMIN, SendRichMessage(chat_id=ADMIN, rich_message=rich_message("bye")))
    recorded = {k.message_id for k in await out.keyboard_messages(ADMIN)}
    assert with_keys.message_id in recorded and bare.message_id not in recorded

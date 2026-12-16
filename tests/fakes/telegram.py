"""RecordingSession: the recording Telegram transport of bot-framework.md section 16.

An aiogram `BaseSession` that answers like Telegram without a network: message IDs rise per chat and are
shared by incoming and sent messages, edits change `messages(chat_id)`, deletes remove, uploads get a new file
ID, dates come from the injected clock. `getUpdates` is served from a queue (each update once, `repeat` and
`enqueue` add more), so the real polling loop runs. Pass it to `build_app` as the transport.

Telegram behaviour modelled on purpose: editing text to the same text and keyboard is "message is not
modified"; editing the text of a photo message is "there is no text in the message to edit"; deleting or editing a
message that is not there is a 400. Methods the session does not model and that return bool answer True; any
other unmodelled method raises AssertionError naming it, so a new call never passes silently.

Builders: `text`, `reply_to`, `photo`, `album`, `document_photo` (a JPEG with EXIF GPS), `callback`, `repeat`.
Failures: `script_error`, `script_timeout`; helpers `bad_request`, `retry_after`, `conflict`, `forbidden`,
`not_found` make the errors. `assert_private_only` checks every recorded call. `GROUP_NOTICE` is the contract's
text, copied here because `plantnurse.bot.ui.constants` does not exist yet.
"""

from __future__ import annotations

import asyncio
import io
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import Any, TypeVar

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramConflictError,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramNotFound,
    TelegramRetryAfter,
)
from aiogram.methods import (
    AnswerCallbackQuery,
    DeleteMessage,
    DeleteMessages,
    EditMessageCaption,
    EditMessageMedia,
    EditMessageReplyMarkup,
    EditMessageText,
    GetFile,
    GetMe,
    GetUpdates,
    LeaveChat,
    SendMediaGroup,
    SendMessage,
    SendPhoto,
    SendRichMessage,
    TelegramMethod,
)
from aiogram.types import (
    BufferedInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputFile,
    Message,
    Update,
)
from PIL import Image
from pydantic import BaseModel, ConfigDict

from plantnurse.clock import Clock

GROUP_NOTICE = "I only work in private chats. Please message me directly."
EXIF_GPS_IFD = 0x8825
GPS_LATITUDE = (52.0, 31.0, 12.0)  # fixed test location, north
GPS_LONGITUDE = (13.0, 24.0, 18.0)  # east
T = TypeVar("T")


class RecordedMessage(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    message_id: int
    from_bot: bool
    text: str  # current text, or caption of a photo, after all edits (HTML as sent)
    photo: bool
    rows: tuple[tuple[InlineKeyboardButton, ...], ...]  # current inline keyboard; () when none


@dataclass
class _Rec:
    message_id: int
    from_bot: bool
    from_id: int
    text: str
    photo: bool
    date: int
    markup: InlineKeyboardMarkup | None = None
    file_ids: tuple[str, ...] = ()
    document: bool = False
    media_group_id: str | None = None
    reply_to: int | None = None


@dataclass
class _Scripted:
    method: type[TelegramMethod[Any]]
    chat_id: int | None
    error: TelegramAPIError | None  # None: a timeout
    times: int


@dataclass
class _State:
    chats: dict[int, dict[int, _Rec]] = field(default_factory=dict)
    last_id: dict[int, int] = field(default_factory=dict)


def _placeholder() -> GetMe:
    return GetMe()


def bad_request(message: str) -> TelegramBadRequest:
    return TelegramBadRequest(method=_placeholder(), message=message)


def not_found(message: str) -> TelegramNotFound:
    return TelegramNotFound(method=_placeholder(), message=message)


def forbidden(message: str = "bot was blocked by the user") -> TelegramForbiddenError:
    return TelegramForbiddenError(method=_placeholder(), message=message)


def conflict() -> TelegramConflictError:
    return TelegramConflictError(
        method=_placeholder(),
        message="terminated by other getUpdates request; make sure that only one bot instance is running",
    )


def retry_after(seconds: int) -> TelegramRetryAfter:
    return TelegramRetryAfter(
        method=_placeholder(),
        message=f"Too Many Requests: retry after {seconds}",
        retry_after=seconds,
    )


def _dump(markup: InlineKeyboardMarkup | None) -> dict[str, Any] | None:
    return None if markup is None else markup.model_dump(mode="json", exclude_none=True)


def _jpeg(*, gps: bool) -> bytes:
    image = Image.new("RGB", (64, 48), (90, 140, 70))
    exif = Image.Exif()
    if gps:
        ifd = exif.get_ifd(EXIF_GPS_IFD)
        ifd[1], ifd[2], ifd[3], ifd[4] = "N", GPS_LATITUDE, "E", GPS_LONGITUDE
        exif[EXIF_GPS_IFD] = ifd
    out = io.BytesIO()
    image.save(out, format="JPEG", exif=exif)
    return out.getvalue()


class RecordingSession(BaseSession):
    def __init__(self, clock: Clock, *, bot_id: int = 1) -> None:
        super().__init__()
        self._clock = clock
        self._bot_id = bot_id
        self._state = _State()
        self._queue: list[Update] = []
        self._script: list[_Scripted] = []
        self._answers: dict[str, list[AnswerCallbackQuery]] = {}
        self._files: dict[str, bytes] = {}
        self._counters: dict[str, int] = {}
        self.calls: list[TelegramMethod[Any]] = []

    # --- reading ---------------------------------------------------------------------------
    def messages(self, chat_id: int) -> tuple[RecordedMessage, ...]:
        recs = self._state.chats.get(chat_id, {})
        return tuple(
            RecordedMessage(
                message_id=r.message_id,
                from_bot=r.from_bot,
                text=r.text,
                photo=r.photo,
                rows=tuple(tuple(row) for row in r.markup.inline_keyboard) if r.markup else (),
            )
            for _, r in sorted(recs.items())
        )

    def callback_answers(self, callback_query_id: str) -> tuple[AnswerCallbackQuery, ...]:
        return tuple(self._answers.get(callback_query_id, ()))

    def file_bytes(self, file_id: str) -> bytes | None:
        return self._files.get(file_id)

    # --- helpers ---------------------------------------------------------------------------
    def _n(self, name: str) -> int:
        self._counters[name] = self._counters.get(name, 0) + 1
        return self._counters[name]

    def _now(self) -> int:
        return int(self._clock.now().timestamp())

    def _new_id(self, chat_id: int) -> int:
        self._state.last_id[chat_id] = self._state.last_id.get(chat_id, 0) + 1
        return self._state.last_id[chat_id]

    def _store(self, chat_id: int, rec: _Rec) -> None:
        self._state.chats.setdefault(chat_id, {})[rec.message_id] = rec

    def _chat_type(self, chat_id: int) -> str:
        return "private" if chat_id > 0 else "supergroup"

    def _user(self, user_id: int) -> dict[str, Any]:
        from tests.fakes.household import (
            MEMBERS,  # the bot renames members from this (touch_profile)
        )

        bot = user_id == self._bot_id
        names = {telegram_id: name for _, name, telegram_id in MEMBERS}
        return {
            "id": user_id,
            "is_bot": bot,
            "first_name": "PlantNurse" if bot else names.get(user_id, f"Member {user_id}"),
        }

    def _message_dict(self, chat_id: int, rec: _Rec) -> dict[str, Any]:
        data: dict[str, Any] = {
            "message_id": rec.message_id,
            "date": rec.date,
            "chat": {"id": chat_id, "type": self._chat_type(chat_id)},
            "from": self._user(rec.from_id),
        }
        key = "caption" if rec.photo or rec.document else "text"
        if rec.text or key == "text":
            data[key] = rec.text
        if rec.text.startswith("/") and key == "text":
            data["entities"] = [
                {"type": "bot_command", "offset": 0, "length": len(rec.text.split()[0])}
            ]
        if rec.photo:
            data["photo"] = [
                {
                    "file_id": f,
                    "file_unique_id": f"u-{f}",
                    "width": 64 * (i + 1),
                    "height": 48 * (i + 1),
                }
                for i, f in enumerate(rec.file_ids)
            ]
        if rec.document:
            data["document"] = {
                "file_id": rec.file_ids[0],
                "file_unique_id": f"u-{rec.file_ids[0]}",
                "mime_type": "image/jpeg",
                "file_name": "photo.jpg",
            }
        if rec.markup is not None:
            data["reply_markup"] = rec.markup.model_dump(mode="json", exclude_none=True)
        if rec.media_group_id:
            data["media_group_id"] = rec.media_group_id
        if rec.reply_to is not None and rec.reply_to in self._state.chats.get(chat_id, {}):
            data["reply_to_message"] = self._message_dict(
                chat_id, self._state.chats[chat_id][rec.reply_to]
            )
        return data

    def _message(self, bot: Bot | None, chat_id: int, rec: _Rec) -> Message:
        return Message.model_validate(self._message_dict(chat_id, rec), context={"bot": bot})

    @staticmethod
    def _same(a: InlineKeyboardMarkup | None, b: InlineKeyboardMarkup | None) -> bool:
        return _dump(a) == _dump(b)

    @staticmethod
    def _markup(value: Any) -> InlineKeyboardMarkup | None:
        return value if isinstance(value, InlineKeyboardMarkup) else None

    def _upload(self, media: Any) -> str:
        """The file ID of a photo argument: an upload gets a new ID, a string is kept."""
        if isinstance(media, str):
            return media
        file_id = f"AgAC-{self._n('file')}"
        if isinstance(media, BufferedInputFile):
            self._files[file_id] = media.data
        elif isinstance(media, InputFile):
            self._files[file_id] = b""
        return file_id

    # --- the transport ---------------------------------------------------------------------
    async def close(self) -> None:
        return None

    async def stream_content(
        self,
        url: str,
        headers: dict[str, Any] | None = None,
        timeout: int = 30,
        chunk_size: int = 65536,
        raise_for_status: bool = True,
    ) -> AsyncGenerator[bytes]:
        file_id = url.rsplit("/", 1)[-1]
        data = self._files.get(file_id)
        if data is None:
            raise bad_request("file not found")
        for i in range(0, len(data), chunk_size):
            yield data[i : i + chunk_size]

    async def make_request(
        self, bot: Bot, method: TelegramMethod[T], timeout: int | None = None
    ) -> T:
        self.calls.append(method)
        chat_id = getattr(method, "chat_id", None)
        for s in self._script:
            if (
                type(method) is s.method
                and (s.chat_id is None or s.chat_id == chat_id)
                and s.times > 0
            ):
                s.times -= 1
                if s.error is None:
                    raise TelegramNetworkError(method=method, message="Request timeout error")
                raise s.error
        result = await self._handle(bot, method)
        return result  # type: ignore[no-any-return]

    async def _handle(self, bot: Bot, m: TelegramMethod[Any]) -> Any:
        if isinstance(m, GetUpdates):
            if not self._queue:
                await asyncio.sleep(0.005)
                return []
            take, self._queue = self._queue[: m.limit or 100], self._queue[m.limit or 100 :]
            return [
                Update.model_validate(
                    u.model_dump(mode="json", exclude_none=True, by_alias=True),
                    context={"bot": bot},
                )
                for u in take
            ]
        if isinstance(m, GetMe):
            from aiogram.types import User

            return User(
                id=self._bot_id, is_bot=True, first_name="PlantNurse", username="plantnurse_bot"
            ).as_(bot)
        if isinstance(m, SendMessage):
            return self._send(bot, m, text=m.text, photo=None)
        if isinstance(m, SendRichMessage):
            return self._send(bot, m, text=rich_html(m.rich_message), photo=None)
        if isinstance(m, SendPhoto):
            return self._send(bot, m, text=m.caption or "", photo=self._upload(m.photo))
        if isinstance(m, SendMediaGroup):
            out = []
            group = f"g{self._n('group')}"
            for i, media in enumerate(m.media):
                rec = _Rec(
                    self._new_id(int(m.chat_id)),
                    True,
                    self._bot_id,
                    getattr(media, "caption", None) or "" if i == 0 else "",
                    True,
                    self._now(),
                    file_ids=(self._upload(media.media),),
                    media_group_id=group,
                )
                self._store(int(m.chat_id), rec)
                out.append(self._message(bot, int(m.chat_id), rec))
            return out
        if isinstance(m, EditMessageText):
            return self._edit_text(bot, m)
        if isinstance(m, EditMessageCaption):
            return self._edit_caption(bot, m)
        if isinstance(m, EditMessageReplyMarkup):
            rec = self._existing(m.chat_id, m.message_id, "edit")
            new = self._markup(m.reply_markup)
            if self._same(new, rec.markup):
                raise bad_request(
                    "message is not modified: specified new message content and reply markup are exactly the same"
                )
            rec.markup = new
            return self._message(bot, int(m.chat_id), rec)  # type: ignore[arg-type]
        if isinstance(m, EditMessageMedia):
            rec = self._existing(m.chat_id, m.message_id, "edit")
            rec.file_ids = (self._upload(m.media.media),)
            rec.photo = True
            if getattr(m.media, "caption", None) is not None:
                rec.text = m.media.caption or ""
            rec.markup = self._markup(m.reply_markup)
            return self._message(bot, int(m.chat_id), rec)  # type: ignore[arg-type]
        if isinstance(m, DeleteMessage):
            self._existing(m.chat_id, m.message_id, "delete")
            del self._state.chats[int(m.chat_id)][m.message_id]
            return True
        if isinstance(m, DeleteMessages):
            for mid in m.message_ids:
                self._state.chats.get(int(m.chat_id), {}).pop(mid, None)
            return True
        if isinstance(m, AnswerCallbackQuery):
            self._answers.setdefault(m.callback_query_id, []).append(m)
            return True
        if isinstance(m, LeaveChat):
            return True
        if isinstance(m, GetFile):
            from aiogram.types import File

            return File(
                file_id=m.file_id, file_unique_id=f"u-{m.file_id}", file_path=f"files/{m.file_id}"
            ).as_(bot)
        if m.__returning__ is bool:
            return True
        raise AssertionError(f"RecordingSession does not model {type(m).__name__}")

    def _send(self, bot: Bot, m: Any, *, text: str, photo: str | None) -> Message:
        chat_id = int(m.chat_id)
        rec = _Rec(
            self._new_id(chat_id),
            True,
            self._bot_id,
            text,
            photo is not None,
            self._now(),
            markup=self._markup(m.reply_markup),
            file_ids=(photo,) if photo else (),
        )
        self._store(chat_id, rec)
        return self._message(bot, chat_id, rec)

    def _existing(self, chat_id: Any, message_id: Any, verb: str) -> _Rec:
        rec = (
            self._state.chats.get(int(chat_id), {}).get(message_id) if chat_id is not None else None
        )
        if rec is None:
            raise bad_request(f"message to {verb} not found")
        return rec

    def _edit_text(self, bot: Bot, m: EditMessageText) -> Message:
        rec = self._existing(m.chat_id, m.message_id, "edit")
        if rec.photo or rec.document:
            raise bad_request("there is no text in the message to edit")
        new = self._markup(m.reply_markup)
        if m.text == rec.text and self._same(new, rec.markup):
            raise bad_request(
                "message is not modified: specified new message content and reply markup are exactly the same"
            )
        rec.text, rec.markup = m.text or "", new
        return self._message(bot, int(m.chat_id), rec)  # type: ignore[arg-type]

    def _edit_caption(self, bot: Bot, m: EditMessageCaption) -> Message:
        rec = self._existing(m.chat_id, m.message_id, "edit")
        if not rec.photo:
            raise bad_request("there is no caption in the message to edit")
        new = self._markup(m.reply_markup)
        caption = m.caption or ""
        if caption == rec.text and self._same(new, rec.markup):
            raise bad_request(
                "message is not modified: specified new message content and reply markup are exactly the same"
            )
        rec.text, rec.markup = caption, new
        return self._message(bot, int(m.chat_id), rec)  # type: ignore[arg-type]

    # --- scripted failures ---------------------------------------------------------------
    def script_error(
        self,
        method: type[TelegramMethod[Any]],
        error: TelegramAPIError,
        *,
        chat_id: int | None = None,
        times: int = 1,
    ) -> None:
        self._script.append(_Scripted(method, chat_id, error, times))

    def script_timeout(
        self, method: type[TelegramMethod[Any]], *, chat_id: int | None = None
    ) -> None:
        self._script.append(_Scripted(method, chat_id, None, 1))

    # --- updates -------------------------------------------------------------------------
    def enqueue(self, update: Update) -> None:
        self._queue.append(update)

    def pending_updates(self) -> int:
        """Enqueued updates that getUpdates has not served yet."""
        return len(self._queue)

    def _incoming(self, user_id: int, rec: _Rec, extra: dict[str, Any] | None = None) -> Update:
        self._store(user_id, rec)
        update = Update.model_validate(
            {
                "update_id": self._n("update"),
                "message": self._message_dict(user_id, rec) | (extra or {}),
            }
        )
        self.enqueue(update)
        return update

    def _rec(self, user_id: int, text: str, **kw: Any) -> _Rec:
        photo = kw.pop("photo", False)
        return _Rec(self._new_id(user_id), False, user_id, text, photo, self._now(), **kw)

    def text(self, user_id: int, text: str) -> Update:
        return self._incoming(user_id, self._rec(user_id, text))

    def reply_to(self, user_id: int, message_id: int, text: str) -> Update:
        return self._incoming(user_id, self._rec(user_id, text, reply_to=message_id))

    def _photo_ids(self) -> tuple[str, str]:
        n = self._n("photo")
        small, large = f"in-photo-{n}-s", f"in-photo-{n}-l"
        data = _jpeg(gps=False)
        self._files[small] = self._files[large] = data
        return small, large

    def photo(self, user_id: int, *, caption: str | None = None) -> Update:
        return self._incoming(
            user_id, self._rec(user_id, caption or "", photo=True, file_ids=self._photo_ids())
        )

    def album(self, user_id: int, n: int, *, caption: str | None = None) -> tuple[Update, ...]:
        group = f"album-{self._n('album')}"
        return tuple(
            self._incoming(
                user_id,
                self._rec(
                    user_id,
                    (caption or "") if i == 0 else "",
                    photo=True,
                    file_ids=self._photo_ids(),
                    media_group_id=group,
                ),
            )
            for i in range(n)
        )

    def document_photo(self, user_id: int, *, caption: str | None = None) -> Update:
        file_id = f"in-doc-{self._n('doc')}"
        self._files[file_id] = _jpeg(gps=True)
        return self._incoming(
            user_id, self._rec(user_id, caption or "", document=True, file_ids=(file_id,))
        )

    def callback(self, user_id: int, message_id: int, data: str) -> Update:
        rec = self._state.chats.get(user_id, {}).get(message_id)
        if rec is None:
            raise AssertionError(f"no message {message_id} in chat {user_id} to tap")
        update = Update.model_validate(
            {
                "update_id": self._n("update"),
                "callback_query": {
                    "id": f"cb{self._n('callback')}",
                    "from": self._user(user_id),
                    "chat_instance": f"ci-{user_id}",
                    "message": self._message_dict(user_id, rec),
                    "data": data,
                },
            }
        )
        self.enqueue(update)
        return update

    def repeat(self, update: Update) -> Update:
        self.enqueue(update)
        return update

    # --- checks --------------------------------------------------------------------------
    def assert_private_only(self, allow_notice_chat: int | None = None) -> None:
        notice = left = 0
        for call in self.calls:
            chat_id = getattr(call, "chat_id", None)
            if chat_id is None or (isinstance(chat_id, int) and chat_id > 0):
                continue
            if chat_id == allow_notice_chat:
                if isinstance(call, SendMessage) and call.text == GROUP_NOTICE and notice == 0:
                    notice += 1
                    continue
                if isinstance(call, LeaveChat) and left == 0:
                    left += 1
                    continue
            raise AssertionError(
                f"call to a chat that is not private: {type(call).__name__} chat_id={chat_id}"
            )


_RICH_TAGS = {
    "RichTextBold": "b",
    "RichTextItalic": "i",
    "RichTextUnderline": "u",
    "RichTextStrikethrough": "s",
    "RichTextCode": "code",
}


def _rich_inline(node: Any) -> str:
    if isinstance(node, str):
        return node.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    if isinstance(node, list):
        return "".join(_rich_inline(n) for n in node)
    inner = _rich_inline(node.text)
    tag = _RICH_TAGS.get(type(node).__name__)
    if tag:
        return f"<{tag}>{inner}</{tag}>"
    url = getattr(node, "url", None)
    return f'<a href="{url}">{inner}</a>' if url else inner


def _rich_block(b: Any) -> list[str]:
    if hasattr(b, "items"):  # a list block: one bullet line per item
        return [f"• {' '.join(' '.join(_rich_block(x)) for x in item.blocks)}" for item in b.items]
    return [_rich_inline(b.text)]


def rich_html(message: Any) -> str:
    """A sendRichMessage body as the HTML text a plain send of it would carry (bullets as "• " lines)."""
    lines: list[str] = []
    for b in message.blocks or []:
        lines += _rich_block(b)
    return "\n".join(lines)

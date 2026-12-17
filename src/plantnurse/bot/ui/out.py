"""TelegramOut: the one way the bot sends and edits, with a per-chat render queue (bot-framework.md 9.2).

One FIFO queue per chat; edits of one message coalesce; a 429 pauses only that chat; a send that gets no
answer in time is "uncertain", never "failed". Every wait uses the injected clock.
"""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Literal, TypeVar

from aiogram import Bot
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
)
from aiogram.methods import (
    DeleteMessage,
    EditMessageCaption,
    EditMessageMedia,
    EditMessageText,
    SendChatAction,
    SendMessage,
    SendPhoto,
    TelegramMethod,
)
from aiogram.types import (
    BufferedInputFile,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    LinkPreviewOptions,
    Message,
    ReplyParameters,
)
from pydantic import BaseModel, ConfigDict

from plantnurse.bot.storage import OUT, SqliteStorage
from plantnurse.bot.ui.constants import (
    KEYBOARD_RECORD_DAYS,
    KEYBOARD_RECORD_MAX,
    RETRY_AFTER_MAX_ATTEMPTS,
    SHOWN_KEPT,
)
from plantnurse.bot.ui.keyboard import to_markup
from plantnurse.bot.ui.photo import StoredPhotoRef
from plantnurse.bot.ui.text import CAPTION_LIMIT, MESSAGE_LIMIT, rendered_length
from plantnurse.clock import Clock
from plantnurse.config import DEFAULTS, Settings
from plantnurse.domain.bot_framework import PhotoRef, View
from plantnurse.domain.errors import ValidationFailed

logger = logging.getLogger(__name__)
T = TypeVar("T")
HTML = "HTML"
NO_PREVIEW = LinkPreviewOptions(is_disabled=True)


class SendState(StrEnum):
    sent = "sent"
    uncertain = "uncertain"  # request written, no answer within DEFAULTS.delivery_timeout
    failed = "failed"


class SendResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: SendState
    message_id: int | None = None
    error: str | None = (
        None  # forbidden, chat_not_found, bad_request, too_long, network, retry_after
    )


class EditOutcome(StrEnum):
    edited = "edited"
    not_modified = "not_modified"
    not_found = "not_found"
    too_long = "too_long"  # Telegram rejected the length
    forbidden = "forbidden"
    superseded = (
        "superseded"  # a later edit of the same message replaced this one before it was sent
    )
    failed = "failed"


class SentRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    message_id: int
    sent_at: datetime
    photo: bool


class _Timeout(Exception):
    """A request got no answer in time (internal)."""


@dataclass
class _Op:
    kind: Literal["send", "edit", "delete", "action", "call"]
    run: Callable[[_Op], Awaitable[Any]]
    future: asyncio.Future[Any]
    queued_at: datetime
    retry: bool = True
    timed: bool = False  # a call that waits at most DEFAULTS.delivery_timeout, like a send
    method: Any = None
    message_id: int | None = None
    view: View | None = None
    photo_hint: bool = False
    has_keyboard: bool = False


@dataclass
class _Chat:
    chat_id: int
    queue: deque[_Op] = field(default_factory=deque)
    worker: asyncio.Task[None] | None = None
    current: _Op | None = None
    pause_until: datetime | None = None
    flush: asyncio.Event = field(default_factory=asyncio.Event)
    loaded: bool = False
    persist: bool = False
    dirty: bool = False
    latest: int = 0
    keyboards: list[SentRecord] = field(default_factory=list)
    edited_at: dict[int, datetime] = field(default_factory=dict)  # message_id -> last edit sent
    shown: dict[int, View] = field(
        default_factory=dict
    )  # message_id -> what its last queued edit draws


def _swallow(task: asyncio.Future[Any]) -> None:
    if not task.cancelled():
        task.exception()  # mark retrieved; the caller already moved on


class TelegramOut:
    def __init__(self, bot: Bot, clock: Clock, settings: Settings, storage: SqliteStorage) -> None:
        self._bot = bot
        self._clock = clock
        self._settings = settings
        self._storage = storage
        self._chats: dict[int, _Chat] = {}
        self._late: set[asyncio.Future[None]] = (
            set()
        )  # saves of sends that landed after their timeout

    @property
    def clock(self) -> Clock:
        return self._clock

    # -- bookkeeping ---------------------------------------------------------------------------
    def _chat(self, chat_id: int) -> _Chat:
        if chat_id <= 0:
            raise ValidationFailed(field="chat_id", reason="not_private")
        chat = self._chats.get(chat_id)
        if chat is None:
            chat = self._chats[chat_id] = _Chat(chat_id)
        return chat

    async def _load(self, c: _Chat) -> None:
        if c.loaded:
            return
        try:
            rec = await self._storage.read_record(c.chat_id, OUT)
        except (
            Exception
        ) as exc:  # stays unloaded: the next call reads again, and nothing is saved before
            logger.error("out record unreadable", extra={"error_type": type(exc).__name__})
            return
        c.loaded = True
        if rec:
            c.latest = max(c.latest, int(rec.get("latest_message_id", 0)))
            known = {k.message_id for k in c.keyboards}
            for item in rec.get("keyboards", []):
                r = SentRecord.model_validate(item)
                if r.message_id not in known:
                    c.keyboards.append(r)
            c.keyboards.sort(key=lambda k: k.message_id)

    async def _persist(self, c: _Chat) -> None:
        if not c.persist:
            return
        await self._load(c)
        if not c.loaded:
            return  # writing now would erase the stored keyboards; c.dirty keeps the save due
        cutoff = self._clock.now() - timedelta(days=KEYBOARD_RECORD_DAYS)
        c.keyboards = [k for k in c.keyboards if k.sent_at >= cutoff][-KEYBOARD_RECORD_MAX:]
        data = {
            "latest_message_id": c.latest,
            "keyboards": [k.model_dump(mode="json") for k in c.keyboards],
        }
        try:
            await self._storage.write_record(c.chat_id, OUT, data)
            c.dirty = False
        except Exception as exc:
            logger.error("out record not saved", extra={"error_type": type(exc).__name__})

    async def observe(self, chat_id: int, message_id: int) -> None:
        """An incoming message: kept in memory at once (no await), saved once the sender is a member."""
        c = self._chat(chat_id)
        if message_id > c.latest:
            c.latest = message_id
            c.dirty = True

    async def member_seen(self, chat_id: int) -> None:
        """An update in this chat resolved to a member: from now the out record is kept on disk."""
        c = self._chat(chat_id)
        c.persist = True
        await self._load(c)
        if c.dirty:
            await self._persist(c)

    async def latest_message_id(self, chat_id: int) -> int | None:
        c = self._chat(chat_id)
        await self._load(c)
        return c.latest or None

    async def keyboard_messages(self, chat_id: int) -> tuple[SentRecord, ...]:
        c = self._chat(chat_id)
        await self._load(c)
        return tuple(c.keyboards)

    def _note_sent(self, c: _Chat, message: Message, *, keyboard: bool, photo: bool) -> None:
        c.latest = max(c.latest, message.message_id)
        c.dirty = True
        if keyboard:
            c.keyboards.append(
                SentRecord(message_id=message.message_id, sent_at=self._clock.now(), photo=photo)
            )

    def _note_result(self, c: _Chat, op: _Op, message: Message) -> None:
        """Record the Message a send or a call returned, like any sent message."""
        if op.kind == "send":
            self._note_sent(c, message, keyboard=op.has_keyboard, photo=op.photo_hint)
            return
        markup = getattr(op.method, "reply_markup", None)  # a rich page keeps its buttons on record
        keyboard = isinstance(markup, InlineKeyboardMarkup) and bool(markup.inline_keyboard)
        self._note_sent(c, message, keyboard=keyboard, photo=bool(message.photo))

    def _drop_keyboard(self, c: _Chat, message_id: int) -> None:
        c.keyboards = [k for k in c.keyboards if k.message_id != message_id]
        c.dirty = True

    # -- building requests ---------------------------------------------------------------------
    def _markup(self, view: View) -> InlineKeyboardMarkup | None:
        return to_markup(view.rows, styles=self._settings.tg_button_styles)

    @staticmethod
    def _check(view: View, caption: bool = False) -> None:
        limit = CAPTION_LIMIT if caption or view.photo is not None else MESSAGE_LIMIT
        if rendered_length(view.text) > limit:
            raise ValidationFailed(field="text", reason="too_long")

    @staticmethod
    def _file(ref: PhotoRef) -> str | BufferedInputFile:
        if ref.file_id is not None:
            return ref.file_id
        assert ref.data is not None  # PhotoRef's validator guarantees one source
        return BufferedInputFile(ref.data, filename=ref.filename)

    async def _remember(self, ref: PhotoRef, result: Any) -> None:
        if ref.data is None or ref.remember is None or not isinstance(result, Message):
            return
        if not result.photo:
            return
        try:
            await ref.remember(result.photo[-1].file_id)
        except Exception as exc:
            logger.error("remember failed", extra={"error_type": type(exc).__name__})

    async def _photo_call(
        self, ref: PhotoRef, build: Callable[[PhotoRef], TelegramMethod[Any]]
    ) -> Any:
        """Send or edit with a photo. A rejected stored file ID is forgotten and the file uploaded once more."""
        try:
            result = await self._bot(build(ref))
        except TelegramBadRequest as exc:
            if not (
                isinstance(ref, StoredPhotoRef)
                and ref.file_id is not None
                and ref.reload is not None
                and any(m in str(exc).lower() for m in ("file identifier", "file_id"))
            ):
                raise
            logger.info("stored file id rejected")
            if ref.forget is not None:
                try:
                    await ref.forget()
                except Exception as forget_exc:
                    logger.error("forget failed", extra={"error_type": type(forget_exc).__name__})
            try:
                ref = ref.reload()
            except Exception as reload_exc:  # the file is gone: the first error stands
                logger.error("reload failed", extra={"error_type": type(reload_exc).__name__})
                raise exc from reload_exc
            result = await self._bot(build(ref))
        await self._remember(ref, result)
        return result

    # -- the queue -----------------------------------------------------------------------------
    def _enqueue(self, c: _Chat, op: _Op) -> None:
        c.queue.append(op)
        if c.worker is None or c.worker.done():
            c.flush.clear()  # a drain's flush ends with the work it flushed
            c.worker = asyncio.get_running_loop().create_task(self._work(c))

    async def _wait_flushable(self, c: _Chat, due: datetime) -> None:
        """Wait on the clock until due, or until a drain counts the window as elapsed."""
        while not c.flush.is_set() and self._clock.now() < due:
            sleeper = asyncio.ensure_future(self._clock.sleep_until(due))
            flusher = asyncio.ensure_future(c.flush.wait())
            await asyncio.wait({sleeper, flusher}, return_when=asyncio.FIRST_COMPLETED)
            for task in (sleeper, flusher):
                task.cancel()
            await asyncio.gather(sleeper, flusher, return_exceptions=True)

    async def _work(self, c: _Chat) -> None:
        while c.queue:
            op = c.queue[0]
            window = DEFAULTS.render_coalesce
            last = c.edited_at.get(op.message_id) if op.kind == "edit" and op.message_id else None
            # leading edge: wait only when an edit of this message just went out
            if last is not None:
                await self._wait_flushable(c, last + window)
            if c.pause_until is not None and c.pause_until > self._clock.now():
                await self._clock.sleep_until(c.pause_until)
            c.queue.popleft()
            if op.kind == "edit" and op.message_id is not None:
                now = self._clock.now()
                c.edited_at = {m: t for m, t in c.edited_at.items() if now - t < window}
                c.edited_at[op.message_id] = now
            c.current = op
            try:
                await self._perform(c, op)
            except Exception as exc:  # never end the worker: the queue behind this op must run
                logger.error("render op failed", extra={"error_type": type(exc).__name__})
                if not op.future.done():
                    op.future.set_exception(exc)
            finally:
                c.current = None
        c.flush.clear()

    async def _timed(self, c: _Chat, op: _Op) -> Any:
        request = asyncio.ensure_future(op.run(op))
        timer = asyncio.ensure_future(self._clock.sleep(DEFAULTS.delivery_timeout.total_seconds()))
        await asyncio.wait({request, timer}, return_when=asyncio.FIRST_COMPLETED)
        if request.done():
            timer.cancel()
            return request.result()
        request.add_done_callback(lambda task: self._landed(c, op, task))
        raise _Timeout

    def _landed(self, c: _Chat, op: _Op, task: asyncio.Future[Any]) -> None:
        """A send reported uncertain that Telegram did post after all: record it like any sent message."""
        if task.cancelled() or task.exception() is not None:
            _swallow(task)
            return
        result = task.result()
        if op.kind in ("send", "call") and isinstance(result, Message):
            self._note_result(c, op, result)
            save = asyncio.ensure_future(self._persist(c))
            self._late.add(save)
            save.add_done_callback(self._late.discard)

    def _pause(self, c: _Chat, error: TelegramRetryAfter) -> datetime:
        until = self._clock.now() + timedelta(seconds=error.retry_after)
        c.pause_until = until
        return until

    async def _perform(self, c: _Chat, op: _Op) -> None:
        attempts = 0
        while True:
            try:
                result = await (self._timed(c, op) if op.kind == "send" or op.timed else op.run(op))
            except TelegramRetryAfter as exc:
                until = self._pause(c, exc)
                attempts += 1
                if not op.retry and op.kind == "send":
                    self._finish(c, op, SendResult(state=SendState.uncertain, error="retry_after"))
                    return
                if not op.retry and op.kind == "call":
                    self._fail(c, op, exc)  # the caller sees the 429 and does not repeat it
                    return
                if attempts >= RETRY_AFTER_MAX_ATTEMPTS:
                    self._fail(c, op, exc)
                    return
                await self._clock.sleep_until(until)
                continue
            except _Timeout:
                if op.kind == "call":  # the same "no answer" a send reports as uncertain
                    self._fail(c, op, TelegramNetworkError(op.method, "no answer in time"))
                else:
                    self._finish(c, op, SendResult(state=SendState.uncertain, error="network"))
                return
            except (TelegramAPIError, ValidationFailed) as exc:
                self._fail(c, op, exc)
                return
            await self._succeed(c, op, result)
            return

    def _finish(self, c: _Chat, op: _Op, value: Any) -> None:
        if not op.future.done():
            op.future.set_result(value)

    def _fail(self, c: _Chat, op: _Op, exc: Exception) -> None:
        if op.kind == "call":
            if not op.future.done():
                op.future.set_exception(exc)
            return
        text = str(exc).lower()
        if op.kind == "send":
            if isinstance(exc, TelegramNetworkError):
                value: Any = SendResult(state=SendState.uncertain, error="network")
            else:
                error = (
                    "forbidden"
                    if isinstance(exc, TelegramForbiddenError)
                    else "chat_not_found"
                    if "chat not found" in text
                    else "too_long"
                    if "too long" in text
                    else "retry_after"
                    if isinstance(exc, TelegramRetryAfter)
                    else "bad_request"
                )
                value = SendResult(state=SendState.failed, error=error)
        elif op.kind == "edit":
            value = (
                EditOutcome.not_modified
                if "not modified" in text
                else EditOutcome.not_found
                if "message to edit not found" in text
                else EditOutcome.too_long
                if "too long" in text
                else EditOutcome.forbidden
                if isinstance(exc, TelegramForbiddenError)
                else EditOutcome.failed
            )
        elif op.kind == "delete":
            value = False
        else:
            value = None
        logger.info(
            "telegram op not done",
            extra={"op": op.kind, "error_type": type(exc).__name__},
        )
        self._finish(c, op, value)

    async def _succeed(self, c: _Chat, op: _Op, result: Any) -> None:
        if op.kind == "send":
            assert isinstance(result, Message)
            self._note_result(c, op, result)
            await self._persist(c)
            self._finish(c, op, SendResult(state=SendState.sent, message_id=result.message_id))
        elif op.kind == "edit":
            if op.message_id is not None and not op.has_keyboard:
                self._drop_keyboard(c, op.message_id)
                await self._persist(c)
            self._finish(c, op, EditOutcome.edited)
        elif op.kind == "delete":
            if op.message_id is not None:
                c.shown.pop(op.message_id, None)  # no view outlives its message
                self._drop_keyboard(c, op.message_id)
                await self._persist(c)
            self._finish(c, op, True)
        elif op.kind == "call":
            if isinstance(result, Message):
                self._note_result(c, op, result)
                await self._persist(c)
            self._finish(c, op, result)
        else:
            self._finish(c, op, None)

    def _new_future(self) -> asyncio.Future[Any]:
        return asyncio.get_running_loop().create_future()

    # -- public API ----------------------------------------------------------------------------
    async def send(
        self,
        chat_id: int,
        view: View,
        *,
        reply_to: int | None = None,
        retry_after: bool = True,
        persist: bool = True,
        silent: bool = False,
    ) -> SendResult:
        c = self._chat(chat_id)
        self._check(view)
        markup = self._markup(view)
        if persist:
            c.persist = True
            await self._load(c)

        async def run(op: _Op) -> Message:
            params = ReplyParameters(message_id=reply_to) if reply_to is not None else None
            if view.photo is None:
                return await self._bot(
                    SendMessage(
                        chat_id=chat_id,
                        text=view.text,
                        parse_mode=HTML,
                        link_preview_options=NO_PREVIEW,
                        reply_markup=markup,
                        reply_parameters=params,
                        disable_notification=silent or None,
                    )
                )
            message: Message = await self._photo_call(
                view.photo,
                lambda ref: SendPhoto(
                    chat_id=chat_id,
                    photo=self._file(ref),
                    caption=view.text,
                    parse_mode=HTML,
                    reply_markup=markup,
                    reply_parameters=params,
                    disable_notification=silent or None,
                ),
            )
            return message

        op = _Op(
            "send",
            run,
            self._new_future(),
            self._clock.now(),
            retry=retry_after,
            photo_hint=view.photo is not None,
            has_keyboard=markup is not None,
        )
        if not persist:
            op.has_keyboard = False  # nothing about this chat is recorded
        self._enqueue(c, op)
        result: SendResult = await op.future
        return result

    def edit(
        self, chat_id: int, message_id: int, view: View, *, was_photo: bool | None = None
    ) -> asyncio.Future[EditOutcome]:
        """Queue an edit; edits of one message within the coalescing window collapse to the last."""
        c = self._chat(chat_id)
        photo = (
            was_photo
            if was_photo is not None
            else any(k.message_id == message_id and k.photo for k in c.keyboards)
        )
        self._check(view, caption=photo)  # a text edit of a photo message is a caption edit
        markup = self._markup(view)
        future: asyncio.Future[EditOutcome] = self._new_future()
        self._record(c, message_id, view, future)
        for pending in reversed(c.queue):
            if pending.kind == "delete" and pending.message_id == message_id:
                break  # an edit behind a delete never joins one in front of it (FIFO)
            if pending.kind == "edit" and pending.message_id == message_id:
                if not pending.future.done():
                    pending.future.set_result(EditOutcome.superseded)
                pending.future, pending.view = future, view
                pending.photo_hint = pending.photo_hint or photo
                pending.has_keyboard = markup is not None
                return future

        async def run(op: _Op) -> Any:
            v = op.view
            assert v is not None
            m = self._markup(v)
            if v.photo is not None:
                return await self._photo_call(
                    v.photo,
                    lambda ref: EditMessageMedia(
                        chat_id=chat_id,
                        message_id=message_id,
                        media=InputMediaPhoto(
                            media=self._file(ref), caption=v.text, parse_mode=HTML
                        ),
                        reply_markup=m,
                    ),
                )
            if op.photo_hint:
                return await self._bot(
                    EditMessageCaption(
                        chat_id=chat_id,
                        message_id=message_id,
                        caption=v.text,
                        parse_mode=HTML,
                        reply_markup=m,
                    )
                )
            return await self._bot(
                EditMessageText(
                    chat_id=chat_id,
                    message_id=message_id,
                    text=v.text,
                    parse_mode=HTML,
                    link_preview_options=NO_PREVIEW,
                    reply_markup=m,
                )
            )

        op = _Op(
            "edit",
            run,
            future,
            self._clock.now(),
            message_id=message_id,
            view=view,
            photo_hint=photo,
            has_keyboard=markup is not None,
        )
        self._enqueue(c, op)
        return future

    def shown(self, chat_id: int, message_id: int) -> View | None:
        """What the message will show once every edit queued for it is sent; None when unknown (not
        edited since this process started, or its last edit did not go through)."""
        c = self._chats.get(chat_id)
        return None if c is None else c.shown.get(message_id)

    @staticmethod
    def _record(c: _Chat, message_id: int, view: View, future: asyncio.Future[EditOutcome]) -> None:
        """Remember the view at queue time, so a redraw of what is already on its way is not a second edit
        and a redraw back to an older view is never mistaken for one."""
        c.shown.pop(message_id, None)
        c.shown[message_id] = view
        while len(c.shown) > SHOWN_KEPT:
            c.shown.pop(next(iter(c.shown)))

        def settled(done: asyncio.Future[EditOutcome]) -> None:
            if c.shown.get(message_id) is not view:
                return  # a later edit has its own record
            if done.cancelled() or done.exception() is not None:
                c.shown.pop(message_id, None)
            elif done.result() not in (EditOutcome.edited, EditOutcome.not_modified):
                c.shown.pop(message_id, None)  # not sent, or rejected: what it shows is unknown

        future.add_done_callback(settled)

    async def delete(self, chat_id: int, message_id: int) -> bool:
        c = self._chat(chat_id)
        c.shown.pop(message_id, None)

        async def run(op: _Op) -> Any:
            return await self._bot(DeleteMessage(chat_id=chat_id, message_id=message_id))

        op = _Op("delete", run, self._new_future(), self._clock.now(), message_id=message_id)
        self._enqueue(c, op)
        deleted: bool = await op.future
        return deleted

    async def chat_action(self, chat_id: int, action: Literal["typing", "upload_photo"]) -> None:
        c = self._chat(chat_id)

        async def run(op: _Op) -> Any:
            return await self._bot(SendChatAction(chat_id=chat_id, action=action))

        op = _Op("action", run, self._new_future(), self._clock.now())
        self._enqueue(c, op)
        await op.future

    async def call(
        self,
        chat_id: int,
        method: TelegramMethod[T],
        *,
        retry_after: bool = True,
        timed: bool = False,
    ) -> T:
        """Any method for that chat through the same queue; Telegram errors propagate.

        retry_after=False raises a 429 to the caller instead of waiting and repeating it; timed=True
        raises TelegramNetworkError when there is no answer within the delivery timeout. Together they
        make a call behave like send(retry_after=False)."""
        c = self._chat(chat_id)

        async def run(op: _Op) -> Any:
            return await self._bot(method)

        op = _Op("call", run, self._new_future(), self._clock.now(), retry=retry_after, timed=timed)
        op.method = method
        self._enqueue(c, op)
        result: T = await op.future
        return result

    # -- drain and shutdown --------------------------------------------------------------------
    def flush_all(self) -> None:
        """Count every coalescing window as elapsed (BotDrain)."""
        for c in self._chats.values():
            c.flush.set()

    def busy(self) -> bool:
        """Work is queued or running, leaving out chats paused until after now."""
        now = self._clock.now()
        for c in self._chats.values():
            if not (c.queue or c.current):
                continue
            if c.pause_until is not None and c.pause_until > now:
                continue  # waits for its retry-after on the clock; a drain never moves the clock
            return True
        return False

    async def shutdown(self) -> None:
        for c in self._chats.values():
            if c.worker is not None:
                c.worker.cancel()
        await asyncio.gather(
            *(c.worker for c in self._chats.values() if c.worker), return_exceptions=True
        )

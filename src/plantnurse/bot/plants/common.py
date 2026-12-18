"""Helpers the plant flows share: flow data and markers, operation IDs, photos, advice lines."""

from __future__ import annotations

import hashlib
import io
import logging
import unicodedata
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp
from aiogram import BaseMiddleware, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.methods import GetFile
from aiogram.types import CallbackQuery, Message, TelegramObject

from plantnurse.bot.plants.constants import EARLIER_TODAY_HOURS, MARKERS
from plantnurse.bot.plants.copy import COPY
from plantnurse.bot.plants.states import GROUP_SCREENS
from plantnurse.bot.storage import SqliteStorage
from plantnurse.bot.ui.copy import action_word
from plantnurse.bot.ui.estimates import reading_decides
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import TASK_MARK
from plantnurse.clock import local_to_utc
from plantnurse.container import Container
from plantnurse.domain.bot_framework import BotDeps
from plantnurse.domain.engine import GuardedAdvice
from plantnurse.domain.enums import DecisionAction, GrowingMedium, Language, TaskKind
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import MemberId
from plantnurse.i18n import fmt_date, labelled_estimate

logger = logging.getLogger(__name__)


class FlowStore:
    """Read access to a chat's flow state and data, for screens (which cannot take an FSMContext)."""

    def __init__(self, container: Container) -> None:
        self._container = container

    def _storage(self) -> SqliteStorage:
        storage = self._container.dispatcher.fsm.storage
        assert isinstance(storage, SqliteStorage)
        return storage

    async def state(self, chat_id: int) -> str | None:
        storage = self._storage()
        return await storage.get_state(storage.key(chat_id, "default"))

    async def data(self, chat_id: int) -> dict[str, Any]:
        storage = self._storage()
        return await storage.get_data(storage.key(chat_id, "default"))

    async def drop_marker(self, chat_id: int, name: str, key: str) -> None:
        """Forget one marker (what set_marker(..., None) does, for screens)."""
        storage = self._storage()
        skey = storage.key(chat_id, "default")
        data = await storage.get_data(skey)
        of_kind = dict(data.get(MARKERS, {}).get(name, {}))
        if of_kind.pop(key, None) is not None:
            await storage.set_data(skey, {**data, MARKERS: {**data[MARKERS], name: of_kind}})

    async def reset(self, chat_id: int, keep: tuple[str, ...] = ("seen",)) -> None:
        """End the flow of a chat, keeping only the named data keys."""
        storage = self._storage()
        key = storage.key(chat_id, "default")
        data = await storage.get_data(key)
        await storage.set_state(key, None)
        await storage.set_data(key, {k: v for k, v in data.items() if k in keep})

    async def arrive_at_question(self, chat_id: int) -> None:
        """A question screen was opened: Add plant's own flow ("opening") stays, any other is dropped."""
        storage = self._storage()
        key = storage.key(chat_id, "default")
        data = await storage.get_data(key)
        iq = data.get("iq")
        if iq is not None and iq.get("opening"):
            await storage.set_data(
                key, {**data, "iq": {k: v for k, v in iq.items() if k != "opening"}}
            )
            return
        if (await storage.get_state(key) or "").startswith("IntakeStates:"):
            await storage.set_state(key, None)
        if iq is not None:
            await storage.set_data(key, {k: v for k, v in data.items() if k != "iq"})

    async def drop_group(self, chat_id: int, group: str) -> None:
        """Forget a step of one state group (a step the member walked away from); other flows stay."""
        storage = self._storage()
        key = storage.key(chat_id, "default")
        if (await storage.get_state(key) or "").startswith(f"{group}:"):
            await storage.set_state(key, None)

    async def step(self, chat_id: int, group: str) -> tuple[str | None, dict[str, Any]]:
        """The state's name inside its group ('cands' for 'AddStates:cands') and the flow data."""
        raw = await self.state(chat_id)
        data = await self.data(chat_id)
        if raw is None or not raw.startswith(f"{group}:"):
            return None, data
        return raw.split(":", 1)[1], data


def markers(data: dict[str, Any], name: str) -> dict[str, Any]:
    """The markers of one kind: {key: value}."""
    found = data.get(MARKERS, {}).get(name, {})
    return found if isinstance(found, dict) else {}


async def set_marker(state: FSMContext, name: str, key: str, value: Any | None) -> None:
    """Remember (or, with None, forget) what was just recorded for one key (a plant ID)."""
    data = await state.get_data()
    all_markers: dict[str, Any] = dict(data.get(MARKERS, {}))
    of_kind: dict[str, Any] = dict(all_markers.get(name, {}))
    if value is None:
        of_kind.pop(key, None)
    else:
        of_kind[key] = value
    all_markers[name] = of_kind
    await state.update_data({MARKERS: all_markers})


async def clear_flow(state: FSMContext, **data: Any) -> None:
    """End a flow: forget its state and data, but keep the markers (Logged, Undo, Watered) that outlive flows.

    FSMContext.clear() drops the whole data dict; the care markers must survive their undo window.
    """
    kept = (await state.get_data()).get(MARKERS)
    await state.set_state(None)
    await state.set_data({**data, **({MARKERS: kept} if kept is not None else {})})


async def drop_markers(state: FSMContext, plant_ids: tuple[int, ...]) -> None:
    for name in ("rd", "cl", "np"):
        for plant_id in plant_ids:
            await set_marker(state, name, str(plant_id), None)


async def shown(deps: BotDeps, lang: Language, *texts: str) -> tuple[str, ...]:
    """Stored English texts in the reader's language (Translations.show: English is returned as it is)."""
    return await deps.translations.show(lang, texts)


def op_id(*parts: object) -> str:
    """An operation ID (at most 64 characters, domain.md); a long one is hashed, still deterministic."""
    raw = ":".join(str(p) for p in parts)
    if len(raw) <= 64:
        return raw
    return "tgh:" + hashlib.sha256(raw.encode()).hexdigest()[:60]


def message_id_of(query: CallbackQuery) -> int:
    assert query.message is not None
    return query.message.message_id


def when_to_time(code: str, now: datetime, zone: str) -> datetime | None:
    """The instant a member means by now, earlier today or yesterday; None means now."""
    if code == "now":
        return None
    if code == "earlier":
        midnight = now.astimezone(ZoneInfo(zone)).replace(hour=0, minute=0, second=0, microsecond=0)
        return max(now - timedelta(hours=EARLIER_TODAY_HOURS), midnight)
    # the same wall-clock time on the previous household calendar day, not 24 absolute hours (DST)
    # (a wall time skipped by a clock change maps to the change itself, as every local-date job does)
    local = now.astimezone(ZoneInfo(zone))
    return local_to_utc(local.date() - timedelta(days=1), local.time(), ZoneInfo(zone))


async def member_name(deps: BotDeps, member_id: MemberId | None, lang: Language) -> str:
    if member_id is None:
        return COPY.t(lang, "word.the_app")
    return (await deps.users.member(member_id)).display_name


def advice_lines(
    advice: GuardedAdvice, lang: Language = Language.en, medium: GrowingMedium | None = None
) -> list[str]:
    """The current advice in a few lines; every sentence comes from the engine or care advisor."""
    head = COPY.t(
        lang,
        "advice.now",
        mark=TASK_MARK[TaskKind.water],
        action=action_word(lang, advice.action, medium),
    )
    if advice.next_on is not None and not reading_decides(advice):
        head += f" · {labelled_estimate(lang, fmt_date(lang, advice.next_on))}"
    lines = [head]
    lines += [f"⏸ {esc(h.reason)}" for h in advice.holds]
    lines += [f"⚠️ {esc(s)}" for s in dict.fromkeys(a.summary for a in advice.alerts)]
    if advice.action is DecisionAction.water and advice.technique:
        lines.append(COPY.t(lang, "advice.how", technique=esc(advice.technique)))
    return lines


def typed_name(text: str | None) -> str:
    """A typed name without the whitespace and invisible format characters (zero-width space, joiner,
    direction marks) at its ends; empty when nothing a person can see is left."""
    name = (text or "").strip()
    if not any(not c.isspace() and unicodedata.category(c) not in ("Cf", "Cc") for c in name):
        return ""
    start = 0
    end = len(name)
    while name[start].isspace() or unicodedata.category(name[start]) == "Cf":
        start += 1
    while name[end - 1].isspace() or unicodedata.category(name[end - 1]) == "Cf":
        end -= 1
    return name[start:end]


def photo_part(message: Message) -> tuple[str, str] | None:
    """(file ID, file unique ID) of a photo message or an image document."""
    if message.photo:
        largest = message.photo[-1]
        return largest.file_id, largest.file_unique_id
    document = message.document
    if document is not None and (document.mime_type or "").startswith("image/"):
        return document.file_id, document.file_unique_id
    return None


class PhotoFetchFailed(Exception):
    """Telegram would not hand over the file (too big, network): the caller shows FETCH_FAILED_LINE."""


def photo_failure_line(exc: Exception, lang: Language) -> str:
    key = "line.not_a_photo" if isinstance(exc, ValidationFailed) else "line.fetch_failed"
    return COPY.t(lang, key)


async def fetch_file(out: TelegramOut, message: Message, file_id: str) -> bytes:
    """Download one file; the file lookup goes through the render queue."""
    buffer = io.BytesIO()
    try:
        info = await out.call(message.chat.id, GetFile(file_id=file_id))
        assert info.file_path is not None and message.bot is not None
        await message.bot.download_file(info.file_path, destination=buffer)
    except (TelegramAPIError, aiohttp.ClientError, OSError) as exc:  # TimeoutError is an OSError
        logger.info("photo not fetched", extra={"error_type": type(exc).__name__})
        raise PhotoFetchFailed from exc
    return buffer.getvalue()


def photo_op_id(message: Message, unique_id: str) -> str:
    """One photo part's operation ID: chat, Telegram message and file unique ID, so a redelivery adds nothing."""
    return op_id("tg", message.chat.id, message.message_id, unique_id)


class StaleFlowGuard(BaseMiddleware):
    """Forget a flow state whose screen the member has left (outer middleware of the plants router).

    The bottom row and Back do not clear flow state; without this, a photo sent from Home would be taken
    by a flow the member walked away from.
    """

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        raw = data.get("raw_state")
        group = raw.split(":", 1)[0] if isinstance(raw, str) else None
        screens = GROUP_SCREENS.get(group) if group else None
        nav: Navigator | None = data.get("nav")
        state: FSMContext | None = data.get("state")
        if screens is not None and nav is not None and state is not None:
            current = await nav.current()
            if current is None or current.name not in screens:
                await state.set_state(None)
                data["raw_state"] = None
        return await handler(event, data)


def make_router(name: str) -> Router:
    """A router whose messages first drop a flow state the member has walked away from."""
    router = Router(name=name)
    router.message.outer_middleware(StaleFlowGuard())
    return router

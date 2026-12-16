"""Layer 6: actor resolution and the stranger refusal (bot-framework.md sections 6.2 and 7.6)."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Update

from plantnurse.bot.ui.constants import STRANGER_REFUSAL
from plantnurse.domain.actor import STRANGER
from plantnurse.domain.bot_framework import View
from plantnurse.domain.enums import ActorKind

if TYPE_CHECKING:
    from plantnurse.bot.container import BotRuntime

PAYLOAD = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def start_argument(text: str | None) -> str | None:
    """The payload of '/start <payload>' when it has the payload grammar."""
    if not text:
        return None
    parts = text.split(maxsplit=1)
    if len(parts) != 2 or parts[0].split("@", 1)[0] != "/start" or not PAYLOAD.fullmatch(parts[1]):
        return None
    return parts[1]


class ActorResolution(BaseMiddleware):
    def __init__(self, rt: BotRuntime) -> None:
        self._rt = rt
        self._names: dict[int, str] = {}

    async def __call__(
        self,
        handler: Callable[[Update, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        assert isinstance(event, Update)
        rt = self._rt
        user, chat = data.get("event_from_user"), data.get("event_chat")
        if user is None or chat is None:
            return None
        deps = rt.deps()
        actor = await deps.users.resolve(user.id)
        if actor.kind is not ActorKind.none:
            data["actor"] = actor
            if chat.type == "private" and self._names.get(user.id) != user.full_name:
                await deps.users.touch_profile(user.id, user.full_name)  # a no-op when unchanged
                self._names[user.id] = user.full_name  # once per name per process
            await rt.out.member_seen(chat.id)
            return await handler(event, data)
        arg = start_argument(event.message.text if event.message is not None else None)
        prefixes = [e.prefix for e in rt.registry.entries("start_payload")]
        if arg is not None and any(arg.startswith(p) for p in prefixes):
            data["actor"] = STRANGER  # the start_payload slot decides what a stranger may do
            return await handler(event, data)
        if event.message is not None or event.callback_query is not None:
            await self._refuse(chat.id, user.id)
        return None

    async def _refuse(self, chat_id: int, user_id: int) -> None:
        """One polite refusal per household-local day, remembered in memory only."""
        rt = self._rt
        deps = rt.deps()
        today = rt.clock.now().astimezone(ZoneInfo(await deps.household.time_zone())).date()
        if rt.refused.get(user_id) == today:
            return
        rt.refused[user_id] = today
        await rt.out.send(chat_id, View(text=STRANGER_REFUSAL), persist=False)

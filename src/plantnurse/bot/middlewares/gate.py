"""Layer 2: private chats only (bot-framework.md section 7.2)."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from aiogram import BaseMiddleware
from aiogram.methods import LeaveChat, SendMessage
from aiogram.types import ChatMemberUpdated, TelegramObject, Update

from plantnurse.bot.ui.constants import GROUP_NOTICE

if TYPE_CHECKING:
    from plantnurse.bot.container import BotRuntime

logger = logging.getLogger(__name__)
JOINED = ("member", "administrator")


class PrivateGate(BaseMiddleware):
    def __init__(self, rt: BotRuntime) -> None:
        self._rt = rt

    async def __call__(
        self,
        handler: Callable[[Update, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        assert isinstance(event, Update)
        chat = data.get("event_chat")
        if chat is not None and chat.type == "private":
            return await handler(event, data)
        if chat is not None and event.my_chat_member is not None:
            await self._added(event.my_chat_member)
        return None  # any other update outside a private chat reaches no handler

    async def _added(self, change: ChatMemberUpdated) -> None:
        """The bot was added to a group: one notice and one leave, once per chat per process."""
        chat = change.chat
        if change.new_chat_member.status not in JOINED or chat.id in self._rt.group_handled:
            return
        self._rt.group_handled.add(chat.id)
        bot = self._rt.container.bot
        try:
            if chat.type in ("group", "supergroup"):
                await bot(SendMessage(chat_id=chat.id, text=GROUP_NOTICE))
            await bot(LeaveChat(chat_id=chat.id))
        except Exception as exc:
            logger.error("group leave failed", extra={"error_type": type(exc).__name__})

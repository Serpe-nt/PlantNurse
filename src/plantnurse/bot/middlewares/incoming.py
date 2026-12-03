"""Layer 3: incoming message recording (bot-framework.md section 7.3)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Update

if TYPE_CHECKING:
    from plantnurse.bot.container import BotRuntime


class IncomingRecording(BaseMiddleware):
    """Tells TelegramOut about every incoming message before any handler, so a later navigation
    knows the live screen is no longer the latest message. Memory only; no await can suspend here."""

    def __init__(self, rt: BotRuntime) -> None:
        self._rt = rt

    async def __call__(
        self,
        handler: Callable[[Update, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        assert isinstance(event, Update)
        message = event.message
        if message is not None and message.chat.id > 0:
            await self._rt.out.observe(message.chat.id, message.message_id)
        return await handler(event, data)

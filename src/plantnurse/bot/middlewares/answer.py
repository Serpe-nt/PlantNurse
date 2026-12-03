"""Layer 4: answer every callback query first (bot-framework.md section 7.4)."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramAPIError
from aiogram.methods import AnswerCallbackQuery
from aiogram.types import TelegramObject, Update

if TYPE_CHECKING:
    from plantnurse.bot.container import BotRuntime

logger = logging.getLogger(__name__)


class AnswerCallback(BaseMiddleware):
    """No text: feedback is shown by redrawing the screen, never by a second answer."""

    def __init__(self, rt: BotRuntime) -> None:
        self._rt = rt

    async def __call__(
        self,
        handler: Callable[[Update, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        assert isinstance(event, Update)
        query = event.callback_query
        if query is not None:
            try:
                await self._rt.container.bot(AnswerCallbackQuery(callback_query_id=query.id))
            except TelegramAPIError as exc:  # a query too old to answer must not stop the work
                logger.info("callback not answered", extra={"error_type": type(exc).__name__})
            data["answered"] = True
        return await handler(event, data)

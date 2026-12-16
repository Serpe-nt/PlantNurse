"""Layer 4: answer every callback query first (bot-framework.md section 7.4)."""

from __future__ import annotations

import asyncio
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
        if query is None:
            return await handler(event, data)
        # the answer goes out first, but the work does not wait for its round trip
        answer = asyncio.ensure_future(self._answer(query.id))
        data["answered"] = True
        try:
            await asyncio.sleep(0)  # let the request start before the handler's own requests
            return await handler(event, data)
        except asyncio.CancelledError:
            answer.cancel()  # nobody is left to wait for it
            raise
        finally:
            # the handler's own exception must win over one from the answer
            for done in await asyncio.gather(answer, return_exceptions=True):
                if isinstance(done, Exception):
                    logger.warning(
                        "callback answer failed", extra={"error_type": type(done).__name__}
                    )

    async def _answer(self, query_id: str) -> None:
        try:
            await self._rt.container.bot(AnswerCallbackQuery(callback_query_id=query_id))
        except TelegramAPIError as exc:  # a query too old to answer must not stop the work
            logger.info("callback not answered", extra={"error_type": type(exc).__name__})

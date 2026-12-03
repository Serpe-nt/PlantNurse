"""Layer 5: callback throttle and the per-member text queue (bot-framework.md section 7.5)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Update

from plantnurse.config import DEFAULTS

if TYPE_CHECKING:
    from plantnurse.bot.container import BotRuntime


def queued_text(update: Update) -> bool:
    """A message that waits its turn in the member's text queue (photos, documents and album parts skip it)."""
    m = update.message
    return (
        m is not None
        and m.from_user is not None
        and not (m.photo or m.document or m.media_group_id)
    )


class Throttle(BaseMiddleware):
    def __init__(self, rt: BotRuntime) -> None:
        self._rt = rt

    async def __call__(
        self,
        handler: Callable[[Update, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        assert isinstance(event, Update)
        rt = self._rt
        query = event.callback_query
        if query is not None:
            now = rt.clock.now()
            last = rt.last_callback.get(query.from_user.id)
            if last is not None and now - last < DEFAULTS.callback_throttle:
                return None  # already answered; the extra tap is ignored
            rt.last_callback[query.from_user.id] = now
            return await handler(event, data)
        turn = data.get("turn")
        if turn is None:
            return await handler(event, data)
        async with turn:  # the member's texts run one at a time, in the order they arrived
            return await handler(event, data)

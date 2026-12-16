"""Layer 6b: a callback whose data carries an id no row can have is a stale button (section 5 rules 2 and 8)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Update

from plantnurse.bot.ui.copy import line
from plantnurse.domain.ids import MAX_ID

if TYPE_CHECKING:
    from plantnurse.bot.container import BotRuntime


def forged(data: str) -> bool:
    """True when a field of the data is a number above the largest ID (2^53 - 1); only forged data has one.

    shortcut: a 22-character batch token made only of digits would also match, odds about 1 in 10^18.
    """
    # isascii: str.isdigit() also accepts "²", which int() rejects
    return any(
        part.lstrip("-").isascii() and part.lstrip("-").isdigit() and abs(int(part)) > MAX_ID
        for part in data.split(":")
    )


class StaleData(BaseMiddleware):
    """One check for every callback factory: no handler sees an ID that cannot exist."""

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
        chat = data.get("event_chat")
        if query is None or not query.data or chat is None or not forged(query.data):
            return await handler(event, data)
        lang = await self._rt.language(data["actor"])
        await self._rt.navigator(data["actor"], chat.id).refresh(notice=line(lang, "stale_button"))
        return None

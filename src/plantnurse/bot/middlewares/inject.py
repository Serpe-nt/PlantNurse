"""Layer 7: handler data injection (bot-framework.md section 7.9)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Update

if TYPE_CHECKING:
    from plantnurse.bot.container import BotRuntime


class HandlerData(BaseMiddleware):
    """actor, ctx, deps, nav, out and albums for every handler (state comes from aiogram's own)."""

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
        actor, chat = data["actor"], data["event_chat"]
        data["deps"] = rt.deps()
        data["ctx"] = await rt.context(actor, chat.id)
        data["nav"] = rt.navigator(actor, chat.id)
        data["out"] = rt.out
        data["albums"] = rt.albums
        return await handler(event, data)

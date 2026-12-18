"""Layer 1: the error boundary and in-flight tracking (bot-framework.md section 7.10)."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from aiogram import BaseMiddleware
from aiogram.methods import AnswerCallbackQuery
from aiogram.types import TelegramObject, Update

from plantnurse.bot.middlewares.throttle import queued_text
from plantnurse.bot.ui.copy import line as copy_line
from plantnurse.bot.ui.text import esc
from plantnurse.domain.bot_framework import View
from plantnurse.domain.enums import ActorKind, Language
from plantnurse.domain.errors import NotFound, PermissionDenied
from plantnurse.logging import update_fields

if TYPE_CHECKING:
    from plantnurse.bot.container import BotRuntime

logger = logging.getLogger(__name__)


class ErrorBoundary(BaseMiddleware):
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
        turn = (
            rt.take_turn(event.message.from_user.id)  # type: ignore[union-attr]
            if queued_text(event)
            else None
        )
        data["turn"] = turn
        rt.inflight += 1
        data["answered"] = False
        try:
            return await handler(event, data)
        except Exception as exc:
            await self._handle(event, data, exc)
            return None
        finally:
            if turn is not None:
                await turn.finish()
            rt.inflight -= 1

    async def _handle(self, event: Update, data: dict[str, Any], exc: Exception) -> None:
        actor = data.get("actor")
        member = actor is not None and actor.kind in (ActorKind.admin, ActorKind.helper)
        fields = update_fields(event)
        if not member:  # a stranger's log carries the update type and ID only
            fields = {k: v for k, v in fields.items() if k in ("update_id", "update_type")}
        extra: dict[str, Any] = {**fields, "error_type": type(exc).__name__}
        if member and event.callback_query is not None and event.callback_query.data:
            extra["callback_prefix"] = event.callback_query.data.split(":", 1)[0]
        # A gone item is an expected stale tap the member is told about, not a fault.
        level = logging.WARNING if isinstance(exc, NotFound) else logging.ERROR
        logger.log(level, "update failed", extra=extra)
        query = event.callback_query
        if query is not None and not data.get("answered"):
            try:
                await self._rt.container.bot(AnswerCallbackQuery(callback_query_id=query.id))
            except Exception as answer_exc:
                logger.error("answer failed", extra={"error_type": type(answer_exc).__name__})
        chat = data.get("event_chat")
        if chat is None or chat.id <= 0:
            return
        lang = Language.en
        if member:
            assert actor is not None
            try:
                lang = await self._rt.language(actor)
            except Exception as lang_exc:  # the error line still goes out, in English
                logger.error("language not read", extra={"error_type": type(lang_exc).__name__})
        line = copy_line(
            lang,
            "permission"
            if isinstance(exc, PermissionDenied)
            else "gone"
            if isinstance(exc, NotFound)
            else "error",
        )
        if member:
            assert actor is not None
            nav = self._rt.navigator(actor, chat.id)
            for attempt in (nav.refresh, nav.home):
                try:
                    await attempt(notice=line)
                    return
                except Exception as nav_exc:
                    logger.error("redraw failed", extra={"error_type": type(nav_exc).__name__})
        try:
            await self._rt.out.send(chat.id, View(text=esc(line)), persist=member)
        except Exception as send_exc:
            logger.error("error line not sent", extra={"error_type": type(send_exc).__name__})

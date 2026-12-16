"""The working state: a chat action repeated until the awaited call ends (bot-framework.md 9.6)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Literal

from plantnurse.bot.ui.constants import WORKING_ACTION_INTERVAL_S
from plantnurse.bot.ui.copy import line
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.bot.ui.text import CAPTION_LIMIT, MESSAGE_LIMIT, rendered_length
from plantnurse.domain.bot_framework import View
from plantnurse.domain.enums import Language

logger = logging.getLogger(__name__)


async def _repeat(
    out: TelegramOut, chat_id: int, action: Literal["typing", "upload_photo"]
) -> None:
    while True:
        await out.clock.sleep(WORKING_ACTION_INTERVAL_S)
        try:
            await out.chat_action(chat_id, action)
        except Exception as exc:
            logger.info("chat action failed", extra={"error_type": type(exc).__name__})


@asynccontextmanager
async def working(
    out: TelegramOut,
    chat_id: int,
    *,
    action: Literal["typing", "upload_photo"] = "typing",
    message_id: int | None = None,
    view: View | None = None,
    lang: Language = Language.en,
) -> AsyncIterator[None]:
    """Show a working line (when a message and view are given) and a chat action until the block ends.

    It never redraws on exit: the caller shows the result.
    """
    if message_id is not None and view is not None:
        shown = view.model_copy(update={"text": f"{view.text}\n\n{line(lang, 'working')}"})
        limit = CAPTION_LIMIT if view.photo is not None else MESSAGE_LIMIT
        # a full screen keeps its text (no working line); the chat action still runs
        if rendered_length(shown.text) <= limit:
            out.edit(chat_id, message_id, shown)
    await out.chat_action(chat_id, action)
    task = asyncio.ensure_future(_repeat(out, chat_id, action))
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

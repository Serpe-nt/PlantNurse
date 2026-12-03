"""The working state: a chat action repeated until the awaited call ends (bot-framework.md 9.6)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Literal

from plantnurse.bot.ui.constants import WORKING_ACTION_INTERVAL_S, WORKING_LINE
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.domain.bot_framework import View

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
) -> AsyncIterator[None]:
    """Show a working line (when a message and view are given) and a chat action until the block ends.

    It never redraws on exit: the caller shows the result.
    """
    if message_id is not None and view is not None:
        out.edit(
            chat_id,
            message_id,
            view.model_copy(update={"text": f"{view.text}\n\n{WORKING_LINE}"}),
        )
    await out.chat_action(chat_id, action)
    task = asyncio.ensure_future(_repeat(out, chat_id, action))
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

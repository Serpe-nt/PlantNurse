"""A stand-in for T26's Add plant photo handler (priority 50): records the chats whose photos reach it."""

from __future__ import annotations

from typing import Any

from plantnurse.domain.bot_framework import BotExtensions, PhotoFallbackEntry

SEEN: list[int] = []


async def handle(batch: Any, **_: Any) -> bool:
    SEEN.append(batch.chat_id)
    return True


def register_bot(ext: BotExtensions) -> None:
    ext.photo_fallbacks.add(PhotoFallbackEntry(key="probe_photo", priority=50, handle=handle))

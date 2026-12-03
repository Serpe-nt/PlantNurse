"""Album collection: parts of one media group become one PhotoBatch (bot-framework.md section 9.7)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from aiogram.types import Message

from plantnurse.bot.ui.constants import ALBUM_MAX_PARTS, ALBUM_WAIT_S
from plantnurse.clock import Clock
from plantnurse.domain.bot_framework import PhotoBatch


@dataclass
class _Group:
    parts: dict[int, Message] = field(default_factory=dict)
    last_at: datetime | None = None
    closed: asyncio.Event = field(default_factory=asyncio.Event)  # set: close now (drain)


def _batch(chat_id: int, group_id: str | None, parts: list[Message]) -> PhotoBatch:
    parts = sorted(parts, key=lambda m: m.message_id)[:ALBUM_MAX_PARTS]
    caption = next((m.caption for m in parts if m.caption), None)
    return PhotoBatch(
        chat_id=chat_id, media_group_id=group_id, messages=tuple(parts), caption=caption
    )


class AlbumCollector:
    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._groups: dict[tuple[int, str], _Group] = {}

    async def collect(self, message: Message) -> PhotoBatch | None:
        """A batch for the call made for the first part of an album; None for the other parts."""
        group_id = message.media_group_id
        if group_id is None:
            return _batch(message.chat.id, None, [message])
        key = (message.chat.id, group_id)
        group = self._groups.get(key)
        leader = group is None
        if group is None:
            group = self._groups[key] = _Group()
        group.parts[message.message_id] = message  # a repeated update counts once
        group.last_at = self._clock.now()
        if not leader:
            return None
        while not group.closed.is_set():
            assert group.last_at is not None
            due = group.last_at + timedelta(seconds=ALBUM_WAIT_S)
            if self._clock.now() >= due:
                break
            sleeper = asyncio.ensure_future(self._clock.sleep_until(due))
            closer = asyncio.ensure_future(group.closed.wait())
            await asyncio.wait({sleeper, closer}, return_when=asyncio.FIRST_COMPLETED)
            for task in (sleeper, closer):
                task.cancel()
            await asyncio.gather(sleeper, closer, return_exceptions=True)
        self._groups.pop(key, None)
        return _batch(message.chat.id, group_id, list(group.parts.values()))

    def close_all(self) -> None:
        """Close every open album as if the wait had passed (BotDrain)."""
        for group in self._groups.values():
            group.closed.set()

    def waiting(self) -> int:
        """Albums with a leader waiting for more parts."""
        return len(self._groups)

    def pending(self) -> bool:
        return bool(self._groups)

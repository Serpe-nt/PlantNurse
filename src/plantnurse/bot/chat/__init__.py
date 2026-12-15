"""The chat sub-package of the bot (T44): talking to a plant's assistant in each member's own chat.

Everything reaches the interface through the framework's slots; no framework file is edited.
"""

from __future__ import annotations

from plantnurse.bot.chat.callbacks import (
    AskCb,
    GeneralCb,
    LeaveCb,
    PageCb,
    PhotoCb,
    PickCb,
    SaveCb,
    SugCb,
)
from plantnurse.bot.chat.constants import ASK_LABEL, PHOTO_PRIORITY, TEXT_PRIORITY
from plantnurse.bot.chat.handlers import build_router
from plantnurse.bot.chat.photos import photo_fallback
from plantnurse.bot.chat.routing import text_fallback
from plantnurse.bot.chat.store import ChatStore
from plantnurse.domain.bot_framework import (
    BotExtensions,
    CardAction,
    PhotoFallbackEntry,
    TextFallbackEntry,
)
from plantnurse.domain.events import MemberRemovedEvent, PlantPurgedEvent

CALLBACKS = (AskCb, LeaveCb, PickCb, PageCb, GeneralCb, SaveCb, SugCb, PhotoCb)


def register_bot(ext: BotExtensions) -> None:
    """Add this package's router, callbacks, Ask card action and the two fallbacks."""
    store = ChatStore(ext.container)

    async def member_removed(event: MemberRemovedEvent) -> None:
        await store.purge_member(event.member_id)  # a repeat finds nothing to delete

    async def plant_purged(event: PlantPurgedEvent) -> None:
        await store.purge_plant(event.plant_id)

    ext.container.events.subscribe(MemberRemovedEvent, "bot.chat.member_removed", member_removed)
    ext.container.events.subscribe(PlantPurgedEvent, "bot.chat.plant_purged", plant_purged)
    for factory in CALLBACKS:
        ext.callbacks.add(factory)
    ext.routers.add(build_router(store))
    ext.card_actions.add(
        CardAction(
            key="ask",
            label=ASK_LABEL,
            order=15,
            callback=lambda plant: AskCb(plant_id=plant.id).pack(),
            visible=lambda ctx, plant: plant.archived_at is None,  # an archived plant has no chat
        )
    )
    ext.text_fallbacks.add(
        TextFallbackEntry(key="plant_chat", priority=TEXT_PRIORITY, handle=text_fallback(store))
    )
    ext.photo_fallbacks.add(
        PhotoFallbackEntry(key="plant_chat", priority=PHOTO_PRIORITY, handle=photo_fallback(store))
    )

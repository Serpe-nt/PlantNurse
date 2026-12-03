"""The Telegram bot: framework, registration slots and core screens (bot-framework.md).

`register(container)` is the only entry point the application calls. The foundation owns the Bot, the
Dispatcher and polling; this package adds middlewares, routers, the flow storage and one startup hook.
"""

from __future__ import annotations

import importlib
import logging
from collections.abc import Sequence
from typing import Final

from plantnurse.bot.container import BotDrainImpl, BotRuntime
from plantnurse.bot.middlewares import install
from plantnurse.bot.registry import BotRegistryImpl
from plantnurse.bot.runner import core_router, fallback_router, purge_subscriber, startup_hook
from plantnurse.bot.screens import register_core
from plantnurse.bot.storage import SqliteStorage
from plantnurse.bot.ui.albums import AlbumCollector
from plantnurse.bot.ui.constants import NO_REGISTER_BOT
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.container import Container
from plantnurse.domain.bot_framework import BotDrain, BotRegistry
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.events import PlantPurgedEvent

logger = logging.getLogger(__name__)

SUBPACKAGES: Final[tuple[str, ...]] = ("flows", "plants", "nudges", "chat", "insights")


def register(container: Container, *, subpackages: Sequence[str] | None = None) -> None:
    registry = BotRegistryImpl(container)
    storage = SqliteStorage(container.db, container.clock, container.bot.id)
    out = TelegramOut(container.bot, container.clock, container.settings, storage)
    albums = AlbumCollector(container.clock)
    rt = BotRuntime(container, registry, storage, out, albums)
    container.set_fsm_storage(storage)
    container.provide(BotRegistry, registry)
    container.provide(BotDrain, BotDrainImpl(rt))
    container.provide(TelegramOut, out)
    container.provide(AlbumCollector, albums)
    container.provide(BotRuntime, rt)

    register_core(registry.extensions("core"), container)
    for name in SUBPACKAGES if subpackages is None else subpackages:
        module_path = f"plantnurse.bot.{name}" if name in SUBPACKAGES else name
        module = importlib.import_module(module_path)
        register_bot = getattr(module, "register_bot", None)
        if not callable(register_bot):
            logger.error("sub-package has no register_bot", extra={"package": module_path})
            raise ValidationFailed(field="subpackages", reason=NO_REGISTER_BOT)
        register_bot(registry.extensions(name if name in SUBPACKAGES else module_path))
    registry.finalize()

    dispatcher = container.dispatcher
    install(dispatcher, rt)
    dispatcher.include_router(core_router(rt))
    for router in registry.entries("routers"):
        dispatcher.include_router(router)
    dispatcher.include_router(fallback_router(rt))
    container.on_startup(startup_hook(container))
    container.on_shutdown(out.shutdown)
    container.events.subscribe(
        PlantPurgedEvent, "bot.core.plant_purged", purge_subscriber(container)
    )

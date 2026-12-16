"""The flows sub-package of the bot (T22): setup flows, members and invites, My nudges, Settings.

It fills its slots through register_bot and edits no framework file.
"""

from __future__ import annotations

from aiogram import Router

from plantnurse.bot.flows import (
    join,
    language,
    members,
    my_nudges,
    onboarding,
    rooms,
    settings,
    setup_city,
)
from plantnurse.bot.flows.setup_common import FlowCancel, register_cancel
from plantnurse.domain.bot_framework import BotExtensions


def register_bot(ext: BotExtensions) -> None:
    """Add this package's routers, screens and slot entries."""
    common = Router(name="flows_common")
    register_cancel(common)
    ext.routers.add(common)
    ext.callbacks.add(FlowCancel)
    for module in (setup_city, members, onboarding, rooms, join, my_nudges, settings, language):
        module.register(ext)

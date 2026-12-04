"""The insights sub-package of the bot (T50): help, health report, stats, light, history, art, rich variant.

It fills its slots through register_bot and edits no framework file.
"""

from __future__ import annotations

from plantnurse.bot.insights import (
    art_settings,
    card,
    health_report,
    help,
    history,
    light,
    spend,
    stats,
)
from plantnurse.domain.bot_framework import BotExtensions, HomeMenuEntry


def register_bot(ext: BotExtensions) -> None:
    """Add this package's routers, screens and slot entries."""
    for module in (help, health_report, stats, light, history, card, art_settings, spend):
        module.register(ext)
    ext.home_menu.add(HomeMenuEntry(key="help", label="❓ Help", screen="help", order=90))

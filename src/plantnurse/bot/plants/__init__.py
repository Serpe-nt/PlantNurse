"""The plants sub-package of the bot (T26 takes it over). It registers nothing yet."""

from __future__ import annotations

from plantnurse.domain.bot_framework import BotExtensions


def register_bot(ext: BotExtensions) -> None:
    """Add this package's routers, screens and slot entries (none yet)."""

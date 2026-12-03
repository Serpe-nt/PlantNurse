"""A package for build_app that registers the bot with a chosen list of sub-packages (tests only)."""

from __future__ import annotations

import plantnurse.bot
from plantnurse.container import Container

SUBPACKAGES: list[str] = []


def register(container: Container) -> None:
    plantnurse.bot.register(container, subpackages=SUBPACKAGES)

"""Core screens and their registration (bot-framework.md section 10).

Screens read through protocols and return a View; they record nothing, send nothing and make no AI call.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterable
from typing import TYPE_CHECKING

from plantnurse.bot.ui.theme import ESTIMATE_WORD, TASK_WORD, fmt_date
from plantnurse.domain.bot_framework import Button, HomeMenuEntry
from plantnurse.domain.engine import PlantUpcoming

if TYPE_CHECKING:
    from plantnurse.container import Container
    from plantnurse.domain.bot_framework import BotExtensions

logger = logging.getLogger(__name__)


async def soft_call[T](slot: str, key: str, call: Callable[[], Awaitable[T]], default: T) -> T:
    """A provider that raises is logged and contributes nothing (bot-framework.md rule 10)."""
    try:
        return await call()
    except Exception as exc:
        logger.error(
            "provider failed", extra={"slot": slot, "key": key, "error_type": type(exc).__name__}
        )
        return default


def soft_visible(slot: str, key: str, test: Callable[[], bool]) -> bool:
    """A visibility test that raises hides its entry."""
    try:
        return test()
    except Exception as exc:
        logger.error(
            "visibility test failed",
            extra={"slot": slot, "key": key, "error_type": type(exc).__name__},
        )
        return False


def grid(buttons: Iterable[Button], per_row: int = 2) -> tuple[tuple[Button, ...], ...]:
    items = list(buttons)
    return tuple(tuple(items[i : i + per_row]) for i in range(0, len(items), per_row))


def next_action_text(upcoming: PlantUpcoming | None) -> str:
    """'Water Tue 1 Dec (estimate)', from the Engine's Upcoming."""
    if upcoming is None or upcoming.next_on is None:
        return "Nothing planned"
    word = TASK_WORD[upcoming.next_kind] if upcoming.next_kind is not None else "Care"
    suffix = f" ({ESTIMATE_WORD})" if upcoming.is_estimate else ""
    return f"{word} {fmt_date(upcoming.next_on)}{suffix}"


def register_core(ext: BotExtensions, container: Container) -> None:
    """The core's own entries: the six screens and the three Home menu entries."""
    from plantnurse.bot.screens.home import HomeScreen
    from plantnurse.bot.screens.plant_card import PlantCardScreen
    from plantnurse.bot.screens.plants import PlantsScreen
    from plantnurse.bot.screens.rooms import RoomScreen, RoomsScreen
    from plantnurse.bot.screens.today import TodayScreen

    for screen in (
        HomeScreen(container),
        TodayScreen(container),
        PlantsScreen(container),
        PlantCardScreen(container),
        RoomsScreen(container),
        RoomScreen(container),
    ):
        ext.screens.add(screen)
    ext.home_menu.add(HomeMenuEntry(key="today", label="📅 Today", screen="today", order=10))
    ext.home_menu.add(HomeMenuEntry(key="plants", label="🪴 Plants", screen="plants", order=20))
    ext.home_menu.add(HomeMenuEntry(key="rooms", label="🏠 Rooms", screen="rooms", order=30))

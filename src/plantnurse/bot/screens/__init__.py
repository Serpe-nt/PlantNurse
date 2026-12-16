"""Core screens and their registration (bot-framework.md section 10).

Screens read through protocols and return a View; they record nothing, send nothing and make no AI call.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterable
from datetime import date
from typing import TYPE_CHECKING

from plantnurse.bot.screens.copy import COPY
from plantnurse.bot.ui.copy import COPY as UI
from plantnurse.bot.ui.copy import task_word
from plantnurse.domain.bot_framework import BotDeps, Button, HomeMenuEntry
from plantnurse.domain.engine import PlantUpcoming
from plantnurse.domain.enums import GrowingMedium, Language
from plantnurse.domain.services import Occurrence
from plantnurse.i18n import fmt_date, labelled_estimate

if TYPE_CHECKING:
    from plantnurse.container import Container
    from plantnurse.domain.bot_framework import BotExtensions

logger = logging.getLogger(__name__)


async def due_today(deps: BotDeps, today: date) -> list[Occurrence]:
    """What Today lists and Home counts: due items of plants still in the inventory (an archived plant's
    are left out), without an early decision item before its due day (care-rules.md 7.2)."""
    plants = {p.id for p in await deps.inventory.plants()}
    return [
        o for o in await deps.tasks.due_on(today) if o.plant_id in plants and o.on_today_list(today)
    ]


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


def next_action_text(
    upcoming: PlantUpcoming | None,
    lang: Language = Language.en,
    medium: GrowingMedium | None = None,
) -> str:
    """'Water Tue 1 Dec (estimate)', from the Engine's Upcoming."""
    if upcoming is None or upcoming.next_on is None:
        return COPY.t(lang, "next.nothing")
    word = (
        task_word(lang, upcoming.next_kind, medium)
        if upcoming.next_kind is not None
        else UI.t(lang, "word.care")
    )
    text = COPY.t(lang, "next.action", word=word, date=fmt_date(lang, upcoming.next_on))
    return labelled_estimate(lang, text) if upcoming.is_estimate else text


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

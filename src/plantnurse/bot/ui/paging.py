"""Paging for lists (bot-framework.md section 9.4)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Final

from plantnurse.bot.ui.constants import PER_PAGE as _PER_PAGE
from plantnurse.bot.ui.copy import COPY
from plantnurse.domain.bot_framework import Button
from plantnurse.domain.enums import Language

PER_PAGE: Final = _PER_PAGE


@dataclass(frozen=True)
class Page[T]:
    items: tuple[T, ...]
    page: int  # 0-based, clamped to [0, pages - 1]
    pages: int  # at least 1; an empty list is one empty page
    total: int


def paginate[T](items: Sequence[T], page: int, per_page: int = PER_PAGE) -> Page[T]:
    total = len(items)
    pages = max(1, -(-total // per_page))
    page = min(max(page, 0), pages - 1)
    return Page(tuple(items[page * per_page : (page + 1) * per_page]), page, pages, total)


def page_row(
    page: Page[Any], to_page: Callable[[int], str], lang: Language = Language.en
) -> tuple[Button, ...]:
    """Previous, the indicator ('2/5', a no-op) and Next; nothing when there is one page."""
    if page.pages == 1:
        return ()
    buttons: list[Button] = []
    if page.page > 0:
        buttons.append(
            Button(label=COPY.t(lang, "nav.previous"), callback_data=to_page(page.page - 1))
        )
    buttons.append(Button(label=f"{page.page + 1}/{page.pages}", callback_data="cnp"))
    if page.page < page.pages - 1:
        buttons.append(Button(label=COPY.t(lang, "nav.next"), callback_data=to_page(page.page + 1)))
    return tuple(buttons)

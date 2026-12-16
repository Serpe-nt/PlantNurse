"""Home: counts, checklist, menu and Open app."""

from __future__ import annotations

from collections import Counter
from functools import partial

from plantnurse.bot.registry import registry_of
from plantnurse.bot.screens import due_today, grid, soft_call
from plantnurse.bot.screens.copy import COPY
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.copy import COPY as UI
from plantnurse.bot.ui.copy import status_word
from plantnurse.bot.ui.labels import slot_label
from plantnurse.bot.ui.links import app_url
from plantnurse.bot.ui.theme import STATUS_MARK
from plantnurse.container import Container
from plantnurse.domain.bot_framework import (
    Button,
    NoParams,
    Screen,
    ScreenContext,
    View,
)
from plantnurse.domain.enums import PlantStatus


class HomeScreen(Screen[NoParams]):
    name = "home"
    code = "ch"
    params_model = NoParams

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        reg = registry_of(self._c)
        plants = await ctx.deps.inventory.plants()  # archived plants are left out
        due = await due_today(ctx.deps, ctx.today)  # the same list Today shows
        counts = Counter(p.status for p in plants)
        lang = ctx.lang
        lines = [COPY.t(lang, "home.title")]
        if plants:
            lines.append(
                COPY.t(lang, "home.status_joiner").join(
                    COPY.t(
                        lang,
                        "home.status",
                        mark=STATUS_MARK[s],
                        n=counts[s],
                        word=status_word(lang, s),
                    )
                    for s in (PlantStatus.healthy, PlantStatus.stressed, PlantStatus.critical)
                )
            )
        else:
            lines.append(COPY.t(lang, "home.no_plants"))
        lines.append(
            COPY.t(lang, "home.due", n=len(due)) if due else COPY.t(lang, "home.nothing_due")
        )
        for entry in reg.entries("home_checklist"):
            lines.extend(
                await soft_call("home_checklist", entry.key, partial(entry.lines, ctx), ())
            )
        buttons = [
            screen_button(reg, slot_label(lang, "home_menu", e.key, e.label), e.screen)
            for e in reg.entries("home_menu")
            if ctx.actor.is_admin or not e.admin_only
        ]
        rows = list(grid(buttons))
        url = app_url(ctx.deps.settings)
        if url is not None:
            rows.append((Button(label=UI.t(lang, "nav.open_app"), web_app=url),))
        return View(text="\n".join(lines), rows=tuple(rows), back=False)

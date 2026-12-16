"""Plants: the list with filters, eight per page."""

from __future__ import annotations

from plantnurse.bot.registry import registry_of
from plantnurse.bot.screens import grid, next_action_text
from plantnurse.bot.screens.copy import COPY
from plantnurse.bot.ui.callbacks import screen_button, screen_callback
from plantnurse.bot.ui.copy import status_word
from plantnurse.bot.ui.paging import page_row, paginate
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import STATUS_MARK
from plantnurse.container import Container
from plantnurse.domain.bot_framework import (
    Button,
    PlantParams,
    PlantsFilter,
    PlantsListParams,
    Screen,
    ScreenContext,
    View,
)
from plantnurse.domain.enums import Language
from plantnurse.domain.services import Plant

SCOPE_LABEL = {s: COPY.t(Language.en, f"plants.scope.{s.value}") for s in PlantsFilter}  # English


class PlantsScreen(Screen[PlantsListParams]):
    name = "plants"
    code = "cp"
    params_model = PlantsListParams

    def __init__(self, container: Container) -> None:
        self._c = container

    def _filters(self, scope: PlantsFilter, lang: Language) -> tuple[Button, ...]:
        reg = registry_of(self._c)
        return tuple(
            screen_button(
                reg,
                f"✓ {label}" if s is scope else label,
                "plants",
                PlantsListParams(scope=s),
            )
            for s in SCOPE_LABEL
            for label in (COPY.t(lang, f"plants.scope.{s.value}"),)
        )

    async def render(self, ctx: ScreenContext, params: PlantsListParams) -> View:
        reg = registry_of(self._c)
        inv = ctx.deps.inventory
        lang = ctx.lang
        if params.scope is PlantsFilter.room and params.room_id is None:
            rooms = await inv.rooms()
            lines = [
                COPY.t(lang, "plants.by_room_title"),
                COPY.t(lang, "plants.pick_room" if rooms else "plants.no_rooms"),
            ]
            picks = [
                screen_button(
                    reg, r.name, "plants", PlantsListParams(scope=PlantsFilter.room, room_id=r.id)
                )
                for r in rooms
            ]
            return View(
                text="\n".join(lines), rows=(self._filters(params.scope, lang), *grid(picks))
            )
        plants: tuple[Plant, ...] = await inv.plants(
            room_id=params.room_id if params.scope is PlantsFilter.room else None
        )
        title = COPY.t(lang, f"plants.scope.{params.scope.value}")
        if params.scope is PlantsFilter.room and params.room_id is not None:
            title = esc((await inv.room(params.room_id)).name)
        if params.scope is PlantsFilter.attention:
            order = {i.plant_id: i.rank for i in await ctx.deps.engine.attention()}
            plants = tuple(sorted((p for p in plants if p.id in order), key=lambda p: order[p.id]))
        upcoming = {u.plant_id: u for u in (await ctx.deps.engine.upcoming(ctx.today)).plants}
        page = paginate(plants, params.page)
        lines = [COPY.t(lang, "plants.title", title=title)]
        if not plants:
            lines.append(
                COPY.t(
                    lang,
                    "plants.empty_attention"
                    if params.scope is PlantsFilter.attention
                    else "plants.empty",
                )
            )
        rows: list[tuple[Button, ...]] = [self._filters(params.scope, lang)]
        for p in page.items:
            lines.append(
                COPY.t(
                    lang,
                    "plants.row",
                    mark=STATUS_MARK[p.status],
                    name=esc(p.nickname),
                    word=status_word(lang, p.status),
                    next=esc(next_action_text(upcoming.get(p.id), lang, p.medium)),
                )
            )
            rows.append(
                (
                    screen_button(
                        reg,
                        f"{STATUS_MARK[p.status]} {p.nickname}",
                        "plant_card",
                        PlantParams(plant_id=p.id),
                    ),
                )
            )
        scope, room_id = params.scope, params.room_id
        nav = page_row(
            page,
            lambda n: screen_callback(
                reg, "plants", PlantsListParams(scope=scope, room_id=room_id, page=n)
            ),
            lang,
        )
        if nav:
            rows.append(nav)
        return View(text="\n".join(lines), rows=tuple(rows))

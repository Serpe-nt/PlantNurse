"""Plants: the list with filters, eight per page."""

from __future__ import annotations

from plantnurse.bot.registry import registry_of
from plantnurse.bot.screens import grid, next_action_text
from plantnurse.bot.ui.callbacks import screen_button, screen_callback
from plantnurse.bot.ui.paging import page_row, paginate
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import STATUS_MARK, STATUS_WORD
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
from plantnurse.domain.services import Plant

SCOPE_LABEL = {
    PlantsFilter.all: "All",
    PlantsFilter.attention: "Needs attention",
    PlantsFilter.room: "By room",
}


class PlantsScreen(Screen[PlantsListParams]):
    name = "plants"
    code = "cp"
    params_model = PlantsListParams

    def __init__(self, container: Container) -> None:
        self._c = container

    def _filters(self, scope: PlantsFilter) -> tuple[Button, ...]:
        reg = registry_of(self._c)
        return tuple(
            screen_button(
                reg,
                f"✓ {label}" if s is scope else label,
                "plants",
                PlantsListParams(scope=s),
            )
            for s, label in SCOPE_LABEL.items()
        )

    async def render(self, ctx: ScreenContext, params: PlantsListParams) -> View:
        reg = registry_of(self._c)
        inv = ctx.deps.inventory
        if params.scope is PlantsFilter.room and params.room_id is None:
            rooms = await inv.rooms()
            lines = ["🪴 <b>Plants by room</b>", "Pick a room." if rooms else "No rooms yet."]
            picks = [
                screen_button(
                    reg, r.name, "plants", PlantsListParams(scope=PlantsFilter.room, room_id=r.id)
                )
                for r in rooms
            ]
            return View(text="\n".join(lines), rows=(self._filters(params.scope), *grid(picks)))
        plants: tuple[Plant, ...] = await inv.plants(
            room_id=params.room_id if params.scope is PlantsFilter.room else None
        )
        title = SCOPE_LABEL[params.scope]
        if params.scope is PlantsFilter.room and params.room_id is not None:
            title = esc((await inv.room(params.room_id)).name)
        if params.scope is PlantsFilter.attention:
            order = {i.plant_id: i.rank for i in await ctx.deps.engine.attention()}
            plants = tuple(sorted((p for p in plants if p.id in order), key=lambda p: order[p.id]))
        upcoming = {u.plant_id: u for u in (await ctx.deps.engine.upcoming(ctx.today)).plants}
        page = paginate(plants, params.page)
        lines = [f"🪴 <b>Plants</b> · {title}"]
        if not plants:
            lines.append(
                "Nothing needs attention."
                if params.scope is PlantsFilter.attention
                else "No plants here yet. Tap Add plant to start."
            )
        rows: list[tuple[Button, ...]] = [self._filters(params.scope)]
        for p in page.items:
            lines.append(
                f"{STATUS_MARK[p.status]} <b>{esc(p.nickname)}</b> · {STATUS_WORD[p.status]}"
                f"\n      {esc(next_action_text(upcoming.get(p.id)))}"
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
        )
        if nav:
            rows.append(nav)
        return View(text="\n".join(lines), rows=tuple(rows))

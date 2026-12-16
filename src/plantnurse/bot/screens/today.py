"""Today: what is due now, grouped by room, then Upcoming."""

from __future__ import annotations

from functools import partial
from typing import Annotated

from pydantic import Field

from plantnurse.bot.registry import registry_of
from plantnurse.bot.screens import due_today, next_action_text, soft_call, soft_visible
from plantnurse.bot.screens.copy import COPY
from plantnurse.bot.ui.callbacks import screen_button, screen_callback
from plantnurse.bot.ui.copy import no_room_word, task_word
from plantnurse.bot.ui.labels import slot_label
from plantnurse.bot.ui.paging import Page, page_row
from plantnurse.bot.ui.text import esc, rendered_length
from plantnurse.bot.ui.theme import TASK_MARK
from plantnurse.container import Container
from plantnurse.domain.bot_framework import (
    Button,
    PlantParams,
    Screen,
    ScreenContext,
    ScreenParams,
    View,
)
from plantnurse.domain.care_advisor import RoomPattern
from plantnurse.domain.enums import Language
from plantnurse.domain.ids import OccurrenceId, PlantId, RoomId
from plantnurse.domain.services import Occurrence, Plant
from plantnurse.i18n import fmt_date, labelled_estimate

MAX_DUE_BUTTONS = 30  # keyboard budget for due items (Telegram allows 100 buttons with the chrome)
TEXT_BUDGET = 3200  # UTF-16 units kept for the due list; Upcoming and the foot use the rest
UPCOMING_PLANTS = 8


class TodayParams(ScreenParams):
    page: Annotated[int, Field(ge=0, le=999)] = 0


class TodayScreen(Screen[TodayParams]):
    name = "today"
    code = "ct"
    params_model = TodayParams

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: TodayParams) -> View:
        reg = registry_of(self._c)
        deps = ctx.deps
        lang = ctx.lang
        no_room = no_room_word(lang)
        plants = {p.id: p for p in await deps.inventory.plants()}
        rooms = {r.id: r.name for r in await deps.inventory.rooms()}
        shown = tuple(await due_today(deps, ctx.today))
        notes: dict[OccurrenceId, list[str]] = {}
        for entry in reg.entries("today_annotations"):
            found: dict[OccurrenceId, str] = await soft_call(
                "today_annotations", entry.key, partial(entry.annotate, ctx, shown), {}
            )
            for oid, line in found.items():
                notes.setdefault(oid, []).append(line)

        def room_of(plant: Plant) -> RoomId | None:
            return plant.placement.room_id if plant.placement is not None else None

        groups: dict[RoomId | None, list[Occurrence]] = {}
        for o in shown:
            groups.setdefault(room_of(plants[o.plant_id]), []).append(o)
        # due_on has no contractual order: sort every room's tasks into a total one
        for items in groups.values():
            items.sort(
                key=lambda o: (
                    plants[o.plant_id].nickname.casefold(),
                    o.plant_id,
                    o.kind.value,
                    o.id,
                )
            )
        order = sorted(
            groups,
            key=lambda r: (
                r is None,
                rooms.get(r, "") if r is not None else "",
                r if r is not None else 0,
            ),
        )
        lines = [COPY.t(lang, "today.title", date=fmt_date(lang, ctx.today))]
        patterns: tuple[RoomPattern, ...] = await soft_call(
            "today", "room_patterns", partial(deps.care_advisor.room_patterns, None, lang=lang), ()
        )
        for p in patterns:  # shown, never sent: a pattern makes no message
            names = ", ".join(
                esc(plants[i].nickname)
                for i in sorted(p.plant_ids)
                if i in plants and plants[i].archived_at is None
            )
            if not names:  # no active plant to name: no "()" line
                continue
            lines.append(
                COPY.t(
                    lang,
                    "today.pattern",
                    room=esc(rooms.get(p.room_id, no_room)),
                    names=names,
                    text=esc(p.text),
                )
            )
        sheet = reg.single("task_sheet")
        sheet_screen = reg.screen(sheet) if sheet is not None else None
        if not shown:
            lines.append(COPY.t(lang, "today.nothing"))

        def room_header(room_id: RoomId | None) -> str:
            name = esc(rooms.get(room_id, no_room)) if room_id is not None else no_room
            return f"\n<b>{name}</b>"

        # pages fill in order; one ends at the button cap or the text budget, never inside an item
        pages: list[tuple[list[Occurrence], list[str]]] = [([], [])]
        for room_id in order:
            for o in groups[room_id]:
                plant = plants[o.plant_id]
                line = COPY.t(
                    lang,
                    "today.row",
                    mark=TASK_MARK[o.kind],
                    task=task_word(lang, o.kind, plant.medium),
                    name=esc(plant.nickname),
                )
                if o.latest_on < ctx.today:
                    # "з" takes the genitive: "з 28 листопада" (i18n.md section 2.4)
                    date_text = fmt_date(
                        lang, o.latest_on, "day" if lang is Language.en else "day_long"
                    )
                    line += COPY.t(lang, "today.overdue", date=date_text)
                line += "".join(f"\n    ↳ {esc(n)}" for n in notes.get(o.id, []))
                items, body = pages[-1]
                new_room = not items or room_of(plants[items[-1].plant_id]) != room_id
                added = [room_header(room_id), line] if new_room else [line]
                candidate = "\n".join([*(lines if len(pages) == 1 else lines[:1]), *body, *added])
                if items and (
                    len(items) >= MAX_DUE_BUTTONS or rendered_length(candidate) > TEXT_BUDGET
                ):
                    pages.append(([], []))
                    items, body = pages[-1]
                    added = [room_header(room_id), line]
                items.append(o)
                body.extend(added)
        page_no = min(max(params.page, 0), len(pages) - 1)
        if page_no:
            del lines[1:]  # later pages carry the title only
        lines.extend(pages[page_no][1])
        rows: list[tuple[Button, ...]] = []
        for o in pages[page_no][0]:
            plant = plants[o.plant_id]
            label = (
                f"{TASK_MARK[o.kind]} {task_word(lang, o.kind, plant.medium)} · {plant.nickname}"
            )
            if sheet is not None and sheet_screen is not None:
                opened = sheet_screen.params_model.model_validate({"occurrence_id": int(o.id)})
                rows.append((screen_button(reg, label, sheet, opened),))
            else:
                rows.append(
                    (screen_button(reg, label, "plant_card", PlantParams(plant_id=plant.id)),)
                )
        nav_row = page_row(
            Page((), page_no, len(pages), len(shown)),
            lambda n: screen_callback(reg, "today", TodayParams(page=n)),
            lang,
        )
        if nav_row:
            rows.append(nav_row)
        if not page_no:
            lines.extend(await self._upcoming(ctx, plants, {o.plant_id for o in shown}, lang))
        for action in reg.entries("today_actions"):
            if action.visible is not None and not soft_visible(
                "today_actions", action.key, partial(action.visible, ctx)
            ):
                continue
            if action.screen is not None:
                rows.append(
                    (
                        screen_button(
                            reg,
                            slot_label(lang, "today_actions", action.key, action.label),
                            action.screen,
                            intent=action.intent,
                        ),
                    )
                )
            elif action.callback is not None:
                rows.append(
                    (
                        Button(
                            label=slot_label(lang, "today_actions", action.key, action.label),
                            intent=action.intent,
                            callback_data=action.callback(),
                        ),
                    )
                )
        return View(text="\n".join(lines), rows=tuple(rows))

    @staticmethod
    async def _upcoming(
        ctx: ScreenContext, plants: dict[PlantId, Plant], due: set[PlantId], lang: Language
    ) -> list[str]:
        """Looking ahead: the first care day after today, and plants whose item is not in the due list."""
        up = await ctx.deps.engine.upcoming(ctx.today)
        lines = ["", COPY.t(lang, "today.upcoming")]
        day, n = None, 0
        for d in up.days:  # plants in the due list above are not counted again
            fresh = [p for p in d.plant_ids if p not in due]
            if d.is_care_day and d.day > ctx.today and fresh:
                day, n = d.day, len(fresh)
                break
        if day is None:
            lines.append(COPY.t(lang, "today.no_care_day"))
        else:
            lines.append(
                labelled_estimate(
                    lang,
                    COPY.t(
                        lang,
                        "today.next_care_day",
                        date=fmt_date(lang, day),
                        plants=COPY.n(lang, "plants.count", n),
                    ),
                )
            )
        planned = [p for p in up.plants if p.next_on is not None and p.plant_id not in due]
        for u in planned[:UPCOMING_PLANTS]:
            if u.plant_id in plants:
                lines.append(
                    f"• {esc(plants[u.plant_id].nickname)}: {esc(next_action_text(u, lang, plants[u.plant_id].medium))}"
                )
        if len(planned) > UPCOMING_PLANTS:
            lines.append(COPY.t(lang, "today.more", n=len(planned) - UPCOMING_PLANTS))
        return lines

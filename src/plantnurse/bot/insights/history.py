"""History (card action): the timeline image and the care history with readings; the admin can void an entry."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram import Router
from aiogram.types import CallbackQuery

from plantnurse.bot.insights.callbacks import VoidCb, VoidKind
from plantnurse.bot.insights.constants import (
    HISTORY_PER_PAGE,
    NOT_ALLOWED_LINE,
    VOID_ASK,
    VOID_DONE,
)
from plantnurse.bot.insights.images import render_photo
from plantnurse.bot.registry import registry_of
from plantnurse.bot.screens import soft_call
from plantnurse.bot.ui.callbacks import BackCallback, screen_button, screen_callback
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.paging import page_row, paginate
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import fmt_date, fmt_time
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    BotExtensions,
    Button,
    ButtonIntent,
    PagedPlantParams,
    PhotoRef,
    Screen,
    ScreenContext,
    ScreenParams,
    View,
)
from plantnurse.domain.enums import CareKind, CareOrigin, ReadingLevel
from plantnurse.domain.errors import NotFound, Refused
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import CareEntry, Reading, UndoTarget

CARE_WORD = {
    CareKind.water: "Watered",
    CareKind.feed: "Fed",
    CareKind.mist: "Misted",
    CareKind.rotate: "Rotated",
    CareKind.clean_leaves: "Cleaned the leaves",
    CareKind.repot: "Repotted",
    CareKind.pest_check: "Checked for pests",
    CareKind.pest_treatment: "Treated pests",
    CareKind.refill: "Refilled",
    CareKind.water_change: "Changed the water",
    CareKind.flush: "Flushed the pot",
    CareKind.humidity_care: "Raised the humidity",
    CareKind.isolate: "Kept apart",
    CareKind.set_traps: "Set traps",
}


class VoidParams(ScreenParams):
    kind: VoidKind = VoidKind.care
    entry_id: int = 0
    plant_id: PlantId = PlantId(0)


Entry = tuple[datetime, VoidKind, CareEntry | Reading]


async def entries_of(deps: BotDeps, plant_id: PlantId) -> list[Entry]:
    """Care entries and readings, newest first, voided ones included (they stay listed)."""
    care = await deps.care.entries(plant_id, include_voided=True)
    readings = await deps.care.readings(plant_id, include_voided=True)
    merged: list[Entry] = [(e.happened_at, VoidKind.care, e) for e in care]
    merged += [(r.happened_at, VoidKind.reading, r) for r in readings]
    # newest first; equal times fall back to kind and id so the order never depends on the sources
    return sorted(merged, key=lambda item: (item[0], item[1].value, int(item[2].id)), reverse=True)


async def entry_text(deps: BotDeps, plant_id: PlantId, item: Entry, zone: str) -> str:
    """One entry as a plain sentence: what, when, who observed or acted, and whether it was voided."""
    at, _kind, entry = item
    local = at.astimezone(ZoneInfo(zone))
    when = f"{fmt_date(local.date())} {fmt_time(at, zone)}"
    who = (await deps.users.member(entry.member_id)).display_name
    if isinstance(entry, Reading):
        wording = await soft_call(
            "history",
            "wording",
            lambda: deps.care_advisor.check_wording(plant_id),
            None,
        )
        label = _level_word(entry.level)
        if wording is not None:
            label = next((a.label for a in wording.answers if a.level is entry.level), label)
        what = f"Soil check: {label}"
    else:
        what = CARE_WORD[entry.kind]
        if entry.origin is CareOrigin.intake:
            what += " (reported when the plant was added, approximate)"
        elif entry.approximate:
            what += " (approximate)"
    recorded = ""
    if entry.recorded_by != entry.member_id:
        recorded = f", recorded by {(await deps.users.member(entry.recorded_by)).display_name}"
    voided = " · voided" if entry.voided_at is not None else ""
    return f"{what} · {when} · by {who}{recorded}{voided}"


def _level_word(level: ReadingLevel) -> str:
    return str(level.value).replace("_", " ")


class HistoryScreen(Screen[PagedPlantParams]):
    name = "history"
    code = "iy"
    params_model = PagedPlantParams

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: PagedPlantParams) -> View:
        reg = registry_of(self._c)
        deps = ctx.deps
        plant = await deps.inventory.plant(params.plant_id)
        zone = await deps.household.time_zone()
        shown = paginate(await entries_of(deps, plant.id), params.page, HISTORY_PER_PAGE)
        lines = [f"🕘 <b>History · {esc(plant.nickname)}</b>"]
        rows: list[tuple[Button, ...]] = []
        for item in shown.items:
            text = await entry_text(deps, plant.id, item, zone)
            lines.append(f"• {esc(text)}")
            _, kind, entry = item
            if ctx.actor.is_admin and entry.voided_at is None:
                rows.append(
                    (
                        screen_button(
                            reg,
                            f"🗑 Void: {text.split(' · ')[0][:28]}",
                            "history_void",
                            VoidParams(
                                kind=kind,
                                entry_id=int(entry.id),
                                plant_id=plant.id,
                            ),
                            intent=ButtonIntent.destructive,
                        ),
                    )
                )
        if not shown.items:
            lines.append("Nothing has been recorded yet.")
        paging = page_row(
            shown,
            lambda n: screen_callback(reg, "history", PagedPlantParams(plant_id=plant.id, page=n)),
        )
        if paging:
            rows.append(paging)
        photo = await soft_call("history", "timeline", lambda: self._timeline(ctx, plant.id), None)
        return View(text="\n".join(lines), photo=photo, rows=tuple(rows))

    @staticmethod
    async def _timeline(ctx: ScreenContext, plant_id: PlantId) -> PhotoRef:
        return render_photo(ctx.deps, await ctx.deps.render.health_timeline(plant_id))


class VoidScreen(Screen[VoidParams]):
    name = "history_void"
    code = "iv"
    params_model = VoidParams
    admin_only = True

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: VoidParams) -> View:
        deps = ctx.deps
        zone = await deps.household.time_zone()
        found = next(
            (
                i
                for i in await entries_of(deps, params.plant_id)
                if i[1] is params.kind and int(i[2].id) == params.entry_id
            ),
            None,
        )
        if found is None:
            raise NotFound("entry", params.entry_id)
        text = await entry_text(deps, params.plant_id, found, zone)
        lines = ["🗑 <b>Void this entry?</b>", esc(text)]
        if found[2].voided_at is not None:
            return View(text="\n".join([*lines, "It is already voided."]))
        lines.append(esc(VOID_ASK))
        void = Button(
            label="🗑 Void entry",
            intent=ButtonIntent.destructive,
            callback_data=VoidCb(
                kind=params.kind,
                entry_id=params.entry_id,
                plant_id=params.plant_id,
                ok=True,
            ).pack(),
        )
        keep = Button(label="Keep it", callback_data=BackCallback().pack())
        return View(text="\n".join(lines), rows=((void,), (keep,)))


def build_router() -> Router:
    router = Router(name="insights_history")

    @router.callback_query(VoidCb.filter())
    async def on_void(
        query: CallbackQuery, callback_data: VoidCb, actor: Actor, deps: BotDeps, nav: Navigator
    ) -> None:
        if not actor.is_admin or not callback_data.ok:  # a button this member never saw
            await nav.refresh(notice=NOT_ALLOWED_LINE)
            return
        target = UndoTarget(kind=callback_data.kind.value, id=callback_data.entry_id)
        try:
            result = await deps.care.void(actor, target)
        except Refused:
            await nav.back(notice="That entry cannot be voided.")
            return
        await nav.back(notice=VOID_DONE if result.undone else "It was already voided.")

    return router


def register(ext: BotExtensions) -> None:
    ext.screens.add(HistoryScreen(ext.container))
    ext.screens.add(VoidScreen(ext.container))
    ext.callbacks.add(VoidCb)
    ext.routers.add(build_router())

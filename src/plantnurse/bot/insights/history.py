"""History (card action): the timeline image and the care history with readings; the admin can void an entry."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram import Router
from aiogram.types import CallbackQuery

from plantnurse.bot.insights.callbacks import VoidCb, VoidKind
from plantnurse.bot.insights.constants import BUTTON_LABEL_CHARS, HISTORY_PER_PAGE
from plantnurse.bot.insights.copy import COPY
from plantnurse.bot.insights.images import render_photo
from plantnurse.bot.registry import registry_of
from plantnurse.bot.screens import soft_call
from plantnurse.bot.ui.callbacks import BackCallback, screen_button, screen_callback
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.paging import page_row, paginate
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import fmt_time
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
from plantnurse.domain.enums import CareKind, CareOrigin, CheckKind, Language, ReadingLevel
from plantnurse.domain.errors import NotFound, Refused
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import CareEntry, Reading, UndoTarget
from plantnurse.i18n import fmt_date

CARE_WORD = {k: COPY.t(Language.en, f"care.{k.value}") for k in CareKind}  # English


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


async def entry_text(
    deps: BotDeps, plant_id: PlantId, item: Entry, zone: str, lang: Language = Language.en
) -> str:
    """One entry as a plain sentence: what, when, who observed or acted, and whether it was voided."""
    return (await entry_parts(deps, plant_id, item, zone, lang))[1]


async def entry_parts(
    deps: BotDeps, plant_id: PlantId, item: Entry, zone: str, lang: Language = Language.en
) -> tuple[str, str]:
    """(what, the whole sentence) of one entry."""
    what, _name, text = await _entry_bits(deps, plant_id, item, zone, lang)
    return what, text


def _short(text: str, limit: int) -> str:
    """Cut at a word boundary with an ellipsis; a short text is kept whole."""
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",:;") + "…"


async def _entry_bits(
    deps: BotDeps, plant_id: PlantId, item: Entry, zone: str, lang: Language
) -> tuple[str, str, str]:
    """(what, a button name that tells entries apart: kind, reading and when, the whole sentence)."""
    at, _kind, entry = item
    local = at.astimezone(ZoneInfo(zone))
    when = COPY.t(lang, "history.when", date=fmt_date(lang, local.date()), time=fmt_time(at, zone))
    who = (await deps.users.member(entry.member_id)).display_name
    if isinstance(entry, Reading):
        wording = await soft_call(
            "history",
            "wording",
            lambda: deps.care_advisor.check_wording(plant_id, lang=lang),
            None,
        )
        label = _level_word(entry.level, lang)
        if wording is not None:
            label = next((a.label for a in wording.answers if a.level is entry.level), label)
        what = COPY.t(lang, _CHECK_KEY.get(entry.check_kind, "history.soil"), label=label)
        kind_word = COPY.t(lang, _SHORT_KEY.get(entry.check_kind, "void.kind.soil"))
        name = f"{kind_word}: {_short(label, BUTTON_LABEL_CHARS)}"
    else:
        what = COPY.t(lang, f"care.{entry.kind.value}")
        name = what
        if entry.origin is CareOrigin.intake:
            what += COPY.t(lang, "history.intake")
        elif entry.approximate:
            what += COPY.t(lang, "history.approx")
    recorded = ""
    if entry.recorded_by != entry.member_id:
        recorder = (await deps.users.member(entry.recorded_by)).display_name
        recorded = COPY.t(lang, "history.recorded", name=recorder)
    voided = COPY.t(lang, "history.voided") if entry.voided_at is not None else ""
    text = COPY.t(
        lang, "history.entry", what=what, when=when, who=who, recorded=recorded, voided=voided
    )
    return what, f"{name} · {when}", text


_SHORT_KEY = {CheckKind.bark_weight: "void.kind.bark", CheckKind.reservoir: "void.kind.reservoir"}
_CHECK_KEY = {  # the other check kinds are soil checks
    CheckKind.bark_weight: "history.bark",
    CheckKind.reservoir: "history.reservoir",
}


def _level_word(level: ReadingLevel, lang: Language = Language.en) -> str:
    return COPY.t(lang, f"level.{level.value}")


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
        lang = ctx.lang
        lines = [COPY.t(lang, "history.title", name=esc(plant.nickname))]
        rows: list[tuple[Button, ...]] = []
        for item in shown.items:
            _what, name, text = await _entry_bits(deps, plant.id, item, zone, lang)
            lines.append(f"• {esc(text)}")
            _, kind, entry = item
            if ctx.actor.is_admin and entry.voided_at is None:
                rows.append(
                    (
                        screen_button(
                            reg,
                            COPY.t(lang, "void.row", what=name),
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
            lines.append(COPY.t(lang, "history.empty"))
        paging = page_row(
            shown,
            lambda n: screen_callback(reg, "history", PagedPlantParams(plant_id=plant.id, page=n)),
            lang,
        )
        if paging:
            rows.append(paging)
        photo = await soft_call("history", "timeline", lambda: self._timeline(ctx, plant.id), None)
        return View(text="\n".join(lines), photo=photo, rows=tuple(rows))

    @staticmethod
    async def _timeline(ctx: ScreenContext, plant_id: PlantId) -> PhotoRef:
        return render_photo(
            ctx.deps, await ctx.deps.render.health_timeline(plant_id, lang=ctx.lang)
        )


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
        lang = ctx.lang
        text = await entry_text(deps, params.plant_id, found, zone, lang)
        lines = [COPY.t(lang, "void.title"), esc(text)]
        if found[2].voided_at is not None:
            return View(text="\n".join([*lines, COPY.t(lang, "void.already_line")]))
        lines.append(esc(COPY.t(lang, "void.ask")))
        void = Button(
            label=COPY.t(lang, "void.button"),
            intent=ButtonIntent.destructive,
            callback_data=VoidCb(
                kind=params.kind,
                entry_id=params.entry_id,
                plant_id=params.plant_id,
                ok=True,
            ).pack(),
        )
        keep = Button(label=COPY.t(lang, "void.keep"), callback_data=BackCallback().pack())
        return View(text="\n".join(lines), rows=((void,), (keep,)))


def build_router() -> Router:
    router = Router(name="insights_history")

    @router.callback_query(VoidCb.filter())
    async def on_void(
        query: CallbackQuery,
        callback_data: VoidCb,
        actor: Actor,
        deps: BotDeps,
        nav: Navigator,
        ctx: ScreenContext,
    ) -> None:
        lang = ctx.lang
        if not actor.is_admin or not callback_data.ok:  # a button this member never saw
            await nav.refresh(notice=COPY.t(lang, "line.not_allowed"))
            return
        target = UndoTarget(kind=callback_data.kind.value, id=callback_data.entry_id)
        try:
            result = await deps.care.void(actor, target)
        except Refused:
            await nav.back(notice=COPY.t(lang, "void.cannot"))
            return
        await nav.back(notice=COPY.t(lang, "void.done" if result.undone else "void.already"))

    return router


def register(ext: BotExtensions) -> None:
    ext.screens.add(HistoryScreen(ext.container))
    ext.screens.add(VoidScreen(ext.container))
    ext.callbacks.add(VoidCb)
    ext.routers.add(build_router())

"""Settings (admin), laid out as sections so other packages can add theirs (the settings_sections slot).

City, Times, Care days, Quiet-week note, Pl@ntNet and Members are this package's sections. Which times fit
together is the Household service's rule: a refusal comes back as a reason code, shown in plain words.
"""

from __future__ import annotations

import logging
import re
from datetime import time
from enum import StrEnum
from functools import partial
from typing import Annotated, Final

from aiogram import F, Router
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from pydantic import Field

from plantnurse.bot.flows.copy import COPY
from plantnurse.bot.flows.language import language_line
from plantnurse.bot.flows.setup_city import CityClear, CityEnter
from plantnurse.bot.flows.setup_common import (
    SetupFlow,
    StaleSetupGuard,
    cancel_button,
    read_flow,
    require_admin,
)
from plantnurse.bot.registry import registry_of
from plantnurse.bot.screens import grid, soft_visible
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.copy import line as copy_line
from plantnurse.bot.ui.copy import on_off
from plantnurse.bot.ui.labels import slot_label
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.text import esc
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    BotExtensions,
    Button,
    ButtonIntent,
    HomeMenuEntry,
    NoParams,
    Screen,
    ScreenContext,
    ScreenParams,
    SettingsSection,
    View,
)
from plantnurse.domain.enums import Language
from plantnurse.domain.errors import Refused
from plantnurse.domain.services import HouseholdSettings, Location, SettingsUpdate

logger = logging.getLogger(__name__)

FROST_LINE: Final = COPY.t(Language.en, "set.frost")  # English; screens draw the lines per reader
PLANTNET_LINE: Final = COPY.t(Language.en, "set.plantnet")
QUIET_WEEK_LINE: Final = COPY.t(Language.en, "set.quiet_week")
CARE_DAYS_LINE: Final = COPY.t(Language.en, "set.care_days")
TIME_TEXT: Final = re.compile(r"^\s*(\d{1,2})[:.](\d{2})\s*$")
BAD_TIME_NOTICE: Final = COPY.t(Language.en, "set.bad_time")
HOURS_PER_ROW: Final = 6  # four rows of six cover the day


class TimeKey(StrEnum):
    care_round = "care_round"
    evening = "evening"
    quiet_start = "quiet_start"
    quiet_end = "quiet_end"
    cutoff = "cutoff"


QUIET_KEYS: Final = (TimeKey.quiet_start, TimeKey.quiet_end)  # the two rows that say "off" together

# The Household setting each time key edits.
TIME_FIELD: Final = {
    TimeKey.care_round: "care_round_time",
    TimeKey.evening: "evening_reminder_time",
    TimeKey.quiet_start: "quiet_hours_start",
    TimeKey.quiet_end: "quiet_hours_end",
    TimeKey.cutoff: "routine_cutoff_time",
}
TIME_LABEL: Final = {k: COPY.t(Language.en, f"set.time.{k.value}") for k in TimeKey}  # English
TIME_HELP: Final = {k: COPY.t(Language.en, f"set.help.{k.value}") for k in TimeKey}  # English
# Household.update_settings refusal codes that have their own words (the rest say the default).
REFUSAL_CODES: Final = (
    "care_round_in_quiet_hours",
    "care_round_after_cutoff",
    "reminder_in_quiet_hours",
    "reminder_after_cutoff",
    "cutoff_in_quiet_hours",
    "evaluation_not_before_care_round",
)


class Weekday(StrEnum):
    mon = "mon"
    tue = "tue"
    wed = "wed"
    thu = "thu"
    fri = "fri"
    sat = "sat"
    sun = "sun"


ISO_DAY: Final = {d: i for i, d in enumerate(Weekday, start=1)}  # ISO weekday numbers, Monday = 1


class Toggle(StrEnum):
    quiet_week = "quiet_week"
    plantnet = "plantnet"


class TimeParams(ScreenParams):
    key: TimeKey = TimeKey.care_round


class TimeSet(CallbackData, prefix="fth"):
    key: TimeKey
    hhmm: Annotated[str, Field(max_length=4)]


class TimeType(CallbackData, prefix="ftt"):
    """Wait for a time typed as HH:MM."""

    key: TimeKey


class DaySet(CallbackData, prefix="fdt"):
    day: Weekday
    on: bool


class SwitchSet(CallbackData, prefix="fsw"):
    which: Toggle
    on: bool


def hhmm(t: time) -> str:
    return f"{t:%H:%M}"


def current(s: HouseholdSettings, key: TimeKey) -> time:
    value: time = getattr(s, TIME_FIELD[key])
    return value


def refusal_text(
    code: str, s: HouseholdSettings, key: TimeKey, value: time, lang: Language = Language.en
) -> str:
    """Why the change was refused, with the values as they would have been, and what was kept."""
    after = s.model_copy(update={TIME_FIELD[key]: value})
    reason = COPY.t(
        lang, f"set.refusal.{code}" if code in REFUSAL_CODES else "set.refusal.default"
    ).format(
        care=hhmm(after.care_round_time),
        evening=hhmm(after.evening_reminder_time),
        start=hhmm(after.quiet_hours_start),
        end=hhmm(after.quiet_hours_end),
        cutoff=hhmm(after.routine_cutoff_time),
        check=hhmm(after.evaluation_time),
    )
    return COPY.t(lang, "set.refusal.kept", reason=reason, kept=hhmm(current(s, key)))


def city_line(location: Location | None, lang: Language = Language.en) -> str:
    if location is None:
        return COPY.t(lang, "set.city_not_set")
    parts = [location.city, location.region, location.country]
    return esc(", ".join(dict.fromkeys(p for p in parts if p)))


def shown(ctx: ScreenContext, entry: SettingsSection) -> bool:
    if entry.admin_only and not ctx.actor.is_admin:
        return False
    visible = entry.visible
    return visible is None or soft_visible("settings_sections", entry.key, partial(visible, ctx))


def quiet_off(s: HouseholdSettings) -> bool:
    """Start equal to end means no quiet hours (nudges.md section 2)."""
    return s.quiet_hours_start == s.quiet_hours_end


class SettingsScreen(Screen[NoParams]):
    name = "settings"
    code = "fs"
    params_model = NoParams
    admin_only = True

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        reg = registry_of(self._c)
        lang = ctx.lang
        s = await ctx.deps.household.settings()
        lines = [
            COPY.t(lang, "set.title"),
            COPY.t(lang, "set.city", city=city_line(await ctx.deps.household.location(), lang)),
            COPY.t(
                lang,
                "set.care_line",
                care=hhmm(s.care_round_time),
                evening=hhmm(s.evening_reminder_time),
            ),
            COPY.t(
                lang,
                "set.quiet_off" if quiet_off(s) else "set.quiet_line",
                start=hhmm(s.quiet_hours_start),
                end=hhmm(s.quiet_hours_end),
                cutoff=hhmm(s.routine_cutoff_time),
            ),
        ]
        buttons = [
            screen_button(reg, slot_label(lang, "settings_sections", e.key, e.label), e.screen)
            for e in reg.entries("settings_sections")
            if shown(ctx, e)
        ]
        lines.append(language_line(lang))
        language = screen_button(reg, COPY.t(lang, "lang.button"), "language")
        return View(text="\n".join(lines), rows=(*grid(buttons), (language,)))


class CitySettingsScreen(Screen[NoParams]):
    name = "settings_city"
    code = "fsc"
    params_model = NoParams
    admin_only = True

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        lang = ctx.lang
        location = await ctx.deps.household.location()
        text = COPY.t(lang, "set.city_title", city=city_line(location, lang))
        if location is None:
            text += "\n" + COPY.t(lang, "set.city_none")
        rows = [
            (
                Button(
                    label=COPY.t(lang, "set.change_city"),
                    intent=ButtonIntent.main,
                    callback_data=CityEnter().pack(),
                ),
            )
        ]
        if location is not None:
            rows.append(
                (Button(label=COPY.t(lang, "set.no_city"), callback_data=CityClear().pack()),)
            )
        return View(text=text, rows=tuple(rows))


class TimesScreen(Screen[NoParams]):
    name = "settings_times"
    code = "fst"
    params_model = NoParams
    admin_only = True

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        reg = registry_of(self._c)
        lang = ctx.lang
        s = await ctx.deps.household.settings()
        rows = tuple(
            (
                screen_button(
                    reg,
                    f"{COPY.t(lang, f'set.time.{k.value}')} · {hhmm(current(s, k))}"
                    + (f" · {on_off(lang, False)}" if k in QUIET_KEYS and quiet_off(s) else ""),
                    "settings_time",
                    TimeParams(key=k),
                ),
            )
            for k in TimeKey
        )
        return View(
            text=COPY.t(lang, "set.times_title", frost=COPY.t(lang, "set.frost")), rows=rows
        )


class TimeScreen(Screen[TimeParams]):
    name = "settings_time"
    code = "fsi"
    params_model = TimeParams
    admin_only = True

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: TimeParams) -> View:
        lang = ctx.lang
        s = await ctx.deps.household.settings()
        key = params.key
        now = hhmm(current(s, key))
        head = COPY.t(
            lang,
            "set.time_head",
            label=COPY.t(lang, f"set.time.{key.value}"),
            now=now,
            help=COPY.t(lang, f"set.help.{key.value}"),
        )
        state, data = await read_flow(self._c, ctx.chat_id)
        if state == SetupFlow.time_text.state and data.get("time_key") == key.value:
            return View(
                text=COPY.t(lang, "set.time_type", head=head),
                rows=((cancel_button(lang),),),
                back=False,
            )
        hours = [
            Button(
                label=f"{'✅ ' if now == f'{h:02d}:00' else ''}{h:02d}:00",
                callback_data=TimeSet(key=key, hhmm=f"{h:02d}00").pack(),
            )
            for h in range(24)
        ]
        rows = [tuple(hours[i : i + HOURS_PER_ROW]) for i in range(0, 24, HOURS_PER_ROW)]
        typed = Button(
            label=COPY.t(lang, "set.time_type_button"), callback_data=TimeType(key=key).pack()
        )
        return View(
            text=COPY.t(lang, "set.time_pick", head=head),
            rows=(*rows, (typed,), (cancel_button(lang),)),
            back=False,
        )


class CareDaysScreen(Screen[NoParams]):
    name = "settings_days"
    code = "fsd"
    params_model = NoParams
    admin_only = True

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        lang = ctx.lang
        chosen = set((await ctx.deps.household.settings()).preferred_care_days)
        names = [COPY.t(lang, f"day.{d.value}") for d in Weekday if ISO_DAY[d] in chosen]
        text = COPY.t(
            lang,
            "set.days_title",
            days=", ".join(names) or COPY.t(lang, "set.any_day"),
            line=COPY.t(lang, "set.care_days"),
        )
        buttons = [
            Button(
                label=f"{'✅ ' if ISO_DAY[d] in chosen else ''}{COPY.t(lang, f'day.{d.value}')}",
                callback_data=DaySet(day=d, on=ISO_DAY[d] not in chosen).pack(),
            )
            for d in Weekday
        ]
        return View(text=text, rows=(tuple(buttons[:4]), tuple(buttons[4:])))


def _switch_view(lang: Language, title: str, line: str, which: Toggle, on: bool) -> View:
    text = COPY.t(lang, "set.switch", title=title, state=on_off(lang, on), line=line)
    button = Button(
        label=COPY.t(lang, "set.turn_off" if on else "set.turn_on"),
        intent=ButtonIntent.neutral if on else ButtonIntent.main,
        callback_data=SwitchSet(which=which, on=not on).pack(),
    )
    return View(text=text, rows=((button,),))


class QuietWeekScreen(Screen[NoParams]):
    name = "settings_quiet"
    code = "fsq"
    params_model = NoParams
    admin_only = True

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        on = (await ctx.deps.household.settings()).quiet_week_note_on
        return _switch_view(
            ctx.lang,
            COPY.t(ctx.lang, "set.quiet_title"),
            COPY.t(ctx.lang, "set.quiet_week"),
            Toggle.quiet_week,
            on,
        )


class PlantnetScreen(Screen[NoParams]):
    name = "settings_plantnet"
    code = "fsp"
    params_model = NoParams
    admin_only = True

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        on = (await ctx.deps.household.settings()).plantnet_on
        return _switch_view(
            ctx.lang,
            COPY.t(ctx.lang, "set.plantnet_title"),
            COPY.t(ctx.lang, "set.plantnet"),
            Toggle.plantnet,
            on,
        )


def _has_plantnet_key(ctx: ScreenContext) -> bool:
    return ctx.deps.settings.has_plantnet_key


def register(ext: BotExtensions) -> None:
    router = Router(name="flows_settings")
    router.message.outer_middleware(StaleSetupGuard())
    container = ext.container

    async def apply_time(
        nav: Navigator, actor: Actor, deps: BotDeps, key: TimeKey, value: time, lang: Language
    ) -> bool:
        """Save one time; a refusal redraws with its reason and the old value stays."""
        before = await deps.household.settings()
        update = SettingsUpdate.model_validate({TIME_FIELD[key]: value})
        try:
            await deps.household.update_settings(actor, update)
        except Refused as exc:
            await nav.refresh(notice=refusal_text(exc.code, before, key, value, lang))
            return False
        await nav.back(
            notice=COPY.t(
                lang,
                "set.time_now",
                label=COPY.t(lang, f"set.time.{key.value}"),
                time=hhmm(value),
            )
        )
        return True

    @router.callback_query(TimeSet.filter())
    async def on_time(
        query: CallbackQuery,
        callback_data: TimeSet,
        nav: Navigator,
        actor: Actor,
        deps: BotDeps,
        ctx: ScreenContext,
    ) -> None:
        raw = callback_data.hhmm
        try:
            value = time(int(raw[:2]), int(raw[2:]))
        except ValueError:
            await nav.refresh(notice=COPY.t(ctx.lang, "set.bad_time"))
            return
        await apply_time(nav, actor, deps, callback_data.key, value, ctx.lang)

    @router.callback_query(TimeType.filter())
    async def on_type(
        query: CallbackQuery,
        callback_data: TimeType,
        state: FSMContext,
        nav: Navigator,
        actor: Actor,
    ) -> None:
        require_admin(actor, "settings_time")  # before any flow state is set
        await state.set_state(SetupFlow.time_text)
        await state.update_data(time_key=callback_data.key.value)
        await nav.refresh()

    @router.message(SetupFlow.time_text, F.text)
    async def on_time_text(
        message: Message,
        state: FSMContext,
        nav: Navigator,
        actor: Actor,
        deps: BotDeps,
        ctx: ScreenContext,
    ) -> None:
        match = TIME_TEXT.match(message.text or "")
        key = (await state.get_data()).get("time_key")
        shown = await nav.current()  # the time on screen wins over a key left by an earlier screen
        if shown is not None and isinstance(shown.params, TimeParams):
            key = shown.params.key.value
        try:
            if match is None or not isinstance(key, str) or key not in TimeKey.__members__:
                raise ValueError
            value = time(int(match[1]), int(match[2]))
        except ValueError:
            await nav.refresh(notice=COPY.t(ctx.lang, "set.bad_time"))  # still waiting
            return
        if await apply_time(nav, actor, deps, TimeKey(key), value, ctx.lang):
            await state.clear()

    @router.callback_query(DaySet.filter())
    async def on_day(
        query: CallbackQuery, callback_data: DaySet, nav: Navigator, actor: Actor, deps: BotDeps
    ) -> None:
        days = set((await deps.household.settings()).preferred_care_days)
        days = (
            days | {ISO_DAY[callback_data.day]}
            if callback_data.on
            else days - {ISO_DAY[callback_data.day]}
        )
        await deps.household.update_settings(
            actor, SettingsUpdate(preferred_care_days=tuple(sorted(days)))
        )
        await nav.refresh()

    @router.callback_query(SwitchSet.filter())
    async def on_switch(
        query: CallbackQuery,
        callback_data: SwitchSet,
        nav: Navigator,
        actor: Actor,
        deps: BotDeps,
        ctx: ScreenContext,
    ) -> None:
        if callback_data.which is Toggle.quiet_week:
            update = SettingsUpdate(quiet_week_note_on=callback_data.on)
        elif deps.settings.has_plantnet_key:
            update = SettingsUpdate(plantnet_on=callback_data.on)
        else:  # without a key the switch does not exist
            await nav.refresh(notice=copy_line(ctx.lang, "unavailable"))
            return
        await deps.household.update_settings(actor, update)
        await nav.refresh()

    ext.routers.add(router)
    for factory in (TimeSet, TimeType, DaySet, SwitchSet):
        ext.callbacks.add(factory)
    for screen in (
        SettingsScreen(container),
        CitySettingsScreen(),
        TimesScreen(container),
        TimeScreen(container),
        CareDaysScreen(),
        QuietWeekScreen(),
        PlantnetScreen(),
    ):
        ext.screens.add(screen)
    ext.home_menu.add(
        HomeMenuEntry(
            key="settings", label="⚙️ Settings", screen="settings", order=80, admin_only=True
        )
    )
    sections = (
        ("city", "📍 City", "settings_city", None),
        ("times", "🕗 Times", "settings_times", None),
        ("care_days", "📆 Care days", "settings_days", None),
        ("quiet_week", "🌙 Quiet-week note", "settings_quiet", None),
        ("plantnet", "🌿 Pl@ntNet", "settings_plantnet", _has_plantnet_key),
        ("members", "👥 Members", "members", None),
    )
    for order, (key, label, screen_name, visible) in enumerate(sections, start=1):
        ext.settings_sections.add(
            SettingsSection(
                key=key, label=label, order=order * 10, screen=screen_name, visible=visible
            )
        )

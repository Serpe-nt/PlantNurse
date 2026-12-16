"""Stats (admin): what the AI features cost and how the care days went. Every figure comes from a query."""

from __future__ import annotations

import re
from datetime import date
from enum import StrEnum

from plantnurse.bot.insights.constants import STATS_WEEKS
from plantnurse.bot.insights.copy import COPY
from plantnurse.bot.registry import registry_of
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.copy import COPY as COPY_UI
from plantnurse.bot.ui.text import esc
from plantnurse.container import Container
from plantnurse.domain.ai import MonthRef
from plantnurse.domain.bot_framework import (
    BotExtensions,
    ButtonIntent,
    HomeMenuEntry,
    Screen,
    ScreenContext,
    ScreenParams,
    View,
)
from plantnurse.domain.enums import Language
from plantnurse.i18n import fmt_date, fmt_number

_KNOWN = COPY.keys()
COST_TOP_PLANTS = 5  # plants listed by cost
BAR = "█"  # one care day in the weekly chart


class Period(StrEnum):
    this = "this"
    last = "last"


class StatsParams(ScreenParams):
    period: Period = Period.this


def dollars(micros: int, lang: Language = Language.en) -> str:
    return f"${fmt_number(lang, micros / 1_000_000, 2)}"


def percent(ratio: float, lang: Language = Language.en) -> str:
    return f"{fmt_number(lang, ratio * 100, 1)}%"


def count(n: int, lang: Language = Language.en) -> str:
    """A whole number with a thousands separator: a comma in English, a no-break space in Ukrainian."""
    sep = "," if lang is Language.en else chr(0xA0)
    return re.sub(r"(?<=\d)(?=(\d{3})+$)", sep, str(n))


def words(code: object, lang: Language = Language.en, kind: str = "") -> str:
    """A route or router stage in words; a code this screen has no words for is shown as its own name."""
    key = f"{kind}.{code}"
    if kind and key in _KNOWN:
        return COPY.t(lang, key)
    return str(code).replace("_", " ")


def month_ref(today: date, period: Period, zone: str) -> MonthRef:
    year, month = today.year, today.month
    if period is Period.last:
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    return MonthRef(year=year, month=month, time_zone=zone)


class StatsScreen(Screen[StatsParams]):
    name = "stats"
    code = "is"
    params_model = StatsParams
    admin_only = True

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: StatsParams) -> View:
        reg = registry_of(self._c)
        deps = ctx.deps
        ledger = deps.ledger
        zone = await deps.household.time_zone()
        month = month_ref(ctx.today, params.period, zone)
        lang = ctx.lang
        title = fmt_date(lang, date(month.year, month.month, 1), "month")
        (total,) = await ledger.monthly_totals(month, month)
        t = total.totals
        lines = [
            COPY.t(lang, "stats.title", title=esc(title)),
            COPY.t(
                lang,
                "stats.cost",
                cost=dollars(t.cost_micros, lang),
                calls=COPY.n(lang, "calls", t.calls),
            ),
            COPY.t(
                lang,
                "stats.tokens",
                i=count(t.input_tokens, lang),
                o=count(t.output_tokens, lang),
                c=count(t.cache_read_tokens, lang),
            ),
        ]
        if t.cost_unknown_calls:
            lines.append(COPY.n(lang, "calls_unknown", t.cost_unknown_calls))
        spend = await ledger.spend_by_route_model(month)
        lines += ["", COPY.t(lang, "stats.spend")]
        lines += [
            COPY.t(
                lang,
                "stats.route_row",
                route=esc(words(s.route, lang, "route")),
                model=esc(s.served_model),
                cost=dollars(s.totals.cost_micros, lang),
            )
            for s in spend
        ] or [COPY.t(lang, "stats.nothing")]
        reads = await ledger.cache_reads(month)
        lines += ["", COPY.t(lang, "stats.cache")]
        lines += [
            COPY.t(
                lang,
                "stats.cache_row",
                route=esc(words(r.route, lang, "route")),
                pct=percent(r.read_ratio, lang),
                calls=COPY.n(lang, "calls_of", r.calls),
            )
            for r in reads
        ] or [COPY.t(lang, "stats.nothing")]
        for w in await ledger.cache_warnings(month):
            if w.flagged:
                lines.append(
                    COPY.t(
                        lang,
                        "stats.warn",
                        route=esc(words(w.route, lang, "route")),
                        pct=percent(w.measured_ratio, lang),
                        calls=COPY.n(lang, "calls", w.calls),
                        min=percent(w.expected_min, lang),
                    )
                )
        lines += ["", COPY.t(lang, "stats.stages")]
        lines += [
            COPY.t(
                lang,
                "stats.stage_row",
                stage=esc(words(s.stage.name, lang, "stage")),
                n=s.count,
            )
            for s in await ledger.router_stage_counts(month)
        ]
        plants = {int(p.id): p.nickname for p in await deps.inventory.plants(include_archived=True)}
        costs = await ledger.cost_per_plant(month)
        if costs:
            lines += ["", COPY.t(lang, "stats.per_plant")]
            lines += [
                COPY.t(
                    lang,
                    "stats.plant_row",
                    plant=esc(plants.get(int(c.plant_id), COPY_UI.t(lang, "word.removed_plant"))),
                    cost=dollars(c.cost_micros, lang),
                    calls=COPY.n(lang, "calls", c.calls),
                )
                for c in costs[:COST_TOP_PLANTS]
            ]
        if params.period is Period.this:
            lines += await self._care_days(ctx)
        other = Period.last if params.period is Period.this else Period.this
        switch = screen_button(
            reg,
            COPY.t(lang, "stats.last" if other is Period.last else "stats.this"),
            "stats",
            StatsParams(period=other),
            intent=ButtonIntent.neutral,
        )
        return View(text="\n".join(lines), rows=((switch,),))

    @staticmethod
    async def _care_days(ctx: ScreenContext) -> list[str]:
        deps = ctx.deps
        weeks = await deps.nudge_store.care_days_per_week(ctx.today, STATS_WEEKS)
        lang = ctx.lang
        lines = ["", COPY.t(lang, "stats.weeks", weeks=COPY.n(lang, "weeks", STATS_WEEKS))]
        lines += [
            COPY.t(
                lang,
                "stats.week_row",
                date=fmt_date(lang, w.week_start),
                bar=BAR * w.care_days or "·",
                n=w.care_days,
            )
            for w in weeks
        ]
        usage = await deps.art.usage()
        lines += [
            "",
            COPY.t(lang, "stats.pictures", g=usage.generated, cap=usage.cap),
        ]
        return lines


def register(ext: BotExtensions) -> None:
    ext.screens.add(StatsScreen(ext.container))
    ext.home_menu.add(
        HomeMenuEntry(key="stats", label="📊 Stats", screen="stats", order=85, admin_only=True)
    )

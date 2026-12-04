"""Stats (admin): what the AI features cost and how the care days went. Every figure comes from a query."""

from __future__ import annotations

from datetime import date
from enum import StrEnum

from plantnurse.bot.insights.constants import STATS_WEEKS
from plantnurse.bot.registry import registry_of
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import fmt_date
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

COST_TOP_PLANTS = 5  # plants listed by cost
BAR = "█"  # one care day in the weekly chart


class Period(StrEnum):
    this = "this"
    last = "last"


class StatsParams(ScreenParams):
    period: Period = Period.this


def dollars(micros: int) -> str:
    return f"${micros / 1_000_000:.2f}"


def percent(ratio: float) -> str:
    return f"{ratio * 100:.1f}%"


def words(code: object) -> str:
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
        title = date(month.year, month.month, 1).strftime("%B %Y")
        (total,) = await ledger.monthly_totals(month, month)
        t = total.totals
        lines = [
            f"📊 <b>Stats · {esc(title)}</b>",
            f"Cost {dollars(t.cost_micros)} · {t.calls} calls",
            f"Tokens: {t.input_tokens:,} in, {t.output_tokens:,} out, {t.cache_read_tokens:,} read from cache",
        ]
        if t.cost_unknown_calls:
            lines.append(f"{t.cost_unknown_calls} calls had an unknown price.")
        spend = await ledger.spend_by_route_model(month)
        lines += ["", "<b>Spend by route and model</b>"]
        lines += [
            f"• {esc(words(s.route))} · {esc(s.served_model)}: {dollars(s.totals.cost_micros)}"
            for s in spend
        ] or ["Nothing yet."]
        reads = await ledger.cache_reads(month)
        lines += ["", "<b>Cache reads, share of input</b>"]
        lines += [
            f"• {esc(words(r.route))}: {percent(r.read_ratio)} of {r.calls} calls" for r in reads
        ] or ["Nothing yet."]
        for w in await ledger.cache_warnings(month):
            if w.flagged:
                lines.append(
                    f"⚠️ {esc(words(w.route))}: only {percent(w.measured_ratio)} of input was read "
                    f"from cache over {w.calls} calls; expected at least {percent(w.expected_min)}."
                )
        lines += ["", "<b>Messages resolved at each router stage</b>"]
        lines += [
            f"• {esc(words(s.stage.name))}: {s.count}"
            for s in await ledger.router_stage_counts(month)
        ]
        plants = {int(p.id): p.nickname for p in await deps.inventory.plants()}
        costs = await ledger.cost_per_plant(month)
        if costs:
            lines += ["", "<b>Cost per plant</b>"]
            lines += [
                f"• {esc(plants.get(int(c.plant_id), 'Removed plant'))}: {dollars(c.cost_micros)}"
                f" ({c.calls} calls)"
                for c in costs[:COST_TOP_PLANTS]
            ]
        if params.period is Period.this:
            lines += await self._care_days(ctx)
        other = Period.last if params.period is Period.this else Period.this
        switch = screen_button(
            reg,
            "◀ Last month" if other is Period.last else "This month ▶",
            "stats",
            StatsParams(period=other),
            intent=ButtonIntent.neutral,
        )
        return View(text="\n".join(lines), rows=((switch,),))

    @staticmethod
    async def _care_days(ctx: ScreenContext) -> list[str]:
        deps = ctx.deps
        weeks = await deps.nudge_store.care_days_per_week(ctx.today, STATS_WEEKS)
        lines = ["", f"<b>Care days per week, last {STATS_WEEKS} weeks</b>"]
        lines += [
            f"{fmt_date(w.week_start)} {BAR * w.care_days or '·'} {w.care_days}" for w in weeks
        ]
        usage = await deps.art.usage()
        lines += ["", f"🖼 Pictures generated: {usage.generated} of {usage.cap} allowed"]
        return lines


def register(ext: BotExtensions) -> None:
    ext.screens.add(StatsScreen(ext.container))
    ext.home_menu.add(
        HomeMenuEntry(key="stats", label="📊 Stats", screen="stats", order=85, admin_only=True)
    )

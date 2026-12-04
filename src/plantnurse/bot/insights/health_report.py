"""Health report: the monthly report of the care advisor, the Home badge and the rich variant."""

from __future__ import annotations

from datetime import date

from aiogram import Router
from aiogram.types import CallbackQuery

from plantnurse.bot.insights.callbacks import RichCb, SeenCb
from plantnurse.bot.insights.constants import REPORT_BADGE, REPORT_PLANTS_PER_PAGE
from plantnurse.bot.insights.images import art_photo
from plantnurse.bot.insights.rich import send_view
from plantnurse.bot.registry import registry_of
from plantnurse.bot.ui.callbacks import screen_callback
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.bot.ui.paging import page_row, paginate
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import STATUS_MARK, STATUS_WORD
from plantnurse.container import Container
from plantnurse.domain.bot_framework import (
    BotDeps,
    BotExtensions,
    Button,
    ButtonIntent,
    ChecklistEntry,
    HomeMenuEntry,
    Screen,
    ScreenContext,
    ScreenParams,
    View,
)
from plantnurse.domain.care_advisor import MonthlyReport, ReportRisk
from plantnurse.domain.enums import ReportTrend, StandingRiskKind

TREND_WORD = {
    ReportTrend.recovering: "recovering",
    ReportTrend.stable: "stable",
    ReportTrend.declining: "declining",
}
TREND_MARK = {ReportTrend.recovering: "📈", ReportTrend.stable: "▫️", ReportTrend.declining: "📉"}
RISK_WORD = {
    StandingRiskKind.no_drainage: "no drainage hole",
    StandingRiskKind.pot_too_large: "pot too large",
    StandingRiskKind.too_dark: "too dark",
    StandingRiskKind.scorch_risk: "scorch risk",
    StandingRiskKind.radiator: "next to a radiator",
    StandingRiskKind.cold_draught: "cold draught",
    StandingRiskKind.species_unknown: "species not identified",
    StandingRiskKind.chronically_wet: "stays too wet",
    StandingRiskKind.dries_too_fast: "dries out too fast",
    StandingRiskKind.new_to_home: "new to the home",
}


class ReportParams(ScreenParams):
    page: int = 0


def month_label(month: str) -> str:
    year, number = month.split("-")
    return date(int(year), int(number), 1).strftime("%B %Y")


def report_lines(
    report: MonthlyReport, names: dict[int, str], page: int
) -> tuple[list[str], int, int]:
    """The report as HTML lines for one page of plants: (lines, page, pages)."""
    counts = {t: sum(1 for p in report.plants if p.trend is t) for t in ReportTrend}
    lines = [
        f"📋 <b>Health report · {esc(month_label(report.month))}</b>",
        esc(report.headline),
        " · ".join(f"{TREND_MARK[t]} {counts[t]} {TREND_WORD[t]}" for t in ReportTrend),
    ]
    shown = paginate(report.plants, page, REPORT_PLANTS_PER_PAGE)
    if shown.items:
        lines.append("")
    for p in shown.items:
        change = (
            ""
            if p.status_start is p.status_end
            else f" · {STATUS_WORD[p.status_start]} to {STATUS_WORD[p.status_end]}"
        )
        flag = " · declining for two months" if p.declining_two_months else ""
        name = names.get(int(p.plant_id), p.name)
        lines.append(
            f"{TREND_MARK[p.trend]} <b>{esc(name)}</b>: {TREND_WORD[p.trend]}"
            f" {STATUS_MARK[p.status_end]}{change}{flag}"
        )
    if shown.page == 0:
        lines += ["", "<b>Risks</b>"]
        lines.append(f"Opened: {_risks(report.risks_opened)}")
        lines.append(f"Closed: {_risks(report.risks_closed)}")
        lines += ["", "<b>Care items</b>"]
        lines.append(
            f"Done on time: {report.done_on_time} · done late: {report.done_late}"
            f" · skipped: {report.skipped}"
        )
    return lines, shown.page, shown.pages


def _risks(risks: tuple[ReportRisk, ...]) -> str:
    if not risks:
        return "none"
    words = [RISK_WORD[r.kind] for r in risks]
    return f"{len(words)} ({esc(', '.join(sorted(set(words))))})"


async def report_view(container: Container, ctx: ScreenContext, page: int) -> View:
    deps = ctx.deps
    report = await deps.care_advisor.latest_report()
    if report is None:
        text = (
            "📋 <b>Health report</b>\nNo report yet. The first one is built on the 1st of next "
            "month, and I will mention it in a care message."
        )
        return View(text=text, photo=await art_photo(deps, "ui:empty.report"))
    plants = {int(p.id): p.nickname for p in await deps.inventory.plants()}
    lines, page, _pages = report_lines(report, plants, page)
    reg = registry_of(container)
    rows: list[tuple[Button, ...]] = []
    nav_row = page_row(
        paginate(report.plants, page, REPORT_PLANTS_PER_PAGE),
        lambda n: screen_callback(reg, "health_report", ReportParams(page=n)),
    )
    if nav_row:
        rows.append(nav_row)
    rows.append(
        (
            Button(
                label="✅ Got it",
                intent=ButtonIntent.main,
                callback_data=SeenCb().pack(),
            ),
        )
    )
    if deps.settings.tg_rich_messages:
        rows.append(
            (
                Button(
                    label="📄 Send as a rich message",
                    intent=ButtonIntent.main,
                    callback_data=RichCb().pack(),
                ),
            )
        )
    return View(text="\n".join(lines), rows=tuple(rows))


class HealthReportScreen(Screen[ReportParams]):
    name = "health_report"
    code = "ir"
    params_model = ReportParams

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: ReportParams) -> View:
        return await report_view(self._c, ctx, params.page)


async def badge_lines(ctx: ScreenContext) -> tuple[str, ...]:
    """The Home badge: while this member has not opened the latest report."""
    member = ctx.actor.member_id
    if member is None or not await ctx.deps.care_advisor.report_unseen(member):
        return ()
    return (REPORT_BADGE,)


def build_router(container: Container) -> Router:
    router = Router(name="insights_report")

    @router.callback_query(SeenCb.filter())
    async def on_seen(
        query: CallbackQuery, ctx: ScreenContext, deps: BotDeps, nav: Navigator
    ) -> None:
        """Only this button marks the report as read; opening it does not."""
        if ctx.actor.member_id is not None:
            await deps.care_advisor.mark_seen(ctx.actor.member_id)
        await nav.home()

    @router.callback_query(RichCb.filter())
    async def on_rich(
        query: CallbackQuery, ctx: ScreenContext, deps: BotDeps, out: TelegramOut, nav: Navigator
    ) -> None:
        """One rich message per page of the latest report; each falls back to plain HTML on its own."""
        page = 0
        while True:
            view = await report_view(container, ctx, page)
            await send_view(out, deps.settings, query.from_user.id, View(text=view.text))
            report = await deps.care_advisor.latest_report()
            pages = paginate(report.plants if report else (), page, REPORT_PLANTS_PER_PAGE).pages
            page += 1
            if page >= pages:
                break
        await nav.refresh()

    return router


def register(ext: BotExtensions) -> None:
    ext.screens.add(HealthReportScreen(ext.container))
    ext.callbacks.add(RichCb)
    ext.callbacks.add(SeenCb)
    ext.routers.add(build_router(ext.container))
    ext.home_menu.add(
        HomeMenuEntry(
            key="health_report", label="📋 Health report", screen="health_report", order=60
        )
    )
    ext.home_checklist.add(ChecklistEntry(key="report_ready", order=30, lines=badge_lines))

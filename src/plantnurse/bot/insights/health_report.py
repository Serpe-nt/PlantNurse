"""Health report: the monthly report of the care advisor, the Home badge and the rich variant."""

from __future__ import annotations

from datetime import date

from aiogram import Router
from aiogram.types import CallbackQuery

from plantnurse.bot.insights.callbacks import RichCb
from plantnurse.bot.insights.constants import REPORT_PLANTS_PER_PAGE
from plantnurse.bot.insights.copy import COPY
from plantnurse.bot.insights.images import art_photo
from plantnurse.bot.insights.rich import send_view
from plantnurse.bot.registry import registry_of
from plantnurse.bot.ui.callbacks import screen_callback
from plantnurse.bot.ui.copy import status_word
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.bot.ui.paging import page_row, paginate
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import STATUS_MARK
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
from plantnurse.domain.enums import Language, ReportTrend, StandingRiskKind
from plantnurse.i18n import fmt_date

TREND_WORD = {t: COPY.t(Language.en, f"report.trend.{t.value}") for t in ReportTrend}  # English
TREND_MARK = {ReportTrend.recovering: "📈", ReportTrend.stable: "▫️", ReportTrend.declining: "📉"}
RISK_WORD = {k: COPY.t(Language.en, f"report.risk.{k.value}") for k in StandingRiskKind}  # English


class ReportParams(ScreenParams):
    page: int = 0


def month_label(month: str, lang: Language = Language.en) -> str:
    year, number = month.split("-")
    return fmt_date(lang, date(int(year), int(number), 1), "month")


def report_lines(
    report: MonthlyReport, names: dict[int, str], page: int, lang: Language = Language.en
) -> tuple[list[str], int, int]:
    """The report as HTML lines for one page of plants: (lines, page, pages)."""
    counts = {t: sum(1 for p in report.plants if p.trend is t) for t in ReportTrend}
    lines = [
        COPY.t(lang, "report.title", month=esc(month_label(report.month, lang))),
        esc(report.headline),
        " · ".join(
            COPY.t(
                lang,
                "report.trend_count",
                mark=TREND_MARK[t],
                n=counts[t],
                word=COPY.t(lang, f"report.trend.{t.value}"),
            )
            for t in ReportTrend
        ),
    ]
    shown = paginate(report.plants, page, REPORT_PLANTS_PER_PAGE)
    if shown.items:
        lines.append("")
    for p in shown.items:
        change = (
            ""
            if p.status_start is p.status_end
            else COPY.t(
                lang,
                "report.change",
                a=status_word(lang, p.status_start),
                b=status_word(lang, p.status_end),
            )
        )
        flag = COPY.t(lang, "report.declining2") if p.declining_two_months else ""
        name = names.get(int(p.plant_id), p.name)
        lines.append(
            COPY.t(
                lang,
                "report.plant",
                mark=TREND_MARK[p.trend],
                name=esc(name),
                trend=COPY.t(lang, f"report.trend.{p.trend.value}"),
                status=STATUS_MARK[p.status_end],
                change=change,
                flag=flag,
            )
        )
    if shown.page == 0:
        lines += ["", COPY.t(lang, "report.risks")]
        lines.append(COPY.t(lang, "report.opened", risks=_risks(report.risks_opened, lang)))
        lines.append(COPY.t(lang, "report.closed", risks=_risks(report.risks_closed, lang)))
        lines += ["", COPY.t(lang, "report.items")]
        lines.append(
            COPY.t(
                lang,
                "report.items_line",
                a=report.done_on_time,
                b=report.done_late,
                c=report.skipped,
            )
        )
    return lines, shown.page, shown.pages


def _risks(risks: tuple[ReportRisk, ...], lang: Language = Language.en) -> str:
    if not risks:
        return COPY.t(lang, "report.none")
    words = [COPY.t(lang, f"report.risk.{r.kind.value}") for r in risks]
    return COPY.t(lang, "report.risk_count", n=len(words), words=esc(", ".join(sorted(set(words)))))


async def report_view(container: Container, ctx: ScreenContext, page: int) -> View:
    deps = ctx.deps
    lang = ctx.lang
    report = await deps.care_advisor.latest_report(lang=lang)
    if report is None:
        text = COPY.t(lang, "report.empty")
        return View(text=text, photo=await art_photo(deps, "ui:empty.report"))
    plants = {int(p.id): p.nickname for p in await deps.inventory.plants()}
    lines, page, _pages = report_lines(report, plants, page, lang)
    reg = registry_of(container)
    rows: list[tuple[Button, ...]] = []
    nav_row = page_row(
        paginate(report.plants, page, REPORT_PLANTS_PER_PAGE),
        lambda n: screen_callback(reg, "health_report", ReportParams(page=n)),
        lang,
    )
    if nav_row:
        rows.append(nav_row)
    if deps.settings.tg_rich_messages:
        rows.append(
            (
                Button(
                    label=COPY.t(lang, "report.rich"),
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

    async def on_open(self, ctx: ScreenContext, params: ReportParams) -> None:
        """Opening the report from another screen marks it seen for this member (idempotent)."""
        if ctx.actor.member_id is not None:
            await ctx.deps.care_advisor.mark_seen(ctx.actor.member_id)


async def badge_lines(ctx: ScreenContext) -> tuple[str, ...]:
    """The Home badge: while this member has not opened the latest report."""
    member = ctx.actor.member_id
    if member is None or not await ctx.deps.care_advisor.report_unseen(member):
        return ()
    return (COPY.t(ctx.lang, "help.badge_report"),)


def build_router(container: Container) -> Router:
    router = Router(name="insights_report")

    @router.callback_query(RichCb.filter())
    async def on_rich(
        query: CallbackQuery, ctx: ScreenContext, deps: BotDeps, out: TelegramOut, nav: Navigator
    ) -> None:
        """One rich message per page of the latest report; each falls back to plain HTML on its own."""
        page = 0
        while True:
            view = await report_view(container, ctx, page)
            await send_view(out, deps.settings, query.from_user.id, View(text=view.text))
            report = await deps.care_advisor.latest_report(lang=ctx.lang)
            pages = paginate(report.plants if report else (), page, REPORT_PLANTS_PER_PAGE).pages
            page += 1
            if page >= pages:
                break
        await nav.refresh()

    return router


def register(ext: BotExtensions) -> None:
    ext.screens.add(HealthReportScreen(ext.container))
    ext.callbacks.add(RichCb)
    ext.routers.add(build_router(ext.container))
    ext.home_menu.add(
        HomeMenuEntry(
            key="health_report", label="📋 Health report", screen="health_report", order=60
        )
    )
    ext.home_checklist.add(ChecklistEntry(key="report_ready", order=30, lines=badge_lines))

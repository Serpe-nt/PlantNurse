"""The one-page nudges: urgent alerts, quiet-week notes, claim questions and admin notices (nudges.md section 6.7)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from plantnurse.bot.nudges.callbacks import NaCq
from plantnurse.bot.nudges.copy import COPY
from plantnurse.bot.nudges.render import WATERINGS, Ctx, ack_button
from plantnurse.bot.nudges.sheets import advice_changed_lines
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.copy import COPY as UI
from plantnurse.bot.ui.copy import status_word, task_word, waiting_for
from plantnurse.bot.ui.links import app_url
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import fmt_time
from plantnurse.domain.bot_framework import (
    Button,
    ButtonIntent,
    OccurrenceParams,
    PlantParams,
    View,
)
from plantnurse.domain.enums import (
    CareKind,
    ClaimState,
    GrowingMedium,
    Language,
    TaskKind,
    TaskState,
)
from plantnurse.domain.errors import NotFound
from plantnurse.domain.ids import PlantId
from plantnurse.domain.nudges import (
    AdminNoticeContent,
    ClaimQuestionContent,
    FrostPayload,
    GustPayload,
    HeatPayload,
    NoRecipientPayload,
    Nudge,
    OverdueTroublePayload,
    PestsNearbyPayload,
    QuietWeekContent,
    SpendThresholdPayload,
    SystemProblemPayload,
    UrgentAlertContent,
)
from plantnurse.i18n import fmt_date, fmt_number

OPEN = (TaskState.open, TaskState.snoozed)


def when(c: Ctx, at: datetime) -> str:
    return f"{fmt_date(c.lang, at.astimezone(ZoneInfo(c.zone)).date())} {fmt_time(at, c.zone)}"


async def plant_name(c: Ctx, plant_id: PlantId) -> str | None:
    try:
        return (await c.deps.inventory.plant(plant_id)).nickname
    except NotFound:
        return None


async def plant_medium(c: Ctx, plant_id: PlantId) -> GrowingMedium | None:
    try:
        return (await c.deps.inventory.plant(plant_id)).medium
    except NotFound:
        return None


def screen_row(c: Ctx, label: str, name: str, params: object | None = None) -> tuple[Button, ...]:
    reg = c.rt.registry
    if reg.screen(name) is None:
        return ()
    return (screen_button(reg, label, name, params),)  # type: ignore[arg-type]


async def alert_view(c: Ctx, nudge: Nudge) -> View:
    content = nudge.content
    assert isinstance(content, UrgentAlertContent)
    lang = c.lang
    names = [n for n in [await plant_name(c, p) for p in content.plant_ids] if n is not None]
    subject = esc(names[0]) if names else COPY.t(lang, "alert.subject")
    first = (
        esc(names[0]) if names else COPY.t(lang, "alert.subject_first")
    )  # where it opens a sentence
    p = content.payload
    if isinstance(p, FrostPayload):
        limit = (
            COPY.t(
                lang,
                "alert.frost_limit",
                subject=subject,
                t=fmt_number(lang, p.species_min_c, 0),
            )
            if p.species_min_c is not None
            else COPY.t(lang, "alert.frost_nolimit", subject=subject)
        )
        title, body = (
            COPY.t(lang, "alert.frost_title"),
            COPY.t(
                lang,
                "alert.frost",
                t=fmt_number(lang, round(p.forecast_min_c), 0),
                when=when(c, p.first_cold_hour),
                limit=limit,
            ),
        )
    elif isinstance(p, HeatPayload):
        title, body = (
            COPY.t(lang, "alert.heat_title"),
            COPY.t(
                lang,
                "alert.heat",
                t=fmt_number(lang, p.max_temp_c, 0),
                when=when(c, p.first_hour),
                subject=subject,
            ),
        )
    elif isinstance(p, GustPayload):
        title, body = (
            COPY.t(lang, "alert.gust_title"),
            COPY.t(
                lang,
                "alert.gust",
                v=fmt_number(lang, p.max_gust_ms, 0),
                when=when(c, p.first_hour),
                subject=subject,
            ),
        )
    elif isinstance(p, OverdueTroublePayload):
        title = COPY.t(lang, "alert.overdue_title")
        body = COPY.t(
            lang,
            "alert.overdue",
            subject=first,
            status=status_word(lang, p.status),
            waiting=waiting_for(lang, p.task_kind),
            date=fmt_date(lang, p.original_latest_on),
        )
    else:
        assert isinstance(p, PestsNearbyPayload)
        source = await plant_name(c, p.source_plant_id)
        pest = COPY.t(lang, f"pest.{p.pest_type.value if p.pest_type is not None else 'unknown'}")
        title = COPY.t(lang, "alert.pests_title")
        body = COPY.t(
            lang,
            "alert.pests",
            source=esc(source or COPY.t(lang, "alert.neighbour")),
            pest=esc(pest),
            subject=subject,
        )
    lines = [title, body]
    if len(names) > 1:
        lines.append(COPY.t(lang, "alert.also", names=", ".join(esc(n) for n in names[1:])))
    rows: list[tuple[Button, ...]] = []
    if nudge.acknowledged_at is not None and nudge.acknowledged_by is not None:
        who = await c.who(nudge.acknowledged_by)
        lines.append(
            COPY.t(lang, "alert.seen", who=esc(who), time=fmt_time(nudge.acknowledged_at, c.zone))
        )
    else:
        rows.append((ack_button(nudge.id, lang),))
    if isinstance(p, OverdueTroublePayload):
        rows.append(
            screen_row(
                c,
                COPY.t(
                    lang,
                    "btn.open_task",
                    task=task_word(lang, p.task_kind, await plant_medium(c, content.plant_ids[0])),
                ),
                "action_sheet",
                OccurrenceParams(occurrence_id=p.occurrence_id),
            )
        )
    if names:
        rows.append(
            screen_row(
                c,
                COPY.t(lang, "btn.open_plant", name=names[0]),
                "plant_card",
                PlantParams(plant_id=content.plant_ids[0]),
            )
        )
    return View(text="\n".join(lines), rows=tuple(r for r in rows if r), back=False)


def day_word(lang: Language, d: date, today: date) -> str:
    return fmt_date(lang, d, "weekday") if 0 < (d - today).days <= 6 else fmt_date(lang, d)


async def quiet_view(c: Ctx, nudge: Nudge) -> View:
    content = nudge.content
    assert isinstance(content, QuietWeekContent)
    lang = c.lang
    if content.next_care_day is None:
        text = COPY.t(lang, "quiet.none")
    else:
        text = COPY.n(
            lang,
            "quiet.next",
            content.plant_count,
            day=day_word(lang, content.next_care_day, content.local_date),
        )
    rows = [screen_row(c, UI.t(lang, "nav.today"), "today")]
    url = app_url(c.deps.settings)
    if url is not None:
        rows.append((Button(label=UI.t(lang, "nav.open_app"), web_app=url),))
    return View(text=text, rows=tuple(r for r in rows if r), back=False)


async def claim_view(c: Ctx, nudge: Nudge) -> View:
    content = nudge.content
    assert isinstance(content, ClaimQuestionContent)
    lang = c.lang
    try:
        occ = await c.deps.tasks.get(content.occurrence_id)
        name = esc((await c.deps.inventory.plant(content.plant_id)).nickname)
    except NotFound:
        return View(text=COPY.t(lang, "claim.gone"), back=False)
    refill = content.task_kind is not TaskKind.water
    claim = occ.claim
    pending = (
        occ.state in OPEN
        and claim is not None
        and claim.member_id == content.member_id
        and claim.state is ClaimState.expired_unconfirmed
    )
    if pending:
        oid = occ.id
        return View(
            text=COPY.t(lang, "claim.ask_refill" if refill else "claim.ask_water", name=name),
            rows=(
                (
                    Button(
                        label=COPY.t(lang, "claim.yes_refill" if refill else "claim.yes_water"),
                        intent=ButtonIntent.done,
                        callback_data=NaCq(act="yes", occurrence_id=oid).pack(),
                    ),
                    Button(
                        label=COPY.t(lang, "claim.not_yet"),
                        callback_data=NaCq(act="no", occurrence_id=oid).pack(),
                    ),
                ),
            ),
            back=False,
        )
    if occ.state is TaskState.done:
        who = await c.who(occ.resolved_by)
        return View(text=COPY.t(lang, "claim.thanks_done", name=name, who=esc(who)), back=False)
    if occ.state is TaskState.superseded and occ.kind in WATERINGS:
        # care-rules 5.3: advice changed; the real watering can still be recorded, once
        kind = CareKind.refill if occ.kind is TaskKind.refill else CareKind.water
        since = await c.deps.care.entries(content.plant_id, since=content.expired_at)
        if any(
            e.member_id == content.member_id and e.kind is kind and e.voided_at is None
            for e in since
        ):
            return View(
                text=COPY.t(
                    lang, "claim.thanks_refill" if refill else "claim.thanks_water", name=name
                ),
                back=False,
            )
        lines = [f"❓ {name}", *await advice_changed_lines(c.deps, content.plant_id, lang)]
        return View(
            text="\n".join(lines),
            rows=(
                (
                    Button(
                        label=COPY.t(lang, "btn.already_refilled" if refill else "btn.already"),
                        intent=ButtonIntent.done,
                        callback_data=NaCq(act="yes", occurrence_id=occ.id).pack(),
                    ),
                ),
            ),
            back=False,
        )
    if occ.state in (TaskState.cancelled, TaskState.superseded):
        return View(text=COPY.t(lang, "claim.off_list", name=name), back=False)
    return View(text=COPY.t(lang, "claim.open", name=name), back=False)


def money(lang: Language, amount: Decimal) -> str:
    """Two decimals, exactly as the Decimal rounds them; a decimal comma in Ukrainian."""
    text = f"{amount:.2f}"
    return text.replace(".", ",") if lang is Language.uk else text


def month_name(lang: Language, month: str) -> str:
    """ "2026-12" as "December 2026"; anything else as it came."""
    year, _, number = month.partition("-")
    if year.isdigit() and number.isdigit() and 1 <= int(number) <= 12:
        return esc(fmt_date(lang, date(int(year), int(number), 1), "month"))
    return esc(month)


async def admin_view(c: Ctx, nudge: Nudge) -> View:
    content = nudge.content
    assert isinstance(content, AdminNoticeContent)
    lang = c.lang
    p = content.payload
    rows: list[tuple[Button, ...]] = []
    if isinstance(p, SpendThresholdPayload):
        text = (
            COPY.t(lang, "admin.spend_title")
            + "\n"
            + COPY.t(
                lang,
                "admin.spend",
                month=month_name(lang, p.month),
                spend=money(lang, p.spend_usd),
                threshold=money(lang, p.threshold_usd),
            )
        )
        rows.append(
            screen_row(c, COPY.t(lang, "btn.open_stats"), "stats")
            or screen_row(c, UI.t(lang, "nav.home"), "home")
        )
    elif isinstance(p, NoRecipientPayload):
        name = await plant_name(c, p.plant_id) or COPY.t(lang, "alert.subject_first")
        text = (
            COPY.t(lang, "admin.nobody_title")
            + "\n"
            + COPY.t(
                lang,
                "admin.nobody",
                name=esc(name),
                waiting=waiting_for(lang, p.task_kind),
                when=when(c, p.since),
            )
        )
        rows.append(
            screen_row(
                c,
                COPY.t(lang, "btn.open_plant", name=name),
                "plant_card",
                PlantParams(plant_id=p.plant_id),
            )
        )
    else:
        assert isinstance(p, SystemProblemPayload)
        subject = f" ({esc(p.subject)})" if p.subject else ""
        text = f"{COPY.t(lang, 'admin.system_title')}\n{esc(p.code)}{subject}"
        rows.append(screen_row(c, UI.t(lang, "nav.home"), "home"))
    return View(text=text, rows=tuple(r for r in rows if r), back=False)

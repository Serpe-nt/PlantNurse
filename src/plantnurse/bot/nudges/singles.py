"""The one-page nudges: urgent alerts, quiet-week notes, claim questions and admin notices (nudges.md section 6.7)."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from plantnurse.bot.nudges.callbacks import NaCq
from plantnurse.bot.nudges.render import WATERINGS, Ctx, ack_button
from plantnurse.bot.nudges.sheets import advice_changed_lines
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.links import app_url
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import STATUS_WORD, TASK_WORD, fmt_date, fmt_time
from plantnurse.domain.bot_framework import (
    Button,
    ButtonIntent,
    OccurrenceParams,
    PlantParams,
    View,
)
from plantnurse.domain.enums import CareKind, ClaimState, TaskKind, TaskState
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

OPEN = (TaskState.open, TaskState.snoozed)


def when(c: Ctx, at: datetime) -> str:
    return f"{fmt_date(at.astimezone(ZoneInfo(c.zone)).date())} {fmt_time(at, c.zone)}"


async def plant_name(c: Ctx, plant_id: PlantId) -> str | None:
    try:
        return (await c.deps.inventory.plant(plant_id)).nickname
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
    names = [n for n in [await plant_name(c, p) for p in content.plant_ids] if n is not None]
    subject = esc(names[0]) if names else "A plant"
    p = content.payload
    if isinstance(p, FrostPayload):
        limit = (
            f"{subject} can take {p.species_min_c:.0f} °C."
            if p.species_min_c is not None
            else f"No limit is known for {subject}; a generic one was used (estimate)."
        )
        title, body = (
            "❄️ <b>Frost warning</b>",
            f"Forecast: down to {p.forecast_min_c:.0f} °C from {when(c, p.first_cold_hour)}. {limit}",
        )
    elif isinstance(p, HeatPayload):
        title, body = (
            "🔥 <b>Heat warning</b>",
            f"Forecast: up to {p.max_temp_c:.0f} °C from {when(c, p.first_hour)} for {subject}.",
        )
    elif isinstance(p, GustPayload):
        title, body = (
            "💨 <b>Strong gusts</b>",
            f"Forecast: gusts up to {p.max_gust_ms:.0f} m/s from {when(c, p.first_hour)} for {subject}.",
        )
    elif isinstance(p, OverdueTroublePayload):
        title = "🚨 <b>Waiting too long</b>"
        body = (
            f"{subject} ({STATUS_WORD[p.status]}) has been waiting for "
            f"{TASK_WORD[p.task_kind].lower()} since {fmt_date(p.original_latest_on)}."
        )
    else:
        assert isinstance(p, PestsNearbyPayload)
        source = await plant_name(c, p.source_plant_id)
        pest = p.pest_type.value.replace("_", " ") if p.pest_type is not None else "pests"
        title = "🐛 <b>Pests nearby</b>"
        body = f"{esc(source or 'A neighbour')} may have {esc(pest)}. Please look at {subject}."
    lines = [title, body]
    if len(names) > 1:
        lines.append("Also named: " + ", ".join(esc(n) for n in names[1:]) + ".")
    rows: list[tuple[Button, ...]] = []
    if nudge.acknowledged_at is not None and nudge.acknowledged_by is not None:
        who = await c.who(nudge.acknowledged_by)
        lines.append(f"✔ Seen by {esc(who)} at {fmt_time(nudge.acknowledged_at, c.zone)}.")
    else:
        rows.append((ack_button(nudge.id),))
    if isinstance(p, OverdueTroublePayload):
        rows.append(
            screen_row(
                c,
                f"{TASK_WORD[p.task_kind]} · open the task",
                "action_sheet",
                OccurrenceParams(occurrence_id=p.occurrence_id),
            )
        )
    if names:
        rows.append(
            screen_row(
                c, f"🪴 Open {names[0]}", "plant_card", PlantParams(plant_id=content.plant_ids[0])
            )
        )
    return View(text="\n".join(lines), rows=tuple(r for r in rows if r), back=False)


def day_word(d: date, today: date) -> str:
    return f"{d:%A}" if 0 < (d - today).days <= 6 else fmt_date(d)


async def quiet_view(c: Ctx, nudge: Nudge) -> View:
    content = nudge.content
    assert isinstance(content, QuietWeekContent)
    if content.next_care_day is None:
        text = "🌿 All good. No care day is planned in the next two weeks."
    else:
        n = content.plant_count
        text = (
            f"🌿 All good. Next care day is likely {day_word(content.next_care_day, content.local_date)} "
            f"({n} plant{'' if n == 1 else 's'})."
        )
    rows = [screen_row(c, "📅 Today", "today")]
    url = app_url(c.deps.settings)
    if url is not None:
        rows.append((Button(label="📱 Open app", web_app=url),))
    return View(text=text, rows=tuple(r for r in rows if r), back=False)


async def claim_view(c: Ctx, nudge: Nudge) -> View:
    content = nudge.content
    assert isinstance(content, ClaimQuestionContent)
    try:
        occ = await c.deps.tasks.get(content.occurrence_id)
        name = esc((await c.deps.inventory.plant(content.plant_id)).nickname)
    except NotFound:
        return View(text="That task no longer exists.", back=False)
    verb = "water" if content.task_kind is TaskKind.water else "refill"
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
            text=f"❓ Did you {verb} {name}?",
            rows=(
                (
                    Button(
                        label="Yes, watered" if verb == "water" else "Yes, refilled",
                        intent=ButtonIntent.done,
                        callback_data=NaCq(act="yes", occurrence_id=oid).pack(),
                    ),
                    Button(label="Not yet", callback_data=NaCq(act="no", occurrence_id=oid).pack()),
                ),
            ),
            back=False,
        )
    if occ.state is TaskState.done:
        who = await c.who(occ.resolved_by)
        return View(text=f"✅ Thanks. {name} is done: {esc(who)} recorded it.", back=False)
    if occ.state is TaskState.superseded and occ.kind in WATERINGS:
        # care-rules 5.3: advice changed; the real watering can still be recorded, once
        kind = CareKind.refill if occ.kind is TaskKind.refill else CareKind.water
        since = await c.deps.care.entries(content.plant_id, since=content.expired_at)
        if any(
            e.member_id == content.member_id and e.kind is kind and e.voided_at is None
            for e in since
        ):
            return View(text=f"✅ Thanks. Your {verb} of {name} is recorded.", back=False)
        lines = [f"❓ {name}", *await advice_changed_lines(c.deps, content.plant_id)]
        return View(
            text="\n".join(lines),
            rows=(
                (
                    Button(
                        label="💧 I already watered it",
                        intent=ButtonIntent.done,
                        callback_data=NaCq(act="yes", occurrence_id=occ.id).pack(),
                    ),
                ),
            ),
            back=False,
        )
    if occ.state in (TaskState.cancelled, TaskState.superseded):
        return View(text=f"{name} is no longer on the list.", back=False)
    return View(text=f"Okay, {name} stays open.", back=False)


def month_name(month: str) -> str:
    """ "2026-12" as "December 2026"; anything else as it came."""
    year, _, number = month.partition("-")
    if year.isdigit() and number.isdigit() and 1 <= int(number) <= 12:
        return esc(date(int(year), int(number), 1).strftime("%B %Y"))
    return esc(month)


async def admin_view(c: Ctx, nudge: Nudge) -> View:
    content = nudge.content
    assert isinstance(content, AdminNoticeContent)
    p = content.payload
    rows: list[tuple[Button, ...]] = []
    if isinstance(p, SpendThresholdPayload):
        text = f"💸 <b>Spend notice</b>\nAI spend for {month_name(p.month)} is ${p.spend_usd:.2f}, over the ${p.threshold_usd:.2f} threshold."
        rows.append(screen_row(c, "📊 Open stats", "stats") or screen_row(c, "🏠 Home", "home"))
    elif isinstance(p, NoRecipientPayload):
        name = await plant_name(c, p.plant_id) or "A plant"
        text = (
            f"⚠️ <b>Nobody to tell</b>\n{esc(name)} needs {esc(TASK_WORD[p.task_kind].lower())}, "
            f"and nobody has had care messages on since {when(c, p.since)}."
        )
        rows.append(
            screen_row(c, f"🪴 Open {name}", "plant_card", PlantParams(plant_id=p.plant_id))
        )
    else:
        assert isinstance(p, SystemProblemPayload)
        subject = f" ({esc(p.subject)})" if p.subject else ""
        text = f"🛠 <b>System problem</b>\n{esc(p.code)}{subject}"
        rows.append(screen_row(c, "🏠 Home", "home"))
    return View(text=text, rows=tuple(r for r in rows if r), back=False)

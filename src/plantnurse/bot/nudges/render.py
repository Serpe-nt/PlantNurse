"""Care messages and evening reminders: units, item lines, pages and their keyboards (nudges.md section 6).

Everything shown comes from the current state of the occurrence, the plant and the claim, read through the
protocols at render time; the nudge content only says which items belong to which message. Nothing here
decides care: the advice, the technique and the evidence lines are the Engine's and the CareAdvisor's words.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import Literal

from plantnurse.bot.nudges.callbacks import NaAck, NaBulk, NaItem, NaUndo
from plantnurse.bot.nudges.constants import (
    ITEM_BUTTONS_PER_ROW,
    ITEMS_PER_PAGE,
    MIN_BULK,
    NOTICE_RESERVE,
    UNDO_BUTTONS_MAX,
    WORST_NAME,
)
from plantnurse.bot.nudges.runtime import Nudges
from plantnurse.bot.screens import soft_call
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.constants import CARE_LINE_MAX_UNITS
from plantnurse.bot.ui.links import app_url
from plantnurse.bot.ui.text import MESSAGE_LIMIT, esc, rendered_length
from plantnurse.bot.ui.theme import (
    ESTIMATE_WORD,
    NO_ROOM_WORD,
    STATUS_WORD,
    TASK_MARK,
    TASK_WORD,
    fmt_date,
    fmt_time,
)
from plantnurse.config import DEFAULTS
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    Button,
    ButtonIntent,
    ScreenContext,
    SoilWalkParams,
    View,
)
from plantnurse.domain.engine import GuardedAdvice
from plantnurse.domain.enums import ClaimState, PlantStatus, TaskKind, TaskResponse, TaskState
from plantnurse.domain.errors import NotFound
from plantnurse.domain.ids import MemberId, NudgeId, OccurrenceId, RoomId
from plantnurse.domain.light_weather import WeatherSummary
from plantnurse.domain.nudges import (
    CareItem,
    CareMessageContent,
    EveningReminderContent,
    Nudge,
    SoilWalkLink,
)
from plantnurse.domain.services import Occurrence, Plant, UndoTarget

OPEN = (TaskState.open, TaskState.snoozed)
WATERINGS = (TaskKind.water, TaskKind.refill)
ADVISED = (TaskKind.water, TaskKind.refill, TaskKind.check, TaskKind.reservoir_check)
PHRASE = {
    TaskKind.rotate: "quarter turn.",
    TaskKind.photo_request: "weekly photo, same angle as last time.",
    TaskKind.intake_question: "a quick question.",
    TaskKind.follow_up: "follow-up: how is it now?",
    TaskKind.rescue_checkpoint: "rescue check-in.",
    TaskKind.water_change: "change the water.",
    TaskKind.refill: "refill the reservoir.",
    TaskKind.reservoir_check: "check the reservoir.",
}


@dataclass(frozen=True)
class Unit:
    """One thing on a page: a numbered item, or a soil-walk link with its occurrences."""

    section: Literal["trouble", "rooms", "walk", "photos"]
    room_id: RoomId | None
    number: int | None = None
    item: CareItem | None = None
    link: SoilWalkLink | None = None

    @property
    def ids(self) -> tuple[OccurrenceId, ...]:
        if self.item is not None:
            return (self.item.occurrence_id,)
        assert self.link is not None
        return self.link.occurrence_ids


@dataclass
class Shown:
    """A unit as rendered now: its lines, and what the keyboard needs to know."""

    unit: Unit
    lines: list[str]
    occ: Occurrence | None = None
    plant_name: str = ""
    is_open: bool = False


def units_of(content: CareMessageContent | EveningReminderContent) -> list[Unit]:
    """Display order: trouble, rooms, soil-walk links, photo requests. Numbers run trouble, rooms, photos."""
    units: list[Unit] = []
    number = 0
    if isinstance(content, EveningReminderContent):
        sections: tuple[tuple[Literal["trouble", "rooms"], tuple[object, ...]], ...] = (
            ("rooms", content.rooms),
        )
        photos: tuple[CareItem, ...] = ()
        walks: tuple[SoilWalkLink, ...] = ()
    else:
        sections = (("trouble", content.trouble), ("rooms", content.rooms))
        photos, walks = content.photo_requests, content.soil_walks
    for section, groups in sections:
        for group in groups:
            for item in group.items:  # type: ignore[attr-defined]
                number += 1
                units.append(Unit(section, group.room_id, number, item=item))  # type: ignore[attr-defined]
    for link in walks:
        units.append(Unit("walk", link.room_id, link=link))
    for item in photos:
        number += 1
        units.append(Unit("photos", item.room_id, number, item=item))
    return units


def unit_of(units: list[Unit], occurrence_id: OccurrenceId) -> Unit | None:
    return next((u for u in units if occurrence_id in u.ids), None)


class Ctx:
    """What one render needs: the viewer, the household zone, room names and a name cache."""

    def __init__(
        self, rt: Nudges, viewer: Actor, zone: str, rooms: dict[RoomId, str], *, reminder: bool
    ) -> None:
        self.rt, self.viewer, self.zone, self.rooms, self.reminder = (
            rt,
            viewer,
            zone,
            rooms,
            reminder,
        )
        self._names: dict[MemberId, str] = {}

    @property
    def deps(self) -> BotDeps:
        return self.rt.deps

    async def who(self, member_id: MemberId | None) -> str:
        if member_id is None:
            return "the app"
        if member_id not in self._names:
            self._names[member_id] = (await self.deps.users.member(member_id)).display_name
        return self._names[member_id]


async def make_ctx(rt: Nudges, viewer: Actor, *, reminder: bool = False) -> Ctx:
    rooms = {r.id: r.name for r in await rt.deps.inventory.rooms()}
    return Ctx(rt, viewer, await rt.zone(), rooms, reminder=reminder)


def estimate_sentence(text: str) -> str:
    text = text.rstrip(". ")
    text = text[:1].upper() + text[1:]  # it follows the fact's own sentence
    return text if ESTIMATE_WORD in text else f"{text} ({ESTIMATE_WORD})"


def evidence_line(advice: GuardedAdvice) -> str | None:
    """The newest fact and the first estimate, apart: facts as told, estimates labelled."""
    parts = [e.summary.rstrip(". ") + "." for e in advice.evidence[:1]]
    parts += [estimate_sentence(e.summary) + "." for e in advice.estimates[:1]]
    return " ".join(parts) or None


def done_line(number: int | None, name: str, verb: str, who: str, at: str | None) -> str:
    when = f" at {at}" if at else ""
    return f"{number}. ✅ <b>{esc(name)}</b> - {verb} by {esc(who)}{when}"


def claim_line(who: str, *, confirmed_only: bool) -> str:
    return (
        f"   ↳ claimed by {esc(who)}, not confirmed"
        if confirmed_only
        else f"   ↳ {esc(who)} is on it"
    )


async def claim_text(c: Ctx, occ: Occurrence) -> str | None:
    claim = occ.claim
    if claim is None or claim.state is ClaimState.released:
        return None
    who = await c.who(claim.member_id)
    return claim_line(who, confirmed_only=claim.state is ClaimState.expired_unconfirmed)


def verb_of(occ: Occurrence) -> str:
    if occ.response is TaskResponse.reading:
        return "checked"
    return "photo sent" if occ.response is TaskResponse.photo_sent else "done"


async def head_phrase(c: Ctx, occ: Occurrence, plant: Plant) -> tuple[str, list[str]]:
    """The task in words, and the extra lines under it (evidence, holds, alerts)."""
    deps = c.deps
    kind = occ.kind
    extras: list[str] = []
    if kind not in ADVISED:
        return PHRASE.get(kind, f"{TASK_WORD[kind].lower()}."), extras
    advice = await deps.engine.guarded_advice(plant.id)
    if kind is TaskKind.water:
        text = "water."
    elif kind in PHRASE:
        text = PHRASE[kind]
    else:
        wording = await deps.care_advisor.check_wording(plant.id)
        short = wording.short[:1].lower() + wording.short[1:] if wording is not None else "soil"
        text = f"check the soil first: {esc(short)}."
    if kind in WATERINGS and advice.technique:
        mark = f" ({ESTIMATE_WORD})" if advice.estimate_flags else ""
        text += f" {esc(advice.technique)}{mark}"
    line = evidence_line(advice)
    if line is not None:
        extras.append(f"   {esc(line)}")
    extras += [
        f"   ⏸ {esc(h.reason)}" for h in advice.holds if h.kind == "water" and kind in WATERINGS
    ]
    extras += [f"   ⚠️ {esc(s)}" for s in dict.fromkeys(a.summary for a in advice.alerts)]
    return text, extras


async def item_shown(
    c: Ctx, unit: Unit, *, force_open: bool = False, compact: bool = False
) -> Shown | None:
    """An item as it stands now; None when its occurrence or plant is gone (left out when rendering)."""
    assert unit.item is not None
    deps = c.deps
    try:
        occ = await deps.tasks.get(unit.item.occurrence_id)
        plant = await deps.inventory.plant(unit.item.plant_id)
    except NotFound:
        return None
    n, name = unit.number, plant.nickname
    shown = Shown(unit, [], occ, name)
    if occ.state is TaskState.done and not force_open:
        who = await c.who(occ.resolved_by)
        at = None if compact or occ.resolved_at is None else fmt_time(occ.resolved_at, c.zone)
        shown.lines = [done_line(n, name, verb_of(occ), who, at)]
        return shown
    if occ.state in (TaskState.cancelled, TaskState.superseded) and not force_open:
        shown.lines = [f"{n}. <b>{esc(name)}</b> - no longer needed"]
        return shown
    shown.is_open = occ.state in OPEN
    suffix = f" ({STATUS_WORD[plant.status]})" if plant.status is not PlantStatus.healthy else ""
    claim = await claim_text(c, occ)
    if compact:
        state = (
            claim.strip(" ↳")
            if claim
            else PHRASE.get(occ.kind, TASK_WORD[occ.kind].lower()).rstrip(".")
        )
        shown.lines = [f"{n}. {esc(name)} - {state}"]
        return shown
    phrase, extras = await head_phrase(c, occ, plant)
    shown.lines = [f"{n}. {TASK_MARK[occ.kind]} <b>{esc(name)}</b>{suffix} - {phrase}", *extras]
    if occ.state is TaskState.snoozed and occ.snoozed_until is not None:
        shown.lines.append(f"   ↳ snoozed to {fmt_date(occ.snoozed_until)}")
    if claim is not None:
        shown.lines.append(claim)
    return shown


async def walk_shown(c: Ctx, unit: Unit) -> Shown | None:
    assert unit.link is not None
    total = left = 0
    for oid in unit.link.occurrence_ids:
        try:
            occ = await c.deps.tasks.get(oid)
        except NotFound:
            continue
        total += 1
        left += occ.state in OPEN
    if not total:
        return None
    room = c.rooms.get(unit.room_id, NO_ROOM_WORD) if unit.room_id is not None else NO_ROOM_WORD
    text = f"🧭 Check soil: {left} plant{'' if left == 1 else 's'} in {esc(room)}"
    if left < total:
        text += f" ({total - left} of {total} checked)"
    return Shown(unit, [text], None, "", left > 0)


async def unit_shown(
    c: Ctx, unit: Unit, *, force_open: bool = False, compact: bool = False
) -> Shown | None:
    if unit.item is None:
        return await walk_shown(c, unit)
    return await item_shown(c, unit, force_open=force_open, compact=compact)


def heading_of(c: Ctx, unit: Unit) -> str | None:
    room = c.rooms.get(unit.room_id, NO_ROOM_WORD) if unit.room_id is not None else NO_ROOM_WORD
    if unit.section == "trouble":
        return f"⚠️ <b>Needs attention · {esc(room)}</b>"
    if unit.section == "rooms":
        return f"<b>{esc(room)}</b>"
    return "<b>Photos</b>" if unit.section == "photos" else None


async def worst_size(c: Ctx, unit: Unit) -> int:
    """The longest this unit can get: its open lines plus a done-by line and a claim line (64-unit names)."""
    shown = await unit_shown(c, unit, force_open=True)
    if shown is None:
        return 0
    lines = shown.lines
    if shown.occ is not None and unit.item is not None:
        lines = [
            *lines,
            done_line(unit.number, shown.plant_name, "photo sent", WORST_NAME, "00:00"),
            claim_line(WORST_NAME, confirmed_only=True),
        ]
    head = heading_of(c, unit) or ""
    return rendered_length("\n".join([head, *lines])) + 2


def weather_line(w: WeatherSummary) -> str:
    parts = [w.condition.value.replace("_", " ").capitalize(), f"{w.max_temperature_c:.0f} °C"]
    if w.low_light_day:
        parts.append("low-light day")
    return ", ".join(parts) + (" (forecast)" if w.is_forecast else "")


async def header_lines(c: Ctx, nudge: Nudge, chat_id: int) -> list[str]:
    content = nudge.content
    assert isinstance(content, CareMessageContent | EveningReminderContent)
    if isinstance(content, EveningReminderContent):
        return [f"🌙 <b>Evening reminder</b> · {fmt_date(content.local_date)}", "Still open today:"]
    lines = [f"🌿 <b>Plant round</b> · {fmt_date(content.local_date)}"]
    if content.weather is not None:
        lines.append(esc(weather_line(content.weather)))
    ctx = ScreenContext(
        actor=c.viewer,
        chat_id=chat_id,
        deps=c.deps,
        now=c.deps.clock.now(),
        today=content.local_date,
    )
    for entry in c.rt.registry.entries("care_message_lines"):
        line = await soft_call("care_message_lines", entry.key, partial(entry.line, ctx), None)
        if line and rendered_length(line) <= CARE_LINE_MAX_UNITS:
            lines.append(line)
    if content.report_line:
        lines.append(esc(content.report_line))
    return lines


async def plan_pages(
    c: Ctx, nudge: Nudge, chat_id: int, units: list[Unit], *, first_page: bool
) -> list[list[Unit]]:
    """Split units into pages by rendered length, each unit at its longest state; nothing is truncated."""
    used = (
        rendered_length("\n".join(await header_lines(c, nudge, chat_id))) + 2 if first_page else 0
    )
    budget = MESSAGE_LIMIT - NOTICE_RESERVE
    pages: list[list[Unit]] = [[]]
    for unit in units:
        size = await worst_size(c, unit)
        if size == 0:
            continue  # its occurrence or plant is gone
        if pages[-1] and (used + size > budget or len(pages[-1]) >= ITEMS_PER_PAGE):
            pages.append([])
            used = 0
        pages[-1].append(unit)
        used += size
    return [p for p in pages if p]


async def undo_rows(c: Ctx, shown: list[Shown]) -> list[tuple[Button, ...]]:
    """Undo for what was completed in the last ten minutes, as far as the Care service lets this member."""
    deps, now = c.deps, c.deps.clock.now()
    out: list[Button] = []
    batches: set[str] = set()
    for s in shown:
        occ = s.occ
        if occ is None or occ.state is not TaskState.done or occ.resolved_at is None:
            continue
        if now - occ.resolved_at >= DEFAULTS.undo_window:
            continue
        if occ.batch_id is not None:
            if occ.batch_id in batches:
                continue
            batches.add(occ.batch_id)
            target = UndoTarget(kind="batch", batch_id=occ.batch_id)
            data = NaUndo(kind="batch", batch=str(occ.batch_id)).pack()
            label = "↩ Undo the batch"
        else:
            ref = (occ.resolved_record or "").split(":", 1)
            if len(ref) != 2 or ref[0] not in ("care", "reading", "growth") or not ref[1].isdigit():
                continue
            target = UndoTarget(kind=ref[0], id=int(ref[1]))
            data = NaUndo(kind=ref[0], target_id=int(ref[1])).pack()
            label = f"↩ Undo {s.unit.number}"
        if await soft_call(
            "undo", "can_undo", partial(deps.care.can_undo, c.viewer, target), False
        ):
            out.append(Button(label=label, callback_data=data))
    out = out[:UNDO_BUTTONS_MAX]
    return [tuple(out[i : i + 2]) for i in range(0, len(out), 2)]


def chunk(buttons: list[Button], size: int) -> list[tuple[Button, ...]]:
    return [tuple(buttons[i : i + size]) for i in range(0, len(buttons), size)]


async def care_page(
    c: Ctx,
    nudge: Nudge,
    chat_id: int,
    page_no: int,
    pinned: frozenset[OccurrenceId],
    *,
    compact: bool = False,
    notice: str | None = None,
) -> View:
    """One page of a care message or reminder, from the occurrences pinned to it. Never re-splits."""
    content = nudge.content
    assert isinstance(content, CareMessageContent | EveningReminderContent)
    units = [u for u in units_of(content) if u.ids and u.ids[0] in pinned]
    shown = [s for s in [await unit_shown(c, u, compact=compact) for u in units] if s is not None]
    lines: list[str] = []
    if notice:
        lines += [esc(notice), ""]
    if page_no == 1:
        lines += await header_lines(c, nudge, chat_id)
        lines.append("")
    last: str | None = None
    for s in shown:
        head = None if compact else heading_of(c, s.unit)
        if head is not None and head != last:
            lines.append(head)
        last = head if head is not None else last
        lines += s.lines
    buttons = [
        Button(
            label=f"{s.unit.number} {TASK_MARK[s.occ.kind]}",
            callback_data=NaItem(occurrence_id=s.occ.id).pack(),
        )
        for s in shown
        if s.occ is not None and s.is_open
    ]
    rows = chunk(buttons, ITEM_BUTTONS_PER_ROW)
    for s in shown:
        if s.unit.link is not None and s.is_open and c.rt.registry.screen("soil_walk") is not None:
            room = (
                c.rooms.get(s.unit.room_id, NO_ROOM_WORD)
                if s.unit.room_id is not None
                else NO_ROOM_WORD
            )
            rows.append(
                (
                    screen_button(
                        c.rt.registry,
                        f"🧭 Soil walk · {room}",
                        "soil_walk",
                        SoilWalkParams(room_id=s.unit.room_id),
                    ),
                )
            )
    waterings = [s for s in shown if s.occ is not None and s.is_open and s.occ.kind in WATERINGS]
    if len(waterings) >= MIN_BULK:
        rows.append(
            (
                Button(
                    label=f"💧 Mark {len(waterings)} waterings done",
                    intent=ButtonIntent.done,
                    callback_data=NaBulk(act="ask").pack(),
                ),
            )
        )
    rows += await undo_rows(c, shown)
    url = app_url(c.deps.settings)
    if url is not None and page_no == 1:
        rows.append((Button(label="📱 Open app", web_app=url),))
    return View(text="\n".join(lines).rstrip(), rows=tuple(rows), back=False)


def ack_button(nudge_id: NudgeId) -> Button:
    return Button(
        label="👍 Acknowledge",
        intent=ButtonIntent.main,
        callback_data=NaAck(nudge_id=nudge_id).pack(),
    )

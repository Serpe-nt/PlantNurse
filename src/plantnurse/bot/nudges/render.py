"""Care messages and evening reminders: units, item lines, pages and their keyboards (nudges.md section 6).

Everything shown comes from the current state of the occurrence, the plant and the claim, read through the
protocols at render time; the nudge content only says which items belong to which message. Nothing here
decides care: the advice, the technique and the evidence lines are the Engine's and the CareAdvisor's words.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import Literal
from zoneinfo import ZoneInfo

from plantnurse.bot.nudges.cadence import answer_key
from plantnurse.bot.nudges.callbacks import NaAck, NaBulk, NaCad, NaItem, NaMore, NaUndo
from plantnurse.bot.nudges.constants import (
    ITEM_BUTTONS_PER_ROW,
    ITEMS_PER_PAGE,
    MIN_BULK,
    NOTICE_RESERVE,
    QUESTIONS_PER_PAGE,
    TRANSLATION_PER,
    TRANSLATION_PLUS,
    TRANSLATION_RATIO,
    UNDO_BUTTONS_MAX,
    WORST_NAME,
)
from plantnurse.bot.nudges.copy import COPY, EN
from plantnurse.bot.nudges.runtime import Nudges
from plantnurse.bot.screens import soft_call
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.chores import chore_word
from plantnurse.bot.ui.constants import CARE_LINE_MAX_UNITS
from plantnurse.bot.ui.copy import COPY as UI
from plantnurse.bot.ui.copy import (
    estimate_word,
    no_room_word,
    status_word,
    task_in_sentence,
    task_word,
)
from plantnurse.bot.ui.estimates import reading_decides
from plantnurse.bot.ui.links import app_url
from plantnurse.bot.ui.text import MESSAGE_LIMIT, esc, rendered_length
from plantnurse.bot.ui.theme import MORE_MARK, TASK_MARK, fmt_time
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
from plantnurse.domain.care_advisor import CheckWording
from plantnurse.domain.engine import GuardedAdvice
from plantnurse.domain.enums import (
    ChoreCadence,
    ClaimState,
    GrowingMedium,
    Language,
    PlantStatus,
    TaskKind,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.errors import NotFound
from plantnurse.domain.ids import MemberId, NudgeId, OccurrenceId, PlantId, RoomId
from plantnurse.domain.light_weather import WeatherSummary
from plantnurse.domain.nudges import (
    CadenceQuestion,
    CareItem,
    CareMessageContent,
    EveningReminderContent,
    MoreLink,
    Nudge,
    NudgePage,
    SoilWalkLink,
)
from plantnurse.domain.services import Occurrence, Plant, UndoTarget
from plantnurse.i18n import fmt_date, fmt_number, labelled_estimate

OPEN = (TaskState.open, TaskState.snoozed)
WATERINGS = (TaskKind.water, TaskKind.refill)
ADVISED = (TaskKind.water, TaskKind.refill, TaskKind.check, TaskKind.reservoir_check)
PHRASED = (  # the kinds with a phrase of their own in the catalog ("phrase.<kind>"); the rest use their task word
    TaskKind.rotate,
    TaskKind.photo_request,
    TaskKind.intake_question,
    TaskKind.follow_up,
    TaskKind.rescue_checkpoint,
    TaskKind.water_change,
    TaskKind.refill,
    TaskKind.reservoir_check,
)
QUESTIONS = (
    TaskKind.follow_up,
)  # their phrase is a question: it ends with its own mark, not a full stop


@dataclass(frozen=True)
class Unit:
    """One thing on a page: a numbered item, a soil-walk link, or a More link; the last two pin all their occurrences."""

    section: Literal["trouble", "rooms", "walk", "photos"]
    room_id: RoomId | None
    number: int | None = None
    item: CareItem | None = None
    link: SoilWalkLink | None = None
    more: MoreLink | None = None  # a plant's items past the cap, behind one button

    @property
    def ids(self) -> tuple[OccurrenceId, ...]:
        if self.item is not None:
            return (self.item.occurrence_id,)
        if self.more is not None:
            return tuple(i.occurrence_id for i in self.more.items)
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
    count: int = 0  # a More link: the items still open behind it
    slack: int = (
        0  # units a translation may still add to this unit's lines (a reader in another language)
    )
    medium: GrowingMedium | None = None  # the plant's, for the words of a check


def lead(number: int | None) -> str:
    """The "3. " in front of a numbered item; items behind a More button have none."""
    return f"{number}. " if number is not None else ""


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
            for link in getattr(group, "more", ()):  # not numbered
                units.append(Unit(section, group.room_id, more=link))  # type: ignore[attr-defined]
    for link in walks:
        units.append(Unit("walk", link.room_id, link=link))
    for item in photos:
        number += 1
        units.append(Unit("photos", item.room_id, number, item=item))
    return units


def unit_of(units: list[Unit], occurrence_id: OccurrenceId) -> Unit | None:
    return next((u for u in units if occurrence_id in u.ids), None)


class Lookups:
    """What a render reads from the services, kept for the life of one build (or one redraw of several
    copies): an occurrence, a plant, its advice and check wording are each fetched once, so sizing a page and
    drawing it share the work. A new build starts with a new one: nothing here outlives a change."""

    def __init__(self) -> None:
        self.occs: dict[OccurrenceId, Occurrence | NotFound] = {}
        self.plants: dict[PlantId, Plant | NotFound] = {}
        self.active: dict[PlantId, Plant] | None = None  # one Inventory.plants() for all of them
        self.advice: dict[
            tuple[PlantId, Language], GuardedAdvice
        ] = {}  # one reader's language each:
        self.wording: dict[tuple[PlantId, Language], CheckWording | None] = {}  # copies share this
        self.rooms: dict[RoomId, str] | None = None
        self.zone: str | None = None


class Ctx:
    """What one render needs: the viewer, the household zone, room names and a name cache."""

    def __init__(
        self,
        rt: Nudges,
        viewer: Actor,
        zone: str,
        rooms: dict[RoomId, str],
        *,
        reminder: bool,
        look: Lookups | None = None,
        lang: Language = Language.en,
    ) -> None:
        self.rt, self.viewer, self.zone, self.rooms, self.reminder = (
            rt,
            viewer,
            zone,
            rooms,
            reminder,
        )
        self.lang = lang  # the language of the member this copy is drawn for
        self.look = look or Lookups()
        self._names: dict[MemberId, str] = {}

    async def occ(self, occurrence_id: OccurrenceId) -> Occurrence:
        found = self.look.occs.get(occurrence_id)
        if found is None:
            try:
                found = await self.deps.tasks.get(occurrence_id)
            except NotFound as exc:
                found = exc
            self.look.occs[occurrence_id] = found
        if isinstance(found, NotFound):
            raise found
        return found

    async def plant(self, plant_id: PlantId) -> Plant:
        look = self.look
        found = look.plants.get(plant_id)
        if found is None:
            if look.active is None:  # the first plant asked for loads every active one in one call
                look.active = {p.id: p for p in await self.deps.inventory.plants()}
            found = look.active.get(plant_id)
            if found is None:  # archived, or gone
                try:
                    found = await self.deps.inventory.plant(plant_id)
                except NotFound as exc:
                    found = exc
            look.plants[plant_id] = found
        if isinstance(found, NotFound):
            raise found
        return found

    async def advice(self, plant_id: PlantId) -> GuardedAdvice:
        key = (plant_id, self.lang)
        if key not in self.look.advice:
            self.look.advice[key] = await self.deps.engine.guarded_advice(plant_id, lang=self.lang)
        return self.look.advice[key]

    async def wording(self, plant_id: PlantId) -> CheckWording | None:
        key = (plant_id, self.lang)
        if key not in self.look.wording:
            self.look.wording[key] = await self.deps.care_advisor.check_wording(
                plant_id, lang=self.lang
            )
        return self.look.wording[key]

    @property
    def deps(self) -> BotDeps:
        return self.rt.deps

    async def who(self, member_id: MemberId | None) -> str:
        if member_id is None:
            return COPY.t(self.lang, "word.the_app")
        if member_id not in self._names:
            self._names[member_id] = (await self.deps.users.member(member_id)).display_name
        return self._names[member_id]


async def make_ctx(
    rt: Nudges,
    viewer: Actor,
    *,
    reminder: bool = False,
    look: Lookups | None = None,
    lang: Language | None = None,
) -> Ctx:
    """The context of one copy: the viewer decides the language, never whoever made the change."""
    look = look or Lookups()
    if look.rooms is None:
        look.rooms = {r.id: r.name for r in await rt.deps.inventory.rooms()}
        look.zone = await rt.zone()
    assert look.zone is not None
    lang = lang or await rt.language(viewer)
    return Ctx(rt, viewer, look.zone, look.rooms, reminder=reminder, look=look, lang=lang)


def labelled(lang: Language, text: str) -> str:
    """The text as an estimate, once: the engine's and the care advisor's own wording may already say so.

    shortcut: this reads the text for the estimate word (i18n.md 3.6 would have a code); the real engine labels
    its estimates itself, and the existing English tests feed unlabelled and labelled text through here.
    """
    return text if estimate_word(lang) in text.lower() else labelled_estimate(lang, text)


def estimate_sentence(text: str, lang: Language = EN) -> str:
    text = text.rstrip(". ")
    text = text[:1].upper() + text[1:]  # it follows the fact's own sentence
    return labelled(lang, text)


def technique_text(advice: GuardedAdvice, lang: Language = EN) -> str:
    """The technique, labelled as an estimate once."""
    technique = advice.technique or ""
    return labelled(lang, technique) if advice.estimate_flags else technique


def evidence_line(advice: GuardedAdvice, lang: Language = EN) -> str | None:
    """The newest fact and the first estimate, apart: facts as told, estimates labelled."""
    parts = [e.summary.rstrip(". ") + "." for e in advice.evidence[:1]]
    if not reading_decides(advice):  # a ready reading replaces the estimate made before it
        parts += [estimate_sentence(e.summary, lang) + "." for e in advice.estimates[:1]]
    return " ".join(parts) or None


def slack_of(lang: Language, text: str) -> int:
    """What a text may still grow by: a model-written text with no translation yet counts as the most a
    translation may be, 1.5 times its length plus 40 units (i18n.md 5.10). English readers: nothing."""
    if lang is Language.en or not text:
        return 0
    size = rendered_length(esc(text))
    return (
        (size * TRANSLATION_RATIO + TRANSLATION_PER - 1) // TRANSLATION_PER
        + TRANSLATION_PLUS
        - size
    )


def done_line(
    lang: Language, number: int | None, name: str, verb: str, who: str, at: str | None
) -> str:
    if at:
        return COPY.t(
            lang,
            "item.done_by_at",
            lead=lead(number),
            name=esc(name),
            verb=COPY.t(lang, f"verb.{verb}"),
            who=esc(who),
            at=at,
        )
    return COPY.t(
        lang,
        "item.done_by",
        lead=lead(number),
        name=esc(name),
        verb=COPY.t(lang, f"verb.{verb}"),
        who=esc(who),
    )


def claim_core(lang: Language, who: str, *, confirmed_only: bool) -> str:
    """The claim in words, without the arrow that leads it on a page."""
    return COPY.t(lang, "claim.unconfirmed" if confirmed_only else "claim.active", who=esc(who))


def claim_line(lang: Language, who: str, *, confirmed_only: bool) -> str:
    return f"   ↳ {claim_core(lang, who, confirmed_only=confirmed_only)}"


async def claim_core_of(c: Ctx, occ: Occurrence) -> str | None:
    claim = occ.claim
    if claim is None or claim.state is ClaimState.released:
        return None
    who = await c.who(claim.member_id)
    return claim_core(c.lang, who, confirmed_only=claim.state is ClaimState.expired_unconfirmed)


VERBS = ("done", "checked", "photo")  # the done-by verbs, by their catalog names


def verb_of(occ: Occurrence) -> str:
    if occ.response is TaskResponse.reading:
        return "checked"
    return "photo" if occ.response is TaskResponse.photo_sent else "done"


def phrase_of(lang: Language, kind: TaskKind, medium: GrowingMedium | None = None) -> str:
    """What the task is, in words and with no closing mark: its own phrase, else its task word in a sentence."""
    if kind is TaskKind.water or kind in PHRASED:
        return COPY.t(lang, f"phrase.{kind.value}")
    return task_in_sentence(lang, kind, medium)


def stop_of(kind: TaskKind) -> str:
    return "" if kind in QUESTIONS else "."


async def head_phrase(c: Ctx, occ: Occurrence, plant: Plant) -> tuple[str, list[str], int]:
    """The task in words, the extra lines under it (evidence, holds, alerts), and the room a translation
    may still need on them."""
    kind, lang = occ.kind, c.lang
    extras: list[str] = []
    if kind not in ADVISED or plant.archived_at is not None:  # an archived plant has no advice
        return phrase_of(lang, kind, plant.medium) + stop_of(kind), extras, 0
    advice = await c.advice(plant.id)
    if kind is TaskKind.water or kind in PHRASED:
        text = phrase_of(lang, kind)
    else:
        wording = await c.wording(plant.id)
        bark = "_bark" if plant.medium is GrowingMedium.bark else ""
        short = (
            wording.short[:1].lower() + wording.short[1:]
            if wording is not None
            else COPY.t(lang, f"phrase.check_fallback{bark}")
        )
        text = COPY.t(lang, f"phrase.check{bark}", short=esc(short))
    text += stop_of(kind)
    slack = 0
    if kind in WATERINGS and advice.technique:
        text += f" {esc(technique_text(advice, lang))}"
        slack += slack_of(lang, technique_text(advice, lang))
    line = evidence_line(advice, lang)
    if line is not None:
        extras.append(f"   {esc(line)}")
    holds = [h.reason for h in advice.holds if h.kind == "water" and kind in WATERINGS]
    extras += [f"   ⏸ {esc(reason)}" for reason in holds]
    slack += sum(slack_of(lang, reason) for reason in holds)
    extras += [f"   ⚠️ {esc(s)}" for s in dict.fromkeys(a.summary for a in advice.alerts)]
    return text, extras, slack


async def item_shown(
    c: Ctx, unit: Unit, *, force_open: bool = False, compact: bool = False
) -> Shown | None:
    """An item as it stands now; None when its occurrence or plant is gone (left out when rendering)."""
    assert unit.item is not None
    try:
        occ = await c.occ(unit.item.occurrence_id)
        plant = await c.plant(unit.item.plant_id)
    except NotFound:
        return None
    n, name = unit.number, plant.nickname
    shown = Shown(unit, [], occ, name, medium=plant.medium)
    lang = c.lang
    if occ.state is TaskState.done and not force_open:
        who = await c.who(occ.resolved_by)
        at = None if compact or occ.resolved_at is None else fmt_time(occ.resolved_at, c.zone)
        shown.lines = [done_line(lang, n, name, verb_of(occ), who, at)]
        return shown
    if occ.state in (TaskState.cancelled, TaskState.superseded) and not force_open:
        shown.lines = [COPY.t(lang, "item.gone", lead=lead(n), name=esc(name))]
        return shown
    shown.is_open = occ.state in OPEN
    suffix = (
        f" ({status_word(lang, plant.status)})" if plant.status is not PlantStatus.healthy else ""
    )
    claim = await claim_core_of(c, occ)
    if compact:
        state = claim if claim else phrase_of(lang, occ.kind, plant.medium)
        shown.lines = [COPY.t(lang, "item.compact", lead=lead(n), name=esc(name), state=state)]
        return shown
    phrase, extras, shown.slack = await head_phrase(c, occ, plant)
    shown.lines = [
        COPY.t(
            lang,
            "item.open",
            lead=lead(n),
            mark=TASK_MARK[occ.kind],
            name=esc(name),
            suffix=suffix,
            phrase=phrase,
        ),
        *extras,
    ]
    today = c.deps.clock.now().astimezone(ZoneInfo(c.zone)).date()
    if (
        occ.state is TaskState.snoozed
        and occ.snoozed_until is not None
        and occ.snoozed_until > today
    ):
        shown.lines.append(COPY.t(lang, "item.snoozed", date=fmt_date(lang, occ.snoozed_until)))
    if claim is not None:
        shown.lines.append(f"   ↳ {claim}")
    return shown


async def walk_shown(c: Ctx, unit: Unit) -> Shown | None:
    assert unit.link is not None
    total = left = 0
    for oid in unit.link.occurrence_ids:
        try:
            occ = await c.occ(oid)
        except NotFound:
            continue
        if occ.state in (TaskState.cancelled, TaskState.superseded):
            continue  # withdrawn (an archived plant): never checked, so not part of "all checked"
        total += 1
        left += occ.state in OPEN
    if not total:
        return None
    room = room_name(c, unit.room_id)
    if not left:  # a finished walk keeps its pinned link, in the done form
        return Shown(
            unit, [COPY.t(c.lang, "walk.done", room=esc(room), total=total)], None, "", False
        )
    text = COPY.n(c.lang, "walk.line", left, room=esc(room))
    if left < total:
        text += COPY.t(c.lang, "walk.checked", done=total - left, total=total)
    return Shown(unit, [text], None, "", left > 0)


async def more_shown(c: Ctx, unit: Unit, *, force_open: bool = False) -> Shown | None:
    """The line for a plant's More button; force_open sizes the longest form."""
    assert unit.more is not None
    total = left = done = 0
    for item in unit.more.items:
        try:
            occ = await c.occ(item.occurrence_id)
        except NotFound:
            continue
        total += 1
        left += occ.state in OPEN
        done += occ.state is TaskState.done
    try:
        name = (await c.plant(unit.more.plant_id)).nickname
    except NotFound:
        return None
    if not total:
        return None
    if force_open:  # the longest form: withdrawn ones behind it, some done
        total, left, done = max(total, 2), 0, 1
    if left == 0 and done == total:
        text = COPY.n(c.lang, "more.all_done", total, name=esc(name))
    elif left == 0:  # withdrawn items were never done: say so, and count only the done ones
        text = COPY.n(c.lang, "more.gone", total - done, mark=MORE_MARK, name=esc(name))
        if done:
            text += COPY.t(c.lang, "more.done_of", done=done, total=total)
    else:
        text = COPY.n(c.lang, "more.open", left, mark=MORE_MARK, name=esc(name))
        if done:
            text += COPY.t(c.lang, "more.done_of", done=done, total=total)
    if force_open:
        left = 1  # sized as the gone form, drawn as an open line's keyboard
    return Shown(unit, [text], None, name, left > 0, left)


async def unit_shown(
    c: Ctx, unit: Unit, *, force_open: bool = False, compact: bool = False
) -> Shown | None:
    if unit.more is not None:
        return await more_shown(c, unit, force_open=force_open)
    if unit.item is None:
        return await walk_shown(c, unit)
    return await item_shown(c, unit, force_open=force_open, compact=compact)


@dataclass(frozen=True)
class QuestionShown:
    """A cadence question as it stands now: asked, or answered (answer is the code that was given)."""

    plant_id: PlantId
    kind: TaskKind
    name: str
    answer: str | None
    label: str  # "" for a lone question, else "Q1" or "П1" (it tells the buttons of two apart)
    lang: Language = EN

    @property
    def line(self) -> str:
        who = f"{esc(chore_word(self.kind, self.lang).capitalize())} ({esc(self.name)})"
        lead = f"{self.label} " if self.label else ""
        if self.answer:
            text = COPY.t(
                self.lang, "cadence.answered", who=who, said=said_word(self.lang, self.answer)
            )
        else:
            text = COPY.t(self.lang, "cadence.ask", who=who)
        return f"{lead}{TASK_MARK[self.kind]} {text}"


ANSWERS = ("keep", "half", "stop")  # the answers to a cadence question, as their buttons carry them


def said_word(lang: Language, answer: str | None) -> str:
    """What an answered question says it was answered with; an answer the bot does not know says "answered"."""
    return COPY.t(lang, f"cadence.said.{answer if answer in ANSWERS else 'other'}")


def room_name(c: Ctx, room_id: RoomId | None) -> str:
    return (
        c.rooms.get(room_id, no_room_word(c.lang)) if room_id is not None else no_room_word(c.lang)
    )


async def answered_code(rt: Nudges, plant_id: PlantId, kind: TaskKind) -> str | None:
    """The answer given to a plant's cadence question of this kind; one answer shows in every copy."""
    async with rt.container.db.session() as session:
        found = await rt.deps.state.get(session, answer_key(plant_id, kind))
    # the engine's flag is the truth: a claim it never saw (a crash before its write) is no answer
    try:
        if not await rt.deps.engine.cadence_answered(plant_id, kind):
            return None
        if isinstance(found, str):
            return found
        # an answer given on the Chores screen is the engine's alone: its cadence says which one it was
        set_to = (await rt.deps.engine.chore_cadences(plant_id)).get(kind)
    except NotFound:
        return None
    return {ChoreCadence.half: "half", ChoreCadence.stopped: "stop"}.get(
        set_to or ChoreCadence.normal, "keep"
    )


async def question_items(
    c: Ctx, nudge: Nudge, questions: tuple[CadenceQuestion, ...]
) -> list[QuestionShown]:
    """These cadence questions as they stand now; one whose plant is gone or archived is left out.

    A plant added after the message was made is a different plant that reuses a purged one's ID: its
    question is not shown either.
    """
    found: list[tuple[PlantId, TaskKind, str, str | None]] = []
    for q in questions:
        try:
            plant = await c.plant(q.plant_id)
        except NotFound:
            continue
        if plant.archived_at is None and plant.added_at <= nudge.created_at:
            found.append(
                (q.plant_id, q.kind, plant.nickname, await answered_code(c.rt, q.plant_id, q.kind))
            )
    many = len(found) > 1
    return [
        QuestionShown(p, k, n, a, COPY.t(c.lang, "cadence.q", n=i) if many else "", c.lang)
        for i, (p, k, n, a) in enumerate(found, 1)
    ]


async def question_sizes(
    c: Ctx, nudge: Nudge, questions: tuple[CadenceQuestion, ...]
) -> list[tuple[CadenceQuestion, int]]:
    """Each question that will be shown, with the longest it can get: asked or answered, a 64-unit name."""
    shown = await question_items(c, nudge, questions)
    wanted = {(q.plant_id, q.kind) for q in shown}
    sizes: list[tuple[CadenceQuestion, int]] = []
    for q in (q for q in questions if (q.plant_id, q.kind) in wanted):
        worst = [
            QuestionShown(
                q.plant_id, q.kind, WORST_NAME, a, COPY.t(c.lang, "cadence.q", n=99), c.lang
            ).line
            for a in (None, *ANSWERS, "other")
        ]
        sizes.append((q, max(rendered_length(line) for line in worst) + 1))
    return sizes


def question_rows(shown: list[QuestionShown], lang: Language = EN) -> list[tuple[Button, ...]]:
    """Keep / Half as often on one row, Stop for this plant under it, for each question still open."""
    rows: list[tuple[Button, ...]] = []
    for q in shown:
        if q.answer is not None:
            continue
        lead = f"{q.label} " if q.label else ""

        def button(label: str, act: str, q: QuestionShown = q, lead: str = lead) -> Button:
            data = NaCad(plant_id=q.plant_id, kind=q.kind.value, act=act).pack()
            return Button(label=f"{lead}{label}", callback_data=data)

        rows.append(
            (button(COPY.t(lang, "btn.keep"), "keep"), button(COPY.t(lang, "btn.half"), "half"))
        )
        rows.append((button(COPY.t(lang, "btn.stop"), "stop"),))
    return rows


def heading_of(c: Ctx, unit: Unit) -> str | None:
    room = room_name(c, unit.room_id)
    if unit.section == "trouble":
        return COPY.t(c.lang, "head.trouble", room=esc(room))
    if unit.section == "rooms":
        return f"<b>{esc(room)}</b>"
    return COPY.t(c.lang, "head.photos") if unit.section == "photos" else None


async def worst_size(c: Ctx, unit: Unit) -> int:
    """The longest this unit can get: its open lines plus a done-by line and a claim line (64-unit names)."""
    shown = await unit_shown(c, unit, force_open=True)
    if shown is None:
        return 0
    lines = shown.lines
    if shown.occ is not None and unit.item is not None:
        lines = [  # a done-by line and a claim line may be added later: the longest of each
            *lines,
            max(
                (
                    done_line(c.lang, unit.number, shown.plant_name, v, WORST_NAME, "00:00")
                    for v in VERBS
                ),
                key=rendered_length,
            ),
            max(
                (claim_line(c.lang, WORST_NAME, confirmed_only=only) for only in (True, False)),
                key=rendered_length,
            ),
        ]
    head = heading_of(c, unit) or ""
    return rendered_length("\n".join([head, *lines])) + 2 + shown.slack


def weather_line(w: WeatherSummary, lang: Language = EN) -> str:
    parts = [
        COPY.t(lang, f"weather.{w.condition.value}"),
        f"{fmt_number(lang, w.max_temperature_c, 0)} °C",
    ]
    if w.low_light_day:
        parts.append(COPY.t(lang, "weather.low_light"))
    return ", ".join(parts) + (COPY.t(lang, "weather.forecast") if w.is_forecast else "")


async def header_lines(c: Ctx, nudge: Nudge, chat_id: int) -> list[str]:
    content = nudge.content
    assert isinstance(content, CareMessageContent | EveningReminderContent)
    lang, date = c.lang, fmt_date(c.lang, content.local_date)
    if isinstance(content, EveningReminderContent):
        return [COPY.t(lang, "head.reminder", date=date), COPY.t(lang, "head.reminder_sub")]
    lines = [COPY.t(lang, "head.round", date=date)]
    if content.weather is not None:
        lines.append(esc(weather_line(content.weather, lang)))
    ctx = ScreenContext(
        actor=c.viewer,
        chat_id=chat_id,
        deps=c.deps,
        now=c.deps.clock.now(),
        today=content.local_date,
        lang=lang,
    )
    for entry in c.rt.registry.entries("care_message_lines"):
        line = await soft_call("care_message_lines", entry.key, partial(entry.line, ctx), None)
        if line and rendered_length(line) <= CARE_LINE_MAX_UNITS:
            lines.append(line)
    if (
        content.report_month
    ):  # the line is drawn from the month in the reader's language, never the stored one
        lines.append(COPY.t(lang, "head.report"))
    return lines


Planned = tuple[
    list[Unit], tuple[CadenceQuestion, ...]
]  # one page: its units, its cadence questions


async def plan_pages(
    c: Ctx,
    nudge: Nudge,
    chat_id: int,
    units: list[Unit],
    *,
    first_page: bool,
    questions: tuple[CadenceQuestion, ...] = (),
) -> list[Planned]:
    """Split units into pages by rendered length, each unit at its longest state; nothing is truncated.

    The cadence questions follow the walk: as many as fit go on the last page, the rest on pages of
    their own, each within the text budget and QUESTIONS_PER_PAGE (so a page stays within 100 buttons).
    """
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
    result = [p for p in pages if p] or [[]]  # an empty last page still holds the questions
    sizes = await question_sizes(c, nudge, questions)
    asked: list[list[CadenceQuestion]] = [[] for _ in result]
    index = 0
    while index < len(sizes):
        total = 2  # the blank line before the questions
        page = asked[-1]
        while (
            index < len(sizes)
            and len(page) < QUESTIONS_PER_PAGE
            and (used + total + sizes[index][1] <= budget or (used == 0 and not page))
        ):
            page.append(sizes[index][0])
            total += sizes[index][1]
            index += 1
        if index < len(sizes):  # the rest go on a page of their own
            result.append([])
            asked.append([])
            used = 0
    planned = [(page, tuple(on)) for page, on in zip(result, asked, strict=True)]
    return [p for p in planned if p[0] or p[1]]


async def undo_rows(c: Ctx, shown: list[Shown]) -> list[tuple[Button, ...]]:
    """Undo for what was completed in the last ten minutes, as far as the Care service lets this member."""
    deps, now = c.deps, c.deps.clock.now()
    out: list[Button] = []
    batches: set[str] = set()
    records: set[tuple[str, int]] = set()  # one care entry can resolve several shown items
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
            label = COPY.t(c.lang, "undo.batch")
        else:
            ref = (occ.resolved_record or "").split(":", 1)
            if len(ref) != 2 or ref[0] not in ("care", "reading", "growth") or not ref[1].isdigit():
                continue
            if (ref[0], int(ref[1])) in records:
                continue
            records.add((ref[0], int(ref[1])))
            target = UndoTarget(kind=ref[0], id=int(ref[1]))
            data = NaUndo(kind=ref[0], target_id=int(ref[1])).pack()
            label = (
                COPY.t(c.lang, "undo.n", n=s.unit.number)
                if s.unit.number is not None
                else COPY.t(c.lang, "undo.task", task=task_in_sentence(c.lang, occ.kind, s.medium))
            )
        if await soft_call(
            "undo", "can_undo", partial(deps.care.can_undo, c.viewer, target), False
        ):
            out.append(Button(label=label, callback_data=data))
    out = out[:UNDO_BUTTONS_MAX]
    return [tuple(out[i : i + 2]) for i in range(0, len(out), 2)]


def item_button(s: Shown, lang: Language = EN) -> Button:
    """Number and mark on a page; the items behind a More button have no number, so the task's word."""
    assert s.occ is not None
    label = (
        f"{s.unit.number} {TASK_MARK[s.occ.kind]}"
        if s.unit.number is not None
        else f"{TASK_MARK[s.occ.kind]} {task_word(lang, s.occ.kind, s.medium)}"
    )
    return Button(label=label, callback_data=NaItem(occurrence_id=s.occ.id).pack())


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
    questions: tuple[CadenceQuestion, ...] = (),
) -> View:
    """One page of a care message or reminder, from the occurrences pinned to it. Never re-splits.

    questions: the cadence questions this page carries, after the room walk.
    """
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
    asked = await question_items(c, nudge, questions)
    if asked:
        lines += ["", *[q.line for q in asked]]
    buttons = [item_button(s, c.lang) for s in shown if s.occ is not None and s.is_open]
    rows = chunk(buttons, ITEM_BUTTONS_PER_ROW)
    for s in shown:
        if s.unit.link is not None and s.is_open and c.rt.registry.screen("soil_walk") is not None:
            room = room_name(c, s.unit.room_id)
            rows.append(
                (
                    screen_button(
                        c.rt.registry,
                        COPY.t(c.lang, "btn.soil_walk", room=room),
                        "soil_walk",
                        SoilWalkParams(room_id=s.unit.room_id),
                    ),
                )
            )
    for s in shown:
        if s.unit.more is not None and s.is_open:
            data = NaMore(plant_id=s.unit.more.plant_id, act="open").pack()
            rows.append(
                (
                    Button(
                        label=COPY.t(
                            c.lang, "more.button", mark=MORE_MARK, name=s.plant_name, count=s.count
                        ),
                        callback_data=data,
                    ),
                )
            )
    waterings = [s for s in shown if s.occ is not None and s.is_open and s.occ.kind in WATERINGS]
    if len(waterings) >= MIN_BULK:
        rows.append(
            (
                Button(
                    label=COPY.n(c.lang, "btn.bulk", len(waterings)),
                    intent=ButtonIntent.done,
                    callback_data=NaBulk(act="ask").pack(),
                ),
            )
        )
    rows += question_rows(asked, c.lang)
    rows += await undo_rows(c, shown)
    url = app_url(c.deps.settings)
    if url is not None and page_no == 1:
        rows.append((Button(label=UI.t(c.lang, "nav.open_app"), web_app=url),))
    return View(text="\n".join(lines).rstrip(), rows=tuple(rows), back=False)


def more_items(
    content: CareMessageContent | EveningReminderContent,
    pinned: frozenset[OccurrenceId],
    plant_id: PlantId,
) -> list[CareItem]:
    """The items of a plant's More link that are pinned to this page, exactly."""
    for unit in units_of(content):
        if unit.more is not None and unit.more.plant_id == plant_id:
            return [i for i in unit.more.items if i.occurrence_id in pinned]
    return []


async def more_view(
    c: Ctx,
    nudge: Nudge,
    page: NudgePage,
    plant_id: PlantId,
    *,
    compact: bool = False,
    notice: str | None = None,
) -> View | None:
    """The list a More button opens: its items with their current state, each with its sheet button.

    None when none of its items is left (a purged plant, withdrawn tasks): the caller shows the page itself.
    """
    content = nudge.content
    assert isinstance(content, CareMessageContent | EveningReminderContent)
    items = more_items(content, frozenset(page.occurrence_ids), plant_id)
    units = [Unit("rooms", i.room_id, item=i) for i in items]
    shown = [s for s in [await unit_shown(c, u, compact=compact) for u in units] if s is not None]
    if not shown:
        return None
    lines = [esc(notice), ""] if notice else []
    lines.append(COPY.t(c.lang, "more.title", mark=MORE_MARK, name=esc(shown[0].plant_name)))
    for s in shown:
        lines += s.lines
    buttons = [item_button(s, c.lang) for s in shown if s.occ is not None and s.is_open]
    rows = chunk(buttons, 2)
    rows += await undo_rows(c, shown)
    back = NaMore(plant_id=plant_id, act="back").pack()
    rows.append((Button(label=UI.t(c.lang, "nav.back"), callback_data=back),))
    return View(text="\n".join(lines), rows=tuple(rows), back=False)


def ack_button(nudge_id: NudgeId, lang: Language = EN) -> Button:
    return Button(
        label=COPY.t(lang, "btn.ack"),
        intent=ButtonIntent.main,
        callback_data=NaAck(nudge_id=nudge_id).pack(),
    )

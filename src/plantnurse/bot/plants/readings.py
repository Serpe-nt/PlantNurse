"""Soil readings: the check screen, the per-room soil walk, Watered and Undo (brief steps 3 and 4).

The question and the three answers come from the care advisor's check wording; nothing here words a
check. A reading records only a reading. A ready reading that opens a watering gets a separate Watered.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from plantnurse.bot.plants.callbacks import (
    AnotherCb,
    CheckCb,
    ReadCb,
    ReadOccCb,
    UndoCb,
    WateredCb,
    WateredTooCb,
)
from plantnurse.bot.plants.common import (
    FlowStore,
    advice_lines,
    markers,
    member_name,
    message_id_of,
    op_id,
    set_marker,
)
from plantnurse.bot.plants.copy import COPY
from plantnurse.bot.ui.callbacks import screen_button, screen_callback
from plantnurse.bot.ui.copy import line
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.paging import Page, page_row
from plantnurse.bot.ui.text import esc, rendered_length
from plantnurse.bot.ui.theme import fmt_time
from plantnurse.config import DEFAULTS
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    Button,
    ButtonIntent,
    CheckSoilParams,
    Screen,
    ScreenContext,
    SoilWalkParams,
    View,
)
from plantnurse.domain.care_advisor import CheckWording
from plantnurse.domain.enums import (
    CareKind,
    Language,
    ReadingLevel,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.errors import Refused
from plantnurse.domain.services import (
    AdviceChanged,
    AlreadyResolved,
    CareInput,
    Completed,
    CompletionInput,
    Occurrence,
    Plant,
    Reading,
    ReadingInput,
    UndoResult,
    UndoTarget,
)
from plantnurse.i18n import fmt_date

logger = logging.getLogger(__name__)
OPEN = (TaskState.open, TaskState.snoozed)
WATERINGS = (TaskKind.water, TaskKind.refill)


@dataclass
class Recorded:
    """What a plant's marker says was just recorded, checked against the services."""

    reading: Reading | None
    label: str
    can_undo: bool
    watering: Occurrence | None  # the must-do watering a ready reading opened, while still open
    care_id: int | None  # the watering recorded from here
    can_undo_care: bool
    stale: dict[str, Any] | None


def marker_value(ctx: ScreenContext, **fields: Any) -> dict[str, Any]:
    """A marker: what was recorded and when, so it lapses with the undo window."""
    return {
        "at": ctx.now.isoformat(),
        "reading_id": None,
        "watering_id": None,
        "care_id": None,
        "stale": None,
        **fields,
    }


async def recorded(
    ctx: ScreenContext, plant: Plant, wording: CheckWording, marker: dict[str, Any] | None
) -> Recorded | None:
    """The marker while it is live: inside the undo window and not undone."""
    if not marker or ctx.now - datetime.fromisoformat(marker["at"]) >= DEFAULTS.undo_window:
        return None
    deps = ctx.deps
    reading: Reading | None = None
    label = ""
    undo = False
    if marker.get("reading_id") is not None:
        recent = await deps.care.readings(plant.id, limit=5)
        # a voided reading leaves the watering it led to standing: that is still shown, with its Undo
        reading = next((r for r in recent if r.id == marker["reading_id"]), None)
        if reading is not None:
            label = next(
                (a.label for a in wording.answers if a.level is reading.level), reading.level.value
            )
            undo = await deps.care.can_undo(
                ctx.actor, UndoTarget(kind="reading", id=int(reading.id))
            )
    watering: Occurrence | None = None
    if marker.get("watering_id") is not None:
        found = await deps.tasks.get(marker["watering_id"])
        watering = found if found.state in OPEN else None
    care_id = marker.get("care_id")
    undo_care = False
    # undone elsewhere (the Mini App): voided entries are not listed, so the claim lapses
    if care_id is not None and not any(
        e.id == care_id for e in await deps.care.entries(plant.id, limit=10)
    ):
        care_id = None
    if reading is None and watering is None and care_id is None and marker.get("stale") is None:
        return None
    if care_id is not None:
        undo_care = await deps.care.can_undo(ctx.actor, UndoTarget(kind="care", id=int(care_id)))
    return Recorded(reading, label, undo, watering, care_id, undo_care, marker.get("stale"))


def reading_buttons(wording: CheckWording, make: Any, *, prefix: str = "") -> tuple[Button, ...]:
    """The three answers as buttons; make(level) packs the callback."""
    return tuple(
        Button(label=f"{prefix}{answer.label}", callback_data=make(answer.level))
        for answer in wording.answers
    )


def recorded_rows(
    rec: Recorded, plant: Plant, lang: Language, *, prefix: str = ""
) -> list[tuple[Button, ...]]:
    """Watered, I-watered-it-too and the Undo buttons of a recorded reading."""
    rows: list[tuple[Button, ...]] = []
    if rec.stale is not None:
        if rec.stale.get("kind") == "already" and rec.stale.get("care_kind"):
            rows.append(
                (
                    Button(
                        label=f"{prefix}{COPY.t(lang, 'read.btn_watered_too')}",
                        callback_data=WateredTooCb(
                            plant_id=plant.id,
                            kind=CareKind(rec.stale["care_kind"]),
                            rev=plant.care_state_revision,
                        ).pack(),
                    ),
                )
            )
        elif rec.stale.get("kind") == "changed":
            rows.append(
                (
                    Button(
                        label=f"{prefix}{COPY.t(lang, 'read.btn_already_watered')}",
                        callback_data=WateredCb(
                            occurrence_id=rec.stale["occurrence_id"],
                            rev=plant.care_state_revision,
                            force=True,
                        ).pack(),
                    ),
                )
            )
    elif rec.watering is not None:
        rows.append(
            (
                Button(
                    label=f"{prefix}{COPY.t(lang, 'read.btn_watered')}",
                    intent=ButtonIntent.done,
                    callback_data=WateredCb(
                        occurrence_id=rec.watering.id, rev=plant.care_state_revision
                    ).pack(),
                ),
            )
        )
    undo: list[Button] = []
    if rec.can_undo_care and rec.care_id is not None:
        undo.append(
            Button(
                label=f"{prefix}{COPY.t(lang, 'read.btn_undo_watering')}",
                callback_data=UndoCb(kind="care", target_id=rec.care_id).pack(),
            )
        )
    if rec.can_undo and rec.reading is not None:
        undo.append(
            Button(
                label=f"{prefix}{COPY.t(lang, 'read.btn_undo_reading')}",
                callback_data=UndoCb(kind="reading", target_id=int(rec.reading.id)).pack(),
            )
        )
    if undo:
        rows.append(tuple(undo))
    return rows


def stale_text(lang: Language, stale: dict[str, Any], today: date | None = None) -> str:
    """The line for a stale button, composed when drawn from what was recorded (codes, a name, a time).

    today is the household day it is drawn on: a watering done on another day names its date (a time
    alone reads as today). Without it, the day the tap was answered stands in for it.
    """
    if "text" in stale:  # a marker written before the line was composed on draw
        return esc(stale["text"])
    if stale["kind"] == "changed":
        evidence = stale.get("evidence") or COPY.t(lang, "read.newer_info")
        return COPY.t(lang, "read.stale_changed", evidence=esc(evidence))
    if stale["state"] == TaskState.done.value:
        done_on = date.fromisoformat(stale["on"]) if stale.get("on") else None
        if today is None and stale.get("seen"):  # no draw day given: the day it was answered
            today = date.fromisoformat(stale["seen"])
        if done_on is not None and done_on != today:  # another day: a time alone reads as today
            day = fmt_date(lang, done_on)
            return COPY.t(
                lang, "read.stale_done_on", who=esc(stale["who"]), date=day, time=stale["time"]
            )
        return COPY.t(lang, "read.stale_done", who=esc(stale["who"]), time=stale["time"])
    return COPY.t(lang, "read.stale_closed", state=COPY.t(lang, f"state.{stale['state']}"))


def _today(ctx: ScreenContext, zone: str) -> date:
    """The household day the screen is drawn on."""
    return ctx.now.astimezone(ZoneInfo(zone)).date()


async def recorded_lines(ctx: ScreenContext, plant: Plant, rec: Recorded, zone: str) -> list[str]:
    lang = ctx.lang
    lines: list[str] = []
    if rec.reading is not None:
        who = await member_name(ctx.deps, rec.reading.member_id, lang)
        lines.append(
            COPY.t(
                lang,
                "read.recorded",
                label=esc(rec.label),
                time=fmt_time(rec.reading.happened_at, zone),
                who=esc(who),
            )
        )
    if rec.stale is not None:
        lines.append(stale_text(lang, rec.stale, _today(ctx, zone)))
    elif rec.care_id is not None:
        lines.append(COPY.t(lang, "read.watered_thanks"))
    elif rec.watering is not None:
        lines.append(COPY.t(lang, "read.watering_due"))
    return lines


class CheckSoilScreen(Screen[CheckSoilParams]):
    name = "check_soil"
    code = "pk"
    params_model = CheckSoilParams

    def __init__(self, container: Container) -> None:
        self._c = container
        self._flows = FlowStore(container)

    async def render(self, ctx: ScreenContext, params: CheckSoilParams) -> View:
        deps = ctx.deps
        lang = ctx.lang
        plant = await deps.inventory.plant(params.plant_id)
        wording = await deps.care_advisor.check_wording(plant.id, lang=lang)
        head = f"👆 <b>{esc(plant.nickname)}</b>"
        if wording is None:
            return View(text=f"{head}\n{COPY.t(lang, 'line.not_checked')}")
        zone = await deps.household.time_zone()
        data = await self._flows.data(ctx.chat_id)
        rec = await recorded(ctx, plant, wording, markers(data, "rd").get(str(plant.id)))
        rows: list[tuple[Button, ...]] = []
        if rec is not None:
            lines = [head, *await recorded_lines(ctx, plant, rec, zone)]
            advice = await deps.engine.guarded_advice(plant.id, lang=lang)
            lines += ["", *advice_lines(advice, lang, plant.medium)]
            rows += recorded_rows(rec, plant, lang)
            rows.append(
                (
                    Button(
                        label=COPY.t(lang, "read.btn_another"),
                        callback_data=AnotherCb(plant_id=plant.id).pack(),
                    ),
                )
            )
            return View(text="\n".join(lines), rows=tuple(rows))
        lines = [head, esc(wording.question), esc(wording.method_hint)]
        if wording.note:
            lines.append(f"⚠️ {esc(wording.note)}")
        rev = plant.care_state_revision
        if params.occurrence_id is not None:
            occurrence = params.occurrence_id

            def make(level: ReadingLevel) -> str:
                return ReadOccCb(occurrence_id=occurrence, level=level, rev=rev).pack()
        else:

            def make(level: ReadingLevel) -> str:
                return ReadCb(plant_id=plant.id, level=level, rev=rev).pack()

        rows.append(reading_buttons(wording, make))
        return View(text="\n".join(lines), rows=tuple(rows))


@dataclass
class _Block:
    lines: list[str]
    rows: list[tuple[Button, ...]]


class SoilWalkScreen(Screen[SoilWalkParams]):
    name = "soil_walk"
    code = "pw"
    params_model = SoilWalkParams

    def __init__(self, container: Container) -> None:
        self._c = container
        self._flows = FlowStore(container)

    async def render(self, ctx: ScreenContext, params: SoilWalkParams) -> View:
        from plantnurse.bot.plants.constants import WALK_PAGE_CHARS, WALK_PAGE_PLANTS
        from plantnurse.bot.registry import registry_of

        deps = ctx.deps
        lang = ctx.lang
        reg = registry_of(self._c)
        if params.room_id is None:
            rooms = await deps.inventory.rooms()
            if not rooms:  # nothing to choose from: say so instead of asking
                return View(text=COPY.t(lang, "read.walk_no_rooms"))
            picks = tuple(
                (screen_button(reg, room.name, "soil_walk", SoilWalkParams(room_id=room.id)),)
                for room in rooms
            )
            return View(text=COPY.t(lang, "read.walk_title"), rows=picks)
        room = await deps.inventory.room(params.room_id)
        plants = await deps.inventory.plants_in_room(room.id)
        zone = await deps.household.time_zone()
        data = await self._flows.data(ctx.chat_id)
        marks = markers(data, "rd")
        blocks: list[_Block] = []
        for number, plant in enumerate(plants, start=1):
            blocks.append(await self._block(ctx, plant, number, marks, zone))
        head = [
            COPY.t(lang, "read.walk_head", room=esc(room.name)),
            COPY.t(lang, "read.walk_hint"),
        ]
        if not blocks:
            return View(text="\n".join([*head, "", COPY.t(lang, "read.walk_empty")]))
        chunks: list[list[_Block]] = [[]]
        used = rendered_length("\n".join(head))
        for block in blocks:
            size = rendered_length("\n".join(block.lines)) + 2
            if chunks[-1] and (
                len(chunks[-1]) >= WALK_PAGE_PLANTS or used + size > WALK_PAGE_CHARS
            ):
                chunks.append([])
                used = rendered_length("\n".join(head))
            chunks[-1].append(block)
            used += size
        index = min(max(params.page, 0), len(chunks) - 1)
        page = Page(tuple(chunks[index]), index, len(chunks), len(blocks))
        lines = list(head)
        rows: list[tuple[Button, ...]] = []
        for block in page.items:
            lines += ["", *block.lines]
            rows += block.rows
        room_id = room.id
        nav_row = page_row(
            page,
            lambda n: screen_callback(reg, "soil_walk", SoilWalkParams(room_id=room_id, page=n)),
            lang,
        )
        if nav_row:
            rows.append(nav_row)
        return View(text="\n".join(lines), rows=tuple(rows))

    async def _block(
        self, ctx: ScreenContext, plant: Plant, number: int, marks: dict[str, Any], zone: str
    ) -> _Block:
        deps = ctx.deps
        lang = ctx.lang
        wording = await deps.care_advisor.check_wording(plant.id, lang=lang)
        name = f"{number}. <b>{esc(plant.nickname)}</b>"
        if wording is None:
            return _Block([COPY.t(lang, "read.walk_not_checked", name=name)], [])
        rec = await recorded(ctx, plant, wording, marks.get(str(plant.id)))
        if rec is None:
            rev = plant.care_state_revision
            return _Block(
                [f"{name} · {esc(wording.short)}"],
                [
                    reading_buttons(
                        wording,
                        lambda level, plant=plant, rev=rev: ReadCb(
                            plant_id=plant.id, level=level, rev=rev
                        ).pack(),
                        prefix=f"{number} · ",
                    )
                ],
            )
        lines = [name]
        if rec.reading is not None:
            lines[0] = f"{name} · ✅ {esc(rec.label)} · {fmt_time(rec.reading.happened_at, zone)}"
        if rec.stale is not None:
            lines.append(stale_text(lang, rec.stale, _today(ctx, zone)))
        elif rec.care_id is not None:
            lines.append(COPY.t(lang, "read.watered"))
        return _Block(lines, recorded_rows(rec, plant, lang, prefix=f"{number} · "))


def _offers(wording: CheckWording, level: ReadingLevel) -> bool:
    """Whether the check as worded now still has this answer (the species can change the check)."""
    return any(answer.level is level for answer in wording.answers)


def _record_ref_id(ref: str | None) -> int | None:
    return int(ref.split(":", 1)[1]) if ref and ":" in ref else None


async def _stale_marker(
    deps: BotDeps, result: AlreadyResolved | AdviceChanged, occurrence: Occurrence, lang: Language
) -> dict[str, Any]:
    """What a stale button found, as codes and facts: the line is composed when it is drawn (stale_text)."""
    if (
        isinstance(result, AlreadyResolved)
        and result.state is TaskState.superseded
        and occurrence.kind in WATERINGS
    ):
        # care-rules 5.3: a superseded watering is "advice changed", not "handled"
        advice = await deps.engine.guarded_advice(occurrence.plant_id, lang=lang)
        result = AdviceChanged(
            current_action=advice.action, evidence=(*advice.evidence, *advice.estimates)
        )
    if isinstance(result, AlreadyResolved):
        zone = await deps.household.time_zone()
        who = await member_name(deps, result.by, lang)
        done_on = result.at.astimezone(ZoneInfo(zone)).date()
        today = deps.clock.now().astimezone(ZoneInfo(zone)).date()
        return {
            "kind": "already",
            "who": who,
            "time": fmt_time(result.at, zone),
            "on": done_on.isoformat(),  # stale_text names it when drawn on another day
            "seen": today.isoformat(),  # the day this was answered
            "state": result.state.value,
            "care_kind": occurrence.kind.value if occurrence.kind in WATERINGS else None,
        }
    return {
        "kind": "changed",
        "evidence": result.evidence[0].summary if result.evidence else None,
        "occurrence_id": int(occurrence.id),
    }


async def _forget_undone(
    state: FSMContext, deps: BotDeps, callback_data: UndoCb, result: UndoResult
) -> None:
    """Forget only what an Undo voided: the other record the card shows (a reading, or the watering it
    led to) stays on screen, and a voided watering that reopens the ready reading's task offers Watered
    again. The care-log and nudge markers of the plant are dropped, as before."""
    target = callback_data.target_id
    for plant_id in result.plant_ids:
        key = str(plant_id)
        for name in ("cl", "np"):
            await set_marker(state, name, key, None)
        data = await state.get_data()
        marker = markers(data, "rd").get(key)
        if not marker:
            continue
        marker = dict(marker)
        if callback_data.kind == "care" and marker.get("care_id") == target:
            marker["care_id"] = None
            for occurrence_id in result.reopened_occurrence_ids:
                found = await deps.tasks.get(occurrence_id)
                if found.plant_id == plant_id and found.kind in WATERINGS and found.state in OPEN:
                    marker["watering_id"] = int(found.id)
        elif callback_data.kind == "reading" and marker.get("reading_id") == target:
            marker["reading_id"] = None
        else:  # not what this card shows: the old behaviour, a fresh card
            marker = {}
        live = any(marker.get(k) is not None for k in ("reading_id", "care_id", "stale"))
        await set_marker(state, "rd", key, marker if live else None)


def build_router() -> Router:
    router = Router(name="plants_readings")

    @router.callback_query(CheckCb.filter())
    async def on_check(
        query: CallbackQuery, callback_data: CheckCb, nav: Navigator, state: FSMContext
    ) -> None:
        await set_marker(state, "rd", str(callback_data.plant_id), None)
        await nav.open("check_soil", CheckSoilParams(plant_id=callback_data.plant_id))

    @router.callback_query(AnotherCb.filter())
    async def on_another(
        query: CallbackQuery, callback_data: AnotherCb, nav: Navigator, state: FSMContext
    ) -> None:
        await set_marker(state, "rd", str(callback_data.plant_id), None)
        await nav.refresh()

    @router.callback_query(ReadCb.filter())
    async def on_read(
        query: CallbackQuery,
        callback_data: ReadCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        plant_id = callback_data.plant_id
        wording = await deps.care_advisor.check_wording(plant_id)
        if wording is None:
            await nav.refresh(notice=COPY.t(ctx.lang, "line.not_checked"))
            return
        if not _offers(wording, callback_data.level):  # a button drawn before the check changed
            await nav.refresh(notice=line(ctx.lang, "stale_button"))
            return
        result = await deps.care.record_reading(
            actor,
            plant_id,
            ReadingInput(check_kind=wording.check_kind, level=callback_data.level),
            operation_id=op_id(
                "tg",
                query.from_user.id,
                message_id_of(query),
                plant_id,
                callback_data.level.value,
                callback_data.rev,
            ),
        )
        opened = result.opened_watering_id
        await set_marker(
            state,
            "rd",
            str(plant_id),
            marker_value(
                ctx,
                reading_id=int(result.reading.id),
                watering_id=None if opened is None else int(opened),
            ),
        )
        await nav.refresh()

    @router.callback_query(ReadOccCb.filter())
    async def on_read_occurrence(
        query: CallbackQuery,
        callback_data: ReadOccCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        occurrence = await deps.tasks.get(callback_data.occurrence_id)
        wording = await deps.care_advisor.check_wording(occurrence.plant_id)
        if wording is None:
            await nav.refresh(notice=COPY.t(ctx.lang, "line.not_checked"))
            return
        if not _offers(wording, callback_data.level):  # a button drawn before the check changed
            await nav.refresh(notice=line(ctx.lang, "stale_button"))
            return
        result = await deps.tasks.complete(
            actor,
            occurrence.id,
            callback_data.rev,
            CompletionInput(
                response=TaskResponse.reading,
                check_kind=wording.check_kind,
                level=callback_data.level,
            ),
            operation_id=op_id(
                "tg",
                query.from_user.id,
                message_id_of(query),
                occurrence.id,
                callback_data.level.value,
                callback_data.rev,
            ),
        )
        key = str(occurrence.plant_id)
        if isinstance(result, Completed):
            reading_id = _record_ref_id(result.record_ref)
            watering = next(
                (
                    o
                    for o in await deps.tasks.open_for_plant(occurrence.plant_id)
                    if o.origin is TaskOrigin.ready_reading
                    and o.kind in (TaskKind.water, TaskKind.refill)
                ),
                None,
            )
            await set_marker(
                state,
                "rd",
                key,
                marker_value(
                    ctx,
                    reading_id=reading_id,
                    watering_id=None if watering is None else int(watering.id),
                ),
            )
            await nav.refresh()
            return
        stale = await _stale_marker(deps, result, occurrence, ctx.lang)
        await set_marker(state, "rd", key, marker_value(ctx, stale=stale))
        await nav.refresh()

    @router.callback_query(WateredCb.filter())
    async def on_watered(
        query: CallbackQuery,
        callback_data: WateredCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        occurrence = await deps.tasks.get(callback_data.occurrence_id)
        result = await deps.tasks.complete(
            actor,
            occurrence.id,
            callback_data.rev,
            CompletionInput(response=TaskResponse.watered),
            operation_id=op_id(
                "tg",
                query.from_user.id,
                message_id_of(query),
                occurrence.id,
                callback_data.rev,
                int(callback_data.force),
            ),
            override_stale=callback_data.force,
        )
        key = str(occurrence.plant_id)
        data = await state.get_data()
        marker = dict(markers(data, "rd").get(key) or marker_value(ctx))
        if isinstance(result, Completed):
            marker.update(
                care_id=_record_ref_id(result.record_ref), stale=None, at=ctx.now.isoformat()
            )
        elif (
            callback_data.force
            and isinstance(result, AlreadyResolved)
            and result.state is TaskState.superseded
            and occurrence.kind in WATERINGS
        ):  # the occurrence stays superseded; the watering is still recorded
            logged = await deps.care.log_care(
                actor,
                occurrence.plant_id,
                CareInput(
                    kind=CareKind.refill if occurrence.kind is TaskKind.refill else CareKind.water
                ),
                operation_id=op_id(
                    "tg",
                    query.from_user.id,
                    message_id_of(query),
                    occurrence.id,
                    callback_data.rev,
                    "forced",
                ),
            )
            marker.update(care_id=int(logged.entry.id), stale=None, at=ctx.now.isoformat())
        else:
            marker["stale"] = await _stale_marker(deps, result, occurrence, ctx.lang)
        await set_marker(state, "rd", key, marker)
        await nav.refresh()

    @router.callback_query(WateredTooCb.filter())
    async def on_watered_too(
        query: CallbackQuery,
        callback_data: WateredTooCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        logged = await deps.care.log_care(
            actor,
            callback_data.plant_id,
            CareInput(kind=callback_data.kind),
            operation_id=op_id(
                "tg",
                query.from_user.id,
                message_id_of(query),
                callback_data.plant_id,
                "too",
                callback_data.rev,
            ),
        )
        key = str(callback_data.plant_id)
        data = await state.get_data()
        marker = dict(markers(data, "rd").get(key) or marker_value(ctx))
        marker.update(care_id=int(logged.entry.id), stale=None, at=ctx.now.isoformat())
        await set_marker(state, "rd", key, marker)
        await nav.refresh()

    @router.callback_query(UndoCb.filter())
    async def on_undo(
        query: CallbackQuery,
        callback_data: UndoCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        kind: Any = callback_data.kind
        try:
            result = await deps.care.undo(actor, UndoTarget(kind=kind, id=callback_data.target_id))
        except Refused as exc:
            if exc.code != "undo_expired":
                raise
            await nav.refresh(notice=COPY.t(ctx.lang, "line.too_late_undo"))
            return
        await _forget_undone(state, deps, callback_data, result)
        await nav.refresh(notice=None if result.undone else COPY.t(ctx.lang, "line.undone"))

    return router


__all__ = ["CheckSoilScreen", "SoilWalkScreen", "build_router"]

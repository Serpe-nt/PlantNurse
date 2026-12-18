"""Action sheets: the responses of one task, as a view (nudges brief step 5).

The sheet depends on the task kind and, for watering and checks, on the growing medium through the
CareAdvisor's wording; never on the plant's health alone. Every label for a reading comes from the
CareAdvisor; the amount, technique and evidence come from the Engine; whether Snooze exists comes from
the Engine's snooze limit. Nothing here records anything.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from plantnurse.bot.nudges.callbacks import NaAct, NaBack, NaUndo
from plantnurse.bot.nudges.constants import NOTICE_RESERVE, PHOTO_WAIT
from plantnurse.bot.nudges.copy import COPY, EN
from plantnurse.bot.nudges.render import (
    ADVISED,
    OPEN,
    WATERINGS,
    Ctx,
    evidence_line,
    technique_text,
)
from plantnurse.bot.nudges.runtime import Stale
from plantnurse.bot.plants.callbacks import TriCb
from plantnurse.bot.ui.copy import COPY as UI
from plantnurse.bot.ui.copy import action_word, status_word, task_word
from plantnurse.bot.ui.text import MESSAGE_LIMIT, esc, rendered_length
from plantnurse.bot.ui.theme import TASK_MARK, fmt_time
from plantnurse.config import DEFAULTS
from plantnurse.domain.bot_framework import BotDeps, Button, ButtonIntent, View
from plantnurse.domain.care_advisor import CheckWording
from plantnurse.domain.enums import (
    DecisionAction,
    GrowingMedium,
    Language,
    ObservationKind,
    PlantStatus,
    ReadingLevel,
    TaskKind,
    TaskOrigin,
    TaskState,
)
from plantnurse.domain.errors import NotFound
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.services import AdviceChanged, Occurrence, Plant, Reading, UndoTarget
from plantnurse.i18n import fmt_date

Surface = Literal["page", "screen"]
DONE_KINDS = (
    TaskKind.rotate,
    TaskKind.clean_leaves,
    TaskKind.mist,
    TaskKind.humidity_care,
    TaskKind.isolate,
    TaskKind.set_traps,
    TaskKind.feed,
    TaskKind.pest_treatment,
    TaskKind.flush,
)
CHECKS = (TaskKind.pest_check, TaskKind.pest_inspection, TaskKind.repot_check)
FOLLOW_UPS = (TaskKind.follow_up, TaskKind.rescue_checkpoint)
OBSERVATIONS: tuple[tuple[str, ObservationKind], ...] = (  # the button code and what it records
    ("better", ObservationKind.better),
    ("same", ObservationKind.same),
    ("worse", ObservationKind.worse),
    ("growth", ObservationKind.new_growth),
    ("gone", ObservationKind.symptom_gone),
)
PHOTO_OUTCOMES = ("better", "same", "worse", "inconclusive", "first")  # the rest read as "failed"


def act(
    label: str,
    name: str,
    occ: Occurrence,
    rev: int,
    *,
    intent: ButtonIntent = ButtonIntent.neutral,
    force: bool = False,
    level: ReadingLevel | None = None,
) -> Button:
    data = NaAct(act=name, occurrence_id=occ.id, rev=rev, force=force, level=level).pack()
    return Button(label=label, intent=intent, callback_data=data)


def already_watered(occ: Occurrence, rev: int, lang: Language = EN) -> Button:
    """The forced watering button: the member did it, whatever the advice now says."""
    key = "btn.already_refilled" if occ.kind is TaskKind.refill else "btn.already"
    return act(COPY.t(lang, key), "wat", occ, rev, intent=ButtonIntent.done, force=True)


def stale_changed(
    check: AdviceChanged, lang: Language = EN, medium: GrowingMedium | None = None
) -> Stale:
    """What a stale tap found, worded for the one who tapped (the check came from the engine in their language)."""
    reservoir = (
        check.current_action is DecisionAction.check_first
        and medium is GrowingMedium.clay_pebbles_reservoir
    )  # clay pebbles have a reservoir, not soil
    action = (
        COPY.t(lang, "action.check_first_reservoir")
        if reservoir
        else action_word(lang, check.current_action, medium)
    )
    return Stale(
        kind="changed",
        text=COPY.t(lang, "stale.changed", action=action),
        evidence=tuple(e.summary for e in check.evidence),
    )


async def advice_changed_lines(deps: BotDeps, plant_id: PlantId, lang: Language = EN) -> list[str]:
    """The current position of a plant whose watering was superseded: the engine's own words."""
    try:
        advice = await deps.engine.guarded_advice(plant_id, lang=lang)
        medium = (await deps.inventory.plant(plant_id)).medium
    except NotFound:  # an archived plant has no advice
        return []
    changed = AdviceChanged(
        current_action=advice.action, evidence=(*advice.evidence, *advice.estimates)
    )
    return stale_lines(stale_changed(changed, lang, medium))


def stale_lines(stale: Stale) -> list[str]:
    return [f"⚠️ {esc(stale.text)}", *[esc(e) for e in stale.evidence]]


def reading_label(wording: CheckWording | None, reading: Reading) -> str | None:
    """The advisor's word for a reading's level; None when there is no wording (nothing is invented)."""
    if wording is None:
        return None
    return next((a.label for a in wording.answers if a.level is reading.level), None)


async def snooze_row(c: Ctx, occ: Occurrence, rev: int) -> tuple[Button, ...]:
    """Snooze to tomorrow, only where the Engine's limit reaches tomorrow."""
    limit = await c.deps.engine.snooze_limit(occ.id)
    tomorrow = c.deps.clock.now().astimezone(ZoneInfo(c.zone)).date() + timedelta(days=1)
    if limit is None or tomorrow > limit:
        return ()
    return (act(COPY.t(c.lang, "btn.snooze"), "snooze", occ, rev),)


def responses(
    c: Ctx, occ: Occurrence, plant: Plant, wording: CheckWording | None, rev: int, *, forced: bool
) -> list[tuple[Button, ...]]:
    """The responses of a task kind (nudges brief step 5 table); a stale watering offers the forced one."""
    kind, lang = occ.kind, c.lang
    rows: list[tuple[Button, ...]] = []
    if kind in WATERINGS:
        if kind is TaskKind.refill:
            done_label = COPY.t(lang, "btn.refilled")
        else:
            done_label = COPY.t(
                lang, "btn.soaked" if plant.medium is GrowingMedium.bark else "btn.watered"
            )
        if forced:
            rows.append((already_watered(occ, rev, lang),))
        else:
            rows.append((act(done_label, "wat", occ, rev, intent=ButtonIntent.done),))
        if wording is not None:
            rows += [
                (act(a.not_yet_label, "read", occ, rev, level=a.level),)
                for a in wording.answers
                if a.not_yet_label
            ]
        if occ.claim is None or occ.claim.state.value == "released":
            rows.append(
                (
                    act(
                        COPY.t(
                            lang,
                            "btn.claim_refill" if kind is TaskKind.refill else "btn.claim_water",
                        ),
                        "claim",
                        occ,
                        rev,
                    ),
                )
            )
    elif kind in (TaskKind.check, TaskKind.reservoir_check):
        if wording is not None:
            rows.append(
                tuple(act(a.label, "read", occ, rev, level=a.level) for a in wording.answers)
            )
    elif kind is TaskKind.water_change:
        rows.append(
            (act(COPY.t(lang, "btn.water_changed"), "done", occ, rev, intent=ButtonIntent.done),)
        )
    elif kind in DONE_KINDS:
        rows.append((act(UI.t(lang, "nav.done"), "done", occ, rev, intent=ButtonIntent.done),))
    elif kind in CHECKS:
        rows.append(
            (
                act(COPY.t(lang, "btn.nothing_found"), "ok", occ, rev, intent=ButtonIntent.done),
                act(COPY.t(lang, "btn.found"), "found", occ, rev),
            )
        )
    elif kind in FOLLOW_UPS:
        asked = occ.observation
        buttons = [
            act(
                COPY.t(lang, f"obs.{code}"),
                code,
                occ,
                rev,
                intent=ButtonIntent.main if obs is asked else ButtonIntent.neutral,
            )
            for code, obs in OBSERVATIONS
        ]
        rows += [tuple(buttons[:3]), tuple(buttons[3:])]
    elif kind is TaskKind.photo_request:
        rows.append(
            (
                act(COPY.t(lang, "btn.send_photo"), "send", occ, rev, intent=ButtonIntent.main),
                act(COPY.t(lang, "btn.not_now"), "notnow", occ, rev),
            )
        )
    elif kind in (TaskKind.risk_fix, TaskKind.seasonal_advice):
        rows.append(
            (
                act(UI.t(lang, "nav.done"), "done", occ, rev, intent=ButtonIntent.done),
                act(COPY.t(lang, "btn.not_now"), "notnow", occ, rev),
            )
        )
    return rows


async def resolved_block(
    c: Ctx, occ: Occurrence, plant: Plant, wording: CheckWording | None, rev: int
) -> tuple[list[str], list[tuple[Button, ...]]]:
    """A task that is no longer open: who handled it, what it recorded, and what can still be done."""
    deps, lang = c.deps, c.lang
    lines: list[str] = []
    rows: list[tuple[Button, ...]] = []
    if occ.state is TaskState.superseded and occ.kind in WATERINGS:
        # care-rules 5.3: a superseded watering is "advice changed", and real care is still recorded
        return await advice_changed_lines(deps, plant.id, lang), [
            (already_watered(occ, rev, lang),)
        ]
    if occ.state is not TaskState.done:
        return [COPY.t(lang, "sheet.no_longer")], rows
    mine = occ.resolved_by is not None and occ.resolved_by == c.viewer.member_id
    # you and a name read differently (a name is never the subject of a verb), so each has its own sentence
    who = {} if mine else {"who": esc(await c.who(occ.resolved_by))}
    suffix = "_you" if mine else ""
    at = fmt_time(occ.resolved_at, c.zone) if occ.resolved_at is not None else ""
    ref = (occ.resolved_record or "").split(":", 1)
    if occ.kind in WATERINGS:
        key = "res.watered" if occ.kind is TaskKind.water else "res.refilled"
        lines.append(COPY.t(lang, key + suffix, at=at, **who))
    elif ref[0] == "reading" and len(ref) == 2 and ref[1].isdigit():
        readings = await deps.care.readings(plant.id, limit=8)
        found = next((r for r in readings if int(r.id) == int(ref[1])), None)
        label = reading_label(wording, found) if found is not None else None
        if label:
            lines.append(COPY.t(lang, "res.reading" + suffix, label=esc(label), at=at, **who))
        else:
            lines.append(COPY.t(lang, "res.reading_plain" + suffix, at=at, **who))
    else:
        lines.append(COPY.t(lang, "res.did" + suffix, at=at, **who))
    if (
        occ.resolved_record
        and ref[0] in ("care", "reading", "growth")
        and len(ref) == 2
        and ref[1].isdigit()
    ):
        target = UndoTarget(kind=ref[0], id=int(ref[1]))
        if occ.batch_id is not None:
            target = UndoTarget(kind="batch", batch_id=occ.batch_id)
        now = deps.clock.now()
        if (
            occ.resolved_at is not None
            and now - occ.resolved_at < DEFAULTS.undo_window
            and await deps.care.can_undo(c.viewer, target)
        ):
            data = (
                NaUndo(kind="batch", batch=occ.batch_id).pack()
                if occ.batch_id
                else NaUndo(kind=ref[0], target_id=int(ref[1])).pack()
            )
            rows.append((Button(label=COPY.t(lang, "undo.plain"), callback_data=data),))
    if occ.kind in WATERINGS and not mine:
        too = "btn.too_refilled" if occ.kind is TaskKind.refill else "btn.too"
        rows.append((act(COPY.t(lang, too), "too", occ, rev),))
    if occ.kind in (TaskKind.check, TaskKind.reservoir_check):
        for follow in await deps.tasks.open_for_plant(plant.id):
            if follow.origin is TaskOrigin.ready_reading and follow.kind in WATERINGS:
                refill = follow.kind is TaskKind.refill
                lines.append(COPY.t(lang, "sheet.refill_due" if refill else "sheet.watering_due"))
                rows.append(
                    (
                        act(
                            COPY.t(lang, "btn.refilled" if refill else "btn.watered"),
                            "wat",
                            follow,
                            rev,
                            intent=ButtonIntent.done,
                        ),
                    )
                )
                break
    return lines, rows


async def render_sheet(
    c: Ctx,
    chat_id: int,
    occurrence_id: OccurrenceId,
    *,
    surface: Surface,
    notice: str | None = None,
) -> View:
    """The action sheet of one occurrence as the viewer sees it now."""
    rt, deps, lang = c.rt, c.deps, c.lang
    occ = await deps.tasks.get(occurrence_id)
    plant = await deps.inventory.plant(occ.plant_id)
    active = plant.archived_at is None  # an archived plant has no advice, wording or snooze limit
    wording = (
        await deps.care_advisor.check_wording(plant.id, lang=lang)
        if active and (occ.kind in ADVISED or occ.kind is TaskKind.reservoir_check)
        else None
    )
    rev = plant.care_state_revision
    suffix = (
        f" ({status_word(lang, plant.status)})" if plant.status is not PlantStatus.healthy else ""
    )
    lines = [
        f"{TASK_MARK[occ.kind]} <b>{esc(plant.nickname)}</b>{suffix} · {task_word(lang, occ.kind, plant.medium)}"
    ]
    if notice:
        lines.insert(0, esc(notice) + "\n")
    rows: list[tuple[Button, ...]] = []
    if occ.state not in OPEN:
        more, rows = await resolved_block(c, occ, plant, wording, rev)
        lines += more
        photo = rt.mem.photos.get((chat_id, occ.id))
        if photo is not None:
            outcome = photo.outcome if photo.outcome in PHOTO_OUTCOMES else "failed"
            lines.append(COPY.t(lang, f"photo.{outcome}"))
            # the comparison's wording is stored English: it is shown in the reader's language
            evidence, hint = await shown_texts(c, photo.evidence, photo.hint)
            retake = photo.outcome in ("inconclusive", "failed", "first")
            # whatever the model wrote, the sheet must fit one message (with room for a notice)
            room = MESSAGE_LIMIT - NOTICE_RESERVE - rendered_length("\n".join(lines))
            hint = fit_text(hint, room // 2) if retake else ""
            evidence = fit_text(evidence, room - units(hint) - 2)
            if evidence:
                lines.append(esc(evidence))
            if retake:
                if hint:
                    lines.append(esc(hint))
                rows.append((act(COPY.t(lang, "btn.retake"), "retake", occ, rev),))
            elif photo.outcome == "worse":  # the same entry the plant card uses
                rows.append(
                    (
                        Button(
                            label=COPY.t(lang, "btn.diagnose"),
                            callback_data=TriCb(act="start", plant_id=plant.id).pack(),
                        ),
                    )
                )
    else:
        stale = rt.mem.stale.get((chat_id, occ.id))
        if occ.kind in ADVISED and active:
            advice = await deps.engine.guarded_advice(plant.id, lang=lang)
            if occ.kind in WATERINGS:
                if advice.technique:
                    lines.append(esc(technique_text(advice, lang)))
                lines += [f"⏸ {esc(h.reason)}" for h in advice.holds if h.kind == "water"]
            text = evidence_line(advice, lang)
            if text:
                lines.append(esc(text))
            lines += [f"⚠️ {esc(s)}" for s in dict.fromkeys(a.summary for a in advice.alerts)]
        if occ.kind in (TaskKind.risk_fix, TaskKind.seasonal_advice):
            # care stores this advice in English; the reader sees it in their language (i18n.md 5.6)
            (advice_text,) = await shown_texts(c, (occ.payload or {}).get("text"))
            if advice_text:
                lines.append(esc(advice_text))
        if wording is not None and occ.kind in (TaskKind.check, TaskKind.reservoir_check):
            lines += [esc(wording.question), esc(wording.method_hint)]
        if stale is not None:
            lines += ["", *stale_lines(stale)]
        if occ.claim is not None and occ.claim.state.value != "released":
            who = esc(await c.who(occ.claim.member_id))
            unconfirmed = occ.claim.state.value == "expired_unconfirmed"
            lines.append(
                COPY.t(lang, "sheet.claim_unconfirmed" if unconfirmed else "sheet.claim", who=who)
            )
        today = deps.clock.now().astimezone(ZoneInfo(c.zone)).date()
        if (
            occ.state is TaskState.snoozed
            and occ.snoozed_until is not None
            and occ.snoozed_until > today
        ):  # the redraw after Snooze says so; the responses stay (real care is never refused)
            lines.append(COPY.t(lang, "sheet.snoozed", date=fmt_date(lang, occ.snoozed_until)))
        if occ.kind in FOLLOW_UPS and occ.observation is not None:
            # the asked answer is named in words: the primary colour is never the only signal
            asked = next((code for code, obs in OBSERVATIONS if obs is occ.observation), None)
            if asked is not None:
                lines.append(COPY.t(lang, "sheet.asked", label=COPY.t(lang, f"obs.{asked}")))
        rows = responses(
            c, occ, plant, wording, rev, forced=stale is not None and stale.kind == "changed"
        )
        wait = rt.mem.waits.get(chat_id)
        if (
            occ.kind is TaskKind.photo_request
            and wait is not None
            and deps.clock.now() - wait.since <= PHOTO_WAIT
        ):
            lines.append(f"📷 {COPY.t(lang, 'line.send_photo')}")
        recorded = await recorded_reading(c, occ, plant, wording)
        if recorded is not None:
            line, undo = recorded
            lines.append(line)
            if undo is not None:
                rows.append((undo,))
        snooze = await snooze_row(c, occ, rev) if active else ()
        if snooze:
            rows.append(snooze)
    if surface == "page":
        rows.append(
            (Button(label=COPY.t(lang, "line.back_to_list"), callback_data=NaBack().pack()),)
        )
    # on a screen the navigator's Back leads out of the sheet; on a page the list button does
    return View(text="\n".join(lines), rows=tuple(rows), back=surface == "screen")


async def recorded_reading(
    c: Ctx, occ: Occurrence, plant: Plant, wording: CheckWording | None
) -> tuple[str, Button | None] | None:
    """A "Not yet" reading taken on this open task in the last ten minutes, with its Undo."""
    deps = c.deps
    now = deps.clock.now()
    for r in await deps.care.readings(plant.id, limit=6):
        if r.occurrence_id == occ.id and now - r.recorded_at < DEFAULTS.undo_window:
            who = esc(await c.who(r.member_id))
            label = reading_label(wording, r)
            time = fmt_time(r.happened_at, c.zone)
            if label:
                text = COPY.t(c.lang, "sheet.recorded", label=esc(label), time=time, who=who)
            else:
                text = COPY.t(c.lang, "sheet.recorded_plain", time=time, who=who)
            undo = None
            if await deps.care.can_undo(c.viewer, UndoTarget(kind="reading", id=int(r.id))):
                undo = Button(
                    label=COPY.t(c.lang, "undo.reading"),
                    callback_data=NaUndo(kind="reading", target_id=int(r.id)).pack(),
                )
            return text, undo
    return None


def units(text: str) -> int:
    """UTF-16 units of a raw (not yet escaped) text: escaping never changes its rendered length."""
    return len(text.encode("utf-16-le")) // 2


def fit_text(text: str, room: int) -> str:
    """The text cut at a word to at most `room` UTF-16 units, with an ellipsis; whole when it fits."""
    if units(text) <= max(room, 0):
        return text
    if room <= 0:
        return ""
    cut = text.encode("utf-16-le")[: (room - 1) * 2].decode("utf-16-le", errors="ignore")
    return cut.rsplit(" ", 1)[0].rstrip() + "…" if " " in cut else cut + "…"


async def shown_texts(c: Ctx, *texts: str | None) -> tuple[str, ...]:
    """Stored English texts (a photo comparison's evidence and hint) in the reader's language; "" stays "".
    English readers never read the cache (i18n.md 5.5)."""
    wanted = [t for t in texts if t]
    shown = iter(await c.deps.translations.show(c.lang, wanted)) if wanted else iter(())
    return tuple(next(shown) if t else "" for t in texts)

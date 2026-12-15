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
from plantnurse.bot.nudges.constants import BACK_TO_LIST
from plantnurse.bot.nudges.render import ADVISED, OPEN, WATERINGS, Ctx, evidence_line
from plantnurse.bot.nudges.runtime import Stale
from plantnurse.bot.plants.callbacks import TriCb
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import (
    ACTION_WORD,
    ESTIMATE_WORD,
    STATUS_WORD,
    TASK_MARK,
    TASK_WORD,
    fmt_time,
)
from plantnurse.config import DEFAULTS
from plantnurse.domain.bot_framework import BotDeps, Button, ButtonIntent, View
from plantnurse.domain.care_advisor import CheckWording
from plantnurse.domain.enums import (
    GrowingMedium,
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
OBSERVATIONS: tuple[tuple[str, ObservationKind, str], ...] = (
    ("better", ObservationKind.better, "Better"),
    ("same", ObservationKind.same, "Same"),
    ("worse", ObservationKind.worse, "Worse"),
    ("growth", ObservationKind.new_growth, "New growth"),
    ("gone", ObservationKind.symptom_gone, "Symptom gone"),
)
PHOTO_WORD = {
    "better": "📈 Better than the earlier photo.",
    "same": "🟰 About the same as the earlier photo.",
    "worse": "📉 Worse than the earlier photo.",
    "inconclusive": "🤷 I could not tell from this photo. No status was changed.",
    "failed": "The photo is saved, but I could not compare it just now. No status was changed.",
}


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


def already_watered(occ: Occurrence, rev: int) -> Button:
    """The forced watering button: the member did it, whatever the advice now says."""
    return act("💧 I already watered it", "wat", occ, rev, intent=ButtonIntent.done, force=True)


def stale_changed(check: AdviceChanged) -> Stale:
    return Stale(
        kind="changed",
        text=f"The advice has changed: {ACTION_WORD[check.current_action]}.",
        evidence=tuple(e.summary for e in check.evidence),
    )


async def advice_changed_lines(deps: BotDeps, plant_id: PlantId) -> list[str]:
    """The current position of a plant whose watering was superseded: the engine's own words."""
    try:
        advice = await deps.engine.guarded_advice(plant_id)
    except NotFound:  # an archived plant has no advice
        return []
    changed = AdviceChanged(
        current_action=advice.action, evidence=(*advice.evidence, *advice.estimates)
    )
    return stale_lines(stale_changed(changed))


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
    return (act("😴 Snooze to tomorrow", "snooze", occ, rev),)


def responses(
    c: Ctx, occ: Occurrence, plant: Plant, wording: CheckWording | None, rev: int, *, forced: bool
) -> list[tuple[Button, ...]]:
    """The responses of a task kind (nudges brief step 5 table); a stale watering offers the forced one."""
    kind = occ.kind
    rows: list[tuple[Button, ...]] = []
    if kind in WATERINGS:
        if kind is TaskKind.refill:
            done_label = "Refilled"
        else:
            done_label = "Soaked and drained" if plant.medium is GrowingMedium.bark else "Watered"
        if forced:
            rows.append((already_watered(occ, rev),))
        else:
            rows.append((act(f"💧 {done_label}", "wat", occ, rev, intent=ButtonIntent.done),))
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
                        "🙋 I'll do this" if kind is TaskKind.refill else "🙋 I'll water this",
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
        rows.append((act("🚰 Water changed", "done", occ, rev, intent=ButtonIntent.done),))
    elif kind in DONE_KINDS:
        rows.append((act("✅ Done", "done", occ, rev, intent=ButtonIntent.done),))
    elif kind in CHECKS:
        rows.append(
            (
                act("Nothing found", "ok", occ, rev, intent=ButtonIntent.done),
                act("Found something", "found", occ, rev),
            )
        )
    elif kind in FOLLOW_UPS:
        asked = occ.observation
        buttons = [
            act(
                label,
                code,
                occ,
                rev,
                intent=ButtonIntent.main if obs is asked else ButtonIntent.neutral,
            )
            for code, obs, label in OBSERVATIONS
        ]
        rows += [tuple(buttons[:3]), tuple(buttons[3:])]
    elif kind is TaskKind.photo_request:
        rows.append(
            (
                act("📷 Send photo", "send", occ, rev, intent=ButtonIntent.main),
                act("Not now", "notnow", occ, rev),
            )
        )
    elif kind in (TaskKind.risk_fix, TaskKind.seasonal_advice):
        rows.append(
            (
                act("✅ Done", "done", occ, rev, intent=ButtonIntent.done),
                act("Not now", "notnow", occ, rev),
            )
        )
    return rows


async def resolved_block(
    c: Ctx, occ: Occurrence, plant: Plant, wording: CheckWording | None, rev: int
) -> tuple[list[str], list[tuple[Button, ...]]]:
    """A task that is no longer open: who handled it, what it recorded, and what can still be done."""
    deps = c.deps
    lines: list[str] = []
    rows: list[tuple[Button, ...]] = []
    if occ.state is TaskState.superseded and occ.kind in WATERINGS:
        # care-rules 5.3: a superseded watering is "advice changed", and real care is still recorded
        return await advice_changed_lines(deps, plant.id), [(already_watered(occ, rev),)]
    if occ.state is not TaskState.done:
        return ["This one is no longer needed."], rows
    mine = occ.resolved_by is not None and occ.resolved_by == c.viewer.member_id
    who = "You" if mine else esc(await c.who(occ.resolved_by))
    at = fmt_time(occ.resolved_at, c.zone) if occ.resolved_at is not None else ""
    ref = (occ.resolved_record or "").split(":", 1)
    if occ.kind in WATERINGS:
        lines.append(
            f"💧 {who} {'watered' if occ.kind is TaskKind.water else 'refilled'} it at {at}."
        )
    elif ref[0] == "reading" and len(ref) == 2 and ref[1].isdigit():
        readings = await deps.care.readings(plant.id, limit=8)
        found = next((r for r in readings if int(r.id) == int(ref[1])), None)
        label = reading_label(wording, found) if found is not None else None
        what = f"recorded: {esc(label)}" if label else "recorded a reading"
        lines.append(f"✅ {who} {what} at {at}.")
    else:
        lines.append(f"✅ {who} did this at {at}.")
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
            rows.append((Button(label="↩ Undo", callback_data=data),))
    if occ.kind in WATERINGS and not mine:
        rows.append((act("💧 I watered it too", "too", occ, rev),))
    if occ.kind in (TaskKind.check, TaskKind.reservoir_check):
        for follow in await deps.tasks.open_for_plant(plant.id):
            if follow.origin is TaskOrigin.ready_reading and follow.kind in WATERINGS:
                lines.append("💧 A watering is due today. Tap Watered once you have done it.")
                rows.append((act("💧 Watered", "wat", follow, rev, intent=ButtonIntent.done),))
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
    rt, deps = c.rt, c.deps
    occ = await deps.tasks.get(occurrence_id)
    plant = await deps.inventory.plant(occ.plant_id)
    active = plant.archived_at is None  # an archived plant has no advice, wording or snooze limit
    wording = (
        await deps.care_advisor.check_wording(plant.id)
        if active and (occ.kind in ADVISED or occ.kind is TaskKind.reservoir_check)
        else None
    )
    rev = plant.care_state_revision
    suffix = f" ({STATUS_WORD[plant.status]})" if plant.status is not PlantStatus.healthy else ""
    lines = [f"{TASK_MARK[occ.kind]} <b>{esc(plant.nickname)}</b>{suffix} · {TASK_WORD[occ.kind]}"]
    if notice:
        lines.insert(0, esc(notice) + "\n")
    rows: list[tuple[Button, ...]] = []
    if occ.state not in OPEN:
        more, rows = await resolved_block(c, occ, plant, wording, rev)
        lines += more
        photo = rt.mem.photos.get((chat_id, occ.id))
        if photo is not None:
            lines.append(PHOTO_WORD.get(photo.outcome, PHOTO_WORD["failed"]))
            if photo.evidence:
                lines.append(esc(photo.evidence))
            if photo.outcome in ("inconclusive", "failed"):
                if photo.hint:
                    lines.append(esc(photo.hint))
                rows.append((act("📷 Retake", "retake", occ, rev),))
            elif photo.outcome == "worse":  # the same entry the plant card uses
                rows.append(
                    (
                        Button(
                            label="🩺 Diagnose",
                            callback_data=TriCb(act="start", plant_id=plant.id).pack(),
                        ),
                    )
                )
    else:
        stale = rt.mem.stale.get((chat_id, occ.id))
        if occ.kind in ADVISED and active:
            advice = await deps.engine.guarded_advice(plant.id)
            if occ.kind in WATERINGS:
                if advice.technique:
                    mark = f" ({ESTIMATE_WORD})" if advice.estimate_flags else ""
                    lines.append(f"{esc(advice.technique)}{mark}")
                lines += [f"⏸ {esc(h.reason)}" for h in advice.holds if h.kind == "water"]
            line = evidence_line(advice)
            if line:
                lines.append(esc(line))
            lines += [f"⚠️ {esc(s)}" for s in dict.fromkeys(a.summary for a in advice.alerts)]
        if wording is not None and occ.kind in (TaskKind.check, TaskKind.reservoir_check):
            lines += [esc(wording.question), esc(wording.method_hint)]
        if stale is not None:
            lines += ["", *stale_lines(stale)]
        if occ.claim is not None and occ.claim.state.value != "released":
            lines.append(
                f"🙋 {esc(await c.who(occ.claim.member_id))} is on it"
                + (", not confirmed" if occ.claim.state.value == "expired_unconfirmed" else "")
            )
        rows = responses(
            c, occ, plant, wording, rev, forced=stale is not None and stale.kind == "changed"
        )
        if occ.kind is TaskKind.photo_request and rt.mem.waits.get(chat_id) is not None:
            lines.append("📷 Send the photo now, as a photo, and I will add it to the plant.")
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
        rows.append((Button(label=BACK_TO_LIST, callback_data=NaBack().pack()),))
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
            what = f"Recorded: {esc(label)}" if label else "Recorded a reading"
            line = f"✅ {what} · {fmt_time(r.happened_at, c.zone)} by {who}. The next check will be re-dated."
            undo = None
            if await deps.care.can_undo(c.viewer, UndoTarget(kind="reading", id=int(r.id))):
                undo = Button(
                    label="↩ Undo reading",
                    callback_data=NaUndo(kind="reading", target_id=int(r.id)).pack(),
                )
            return line, undo
    return None


def action_word(action: object) -> str:
    return ACTION_WORD[action]  # type: ignore[index]

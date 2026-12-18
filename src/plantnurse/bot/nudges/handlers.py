"""The callbacks of nudge pages and action sheets (nudges brief steps 5 to 9).

A handler never decides care. It asks the Engine (can_complete, snooze_limit), the CareAdvisor (wording) and
the Tasks and Care services, shows what they answered, and redraws. Real care is never refused: a stale
button shows who acted or what changed and still offers to record the care.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from aiogram import Router
from aiogram.types import CallbackQuery

from plantnurse.bot.nudges.cadence import answer_key
from plantnurse.bot.nudges.callbacks import (
    NaAck,
    NaAct,
    NaBack,
    NaBulk,
    NaCad,
    NaCq,
    NaItem,
    NaMore,
    NaUndo,
)
from plantnurse.bot.nudges.copy import COPY
from plantnurse.bot.nudges.pages import put, rerender_nudge, show_list, show_sheet
from plantnurse.bot.nudges.render import (
    OPEN,
    WATERINGS,
    answered_code,
    more_items,
    said_word,
    units_of,
)
from plantnurse.bot.nudges.runtime import Nudges, PhotoWait
from plantnurse.bot.nudges.sheets import OBSERVATIONS, stale_changed
from plantnurse.bot.ui.chores import chore_word
from plantnurse.bot.ui.copy import COPY as UI
from plantnurse.bot.ui.copy import line
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.text import esc
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    Button,
    ButtonIntent,
    IntakeQuestionParams,
    OccurrenceParams,
    ScreenContext,
    TriageParams,
    View,
)
from plantnurse.domain.enums import (
    CareKind,
    ChoreCadence,
    ClaimState,
    Language,
    LazyFact,
    NudgeKind,
    ObservationKind,
    TaskKind,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.errors import Conflict, NotFound, PermissionDenied, Refused, ValidationFailed
from plantnurse.domain.ids import OccurrenceId
from plantnurse.domain.nudges import (
    CareMessageContent,
    ClaimQuestionContent,
    EveningReminderContent,
    NudgePage,
)
from plantnurse.domain.services import (
    AdviceChanged,
    AlreadyResolved,
    CareInput,
    Completed,
    CompletionInput,
    Occurrence,
    ReadingInput,
    UndoTarget,
)

logger = logging.getLogger(__name__)
SIMPLE: dict[str, TaskResponse] = {
    "wat": TaskResponse.watered,
    "done": TaskResponse.done,
    "ok": TaskResponse.nothing_found,
    "found": TaskResponse.found_something,
    "notnow": TaskResponse.not_now,
}
CADENCE_ANSWERS = {  # the three buttons of a cadence question; Keep is the normal cadence
    "keep": ChoreCadence.normal,
    "half": ChoreCadence.half,
    "stop": ChoreCadence.stopped,
}
OBSERVED: dict[str, ObservationKind] = dict(OBSERVATIONS)


def op_id(*parts: object) -> str:
    """An operation ID (at most 64 characters); a longer one is hashed, still deterministic."""
    raw = ":".join(str(p) for p in parts)
    return raw if len(raw) <= 64 else "tgh:" + hashlib.sha256(raw.encode()).hexdigest()[:60]


@dataclass
class Tap:
    """Where a button was tapped: a nudge page (edited in place) or a screen (redrawn by the navigator)."""

    rt: Nudges
    actor: Actor
    ctx: ScreenContext
    nav: Navigator
    chat: int
    mid: int
    page: NudgePage | None

    @property
    def deps(self) -> BotDeps:
        return self.rt.deps

    @property
    def lang(self) -> Language:
        """The language of the member who tapped; every notice they see is in it."""
        return self.ctx.lang

    async def draw(self, oid: OccurrenceId, *, stay: bool, notice: str | None = None) -> None:
        if self.page is None:
            await self.nav.refresh(notice=notice)
        elif stay:
            await show_sheet(self.rt, self.page, self.actor, oid, notice=notice)
        else:
            await show_list(self.rt, self.page, self.actor, notice=notice)

    async def list(self, notice: str | None = None) -> None:
        if self.page is None:
            await self.nav.refresh(notice=notice)
        else:
            await show_list(self.rt, self.page, self.actor, notice=notice)


async def tap_of(
    rt: Nudges, query: CallbackQuery, actor: Actor, ctx: ScreenContext, nav: Navigator
) -> Tap:
    assert query.message is not None
    chat, mid = query.message.chat.id, query.message.message_id
    page = await rt.deps.nudge_store.page_at(chat, mid)
    rt.mem.notices.pop((chat, mid), None)
    return Tap(rt, actor, ctx, nav, chat, mid, page)


def intake_params(occ: Occurrence) -> IntakeQuestionParams | None:
    fact = (occ.payload or {}).get("fact")
    try:
        return IntakeQuestionParams(
            plant_id=occ.plant_id, fact=LazyFact(str(fact)), occurrence_id=occ.id
        )
    except ValueError:
        return None


async def log_watering(deps: BotDeps, actor: Actor, occ: Occurrence, op: str) -> None:
    """A direct care entry for a real watering or refill that a task no longer takes."""
    kind = CareKind.refill if occ.kind is TaskKind.refill else CareKind.water
    await deps.care.log_care(actor, occ.plant_id, CareInput(kind=kind), operation_id=op)


def thanks(lang: Language, occ: Occurrence, key: str) -> str:
    """The thank-you line for a recorded watering, or its refill variant."""
    return COPY.t(lang, f"{key}_refill" if occ.kind is TaskKind.refill else key)


async def claimant_or_resolver(deps: BotDeps, result: AlreadyResolved, lang: Language) -> str:
    return (
        (await deps.users.member(result.by)).display_name
        if result.by is not None
        else UI.t(lang, "word.unknown_member")
    )


async def claimant_name(deps: BotDeps, occ: Occurrence, lang: Language) -> str:
    return (
        (await deps.users.member(occ.claim.member_id)).display_name
        if occ.claim is not None
        else UI.t(lang, "word.unknown_member")
    )


def build_router(rt: Nudges) -> Router:
    router = Router(name="nudges")

    @router.callback_query(NaItem.filter())
    async def on_item(
        query: CallbackQuery,
        callback_data: NaItem,
        actor: Actor,
        ctx: ScreenContext,
        nav: Navigator,
    ) -> None:
        tap = await tap_of(rt, query, actor, ctx, nav)
        oid = callback_data.occurrence_id
        rt.mem.stale.pop((tap.chat, oid), None)
        try:
            occ = await tap.deps.tasks.get(oid)
        except NotFound:
            await tap.list(line(tap.lang, "gone"))
            return
        if occ.kind is TaskKind.intake_question:
            if occ.state not in OPEN:  # answered or withdrawn since the message was sent
                await tap.list(line(tap.lang, "question_done"))
                return
            params = intake_params(occ)
            if params is not None and nav.has_screen("intake_question"):
                await nav.open("intake_question", params)
                return
        if tap.page is None:
            await nav.open("action_sheet", OccurrenceParams(occurrence_id=oid))
            return
        await show_sheet(rt, tap.page, actor, oid)

    @router.callback_query(NaBack.filter())
    async def on_back(
        query: CallbackQuery, actor: Actor, ctx: ScreenContext, nav: Navigator
    ) -> None:
        await (await tap_of(rt, query, actor, ctx, nav)).list()

    @router.callback_query(NaAct.filter())
    async def on_act(
        query: CallbackQuery, callback_data: NaAct, actor: Actor, ctx: ScreenContext, nav: Navigator
    ) -> None:
        tap = await tap_of(rt, query, actor, ctx, nav)
        deps, oid, cb = tap.deps, callback_data.occurrence_id, callback_data
        rt.mem.stale.pop((tap.chat, oid), None)
        try:
            occ = await deps.tasks.get(oid)
            plant = await deps.inventory.plant(occ.plant_id)
        except NotFound:
            await tap.list(line(tap.lang, "gone"))
            return
        lang = tap.lang
        name = cb.act
        op = op_id(
            "tg",
            tap.chat,
            tap.mid,
            oid,
            cb.rev,
            name,
            int(cb.force),
            cb.level.value if cb.level else "",
        )
        if name == "claim":
            try:
                await deps.tasks.claim(actor, oid)
                notice = None
            except Refused:
                taken = await deps.tasks.get(oid)
                if taken.claim is not None and taken.claim.state is ClaimState.expired_unconfirmed:
                    notice = (
                        None  # the card says "claimed, not confirmed"; "is on it" would not be true
                    )
                else:
                    notice = COPY.t(lang, "note.on_it", who=await claimant_name(deps, taken, lang))
            except Conflict:
                notice = None
            await tap.draw(oid, stay=False, notice=notice)
        elif name == "snooze":
            tomorrow = ctx.today + timedelta(days=1)
            try:
                await deps.tasks.snooze(actor, oid, tomorrow)
                notice = None
            except (Refused, Conflict, ValidationFailed):
                again = await deps.tasks.get(
                    oid
                )  # a repeated tap finds it already snoozed: that is the first result
                snoozed = again.state is TaskState.snoozed and again.snoozed_until == tomorrow
                notice = None if snoozed else COPY.t(lang, "line.snooze_refused")
            await tap.draw(oid, stay=False, notice=notice)
        elif name == "too":
            await log_watering(deps, actor, occ, op)
            await tap.draw(oid, stay=False, notice=thanks(lang, occ, "line.thanks_too"))
        elif name in ("send", "retake"):
            rt.mem.photos.pop((tap.chat, oid), None)
            rt.mem.waits[tap.chat] = PhotoWait(
                oid, tap.mid if tap.page else None, ctx.now, complete=name == "send"
            )
            await tap.draw(oid, stay=True)
        elif name == "read":
            wording = await deps.care_advisor.check_wording(
                plant.id
            )  # English: only its codes are used
            if wording is None or cb.level is None:
                await tap.draw(oid, stay=True, notice=COPY.t(lang, "line.not_allowed"))
                return
            result = await deps.tasks.complete(
                actor,
                oid,
                cb.rev,
                CompletionInput(
                    response=TaskResponse.reading, check_kind=wording.check_kind, level=cb.level
                ),
                operation_id=op,
                override_stale=True,  # a reading is a record: it is never refused
            )
            notice = None
            if isinstance(
                result, AlreadyResolved
            ):  # handled meanwhile: the reading is still real care
                await deps.care.record_reading(
                    actor,
                    plant.id,
                    ReadingInput(check_kind=wording.check_kind, level=cb.level),
                    operation_id=op,
                )
                who = await claimant_or_resolver(deps, result, lang)
                notice = COPY.t(lang, "note.reading_too", who=who)
            await tap.draw(oid, stay=True, notice=notice)
        elif name in SIMPLE or name in OBSERVED:
            await complete(tap, occ, cb, op)
        else:
            await tap.list(COPY.t(lang, "line.not_allowed"))

    async def complete(tap: Tap, occ: Occurrence, cb: NaAct, op: str) -> None:
        deps, oid = tap.deps, occ.id
        if cb.act in OBSERVED:
            response = CompletionInput(response=TaskResponse.observed, observation=OBSERVED[cb.act])
        else:
            response = CompletionInput(response=SIMPLE[cb.act])
        lang = tap.lang
        medium = (await deps.inventory.plant(occ.plant_id)).medium
        check = await deps.engine.can_complete(oid, cb.rev, lang=lang)
        if (
            cb.force
            and isinstance(check, AlreadyResolved)
            and check.state is TaskState.superseded
            and occ.kind in WATERINGS
        ):  # superseded = advice changed: the occurrence stays so, the watering is still recorded
            await log_watering(deps, tap.actor, occ, op)
            await tap.draw(oid, stay=False, notice=thanks(lang, occ, "line.thanks_recorded"))
            return
        if isinstance(check, AdviceChanged) and not cb.force:
            rt.mem.stale[(tap.chat, oid)] = stale_changed(check, lang, medium)
            await tap.draw(oid, stay=True)
            return
        result: Any = (
            check
            if isinstance(check, AlreadyResolved)
            else await deps.tasks.complete(
                tap.actor, oid, cb.rev, response, operation_id=op, override_stale=cb.force
            )
        )
        if not isinstance(result, AdviceChanged):
            # the request is resolved (or was already): a photo wait armed for it must not take a later photo
            wait = rt.mem.waits.get(tap.chat)
            if wait is not None and wait.occurrence_id == oid:
                rt.mem.waits.pop(tap.chat, None)
        if isinstance(result, AdviceChanged):
            rt.mem.stale[(tap.chat, oid)] = stale_changed(result, lang, medium)
            await tap.draw(oid, stay=True)
        elif isinstance(result, Completed):
            await tap.draw(oid, stay=False)
            if cb.act == "found" and tap.nav.has_screen("triage"):
                await tap.nav.open("triage", TriageParams(plant_id=occ.plant_id))
        else:  # already handled: show who, and offer "I watered it too" on a watering
            await tap.draw(oid, stay=True)

    @router.callback_query(NaMore.filter())
    async def on_more(
        query: CallbackQuery,
        callback_data: NaMore,
        actor: Actor,
        ctx: ScreenContext,
        nav: Navigator,
    ) -> None:
        """Open a plant's More list on its page, or go back from it; the list is memory only."""
        tap = await tap_of(rt, query, actor, ctx, nav)
        if tap.page is None:
            await nav.refresh()
            return
        key = (tap.chat, tap.mid)
        nudge = await tap.deps.nudge_store.get(tap.page.nudge_id)
        content = nudge.content
        pinned = frozenset(tap.page.occurrence_ids)
        if (
            callback_data.act == "open"
            and isinstance(content, CareMessageContent | EveningReminderContent)
            and more_items(content, pinned, callback_data.plant_id)
        ):
            rt.mem.more[key] = callback_data.plant_id
        else:
            rt.mem.more.pop(key, None)
        await show_list(rt, tap.page, actor)

    @router.callback_query(NaBulk.filter())
    async def on_bulk(
        query: CallbackQuery,
        callback_data: NaBulk,
        actor: Actor,
        ctx: ScreenContext,
        nav: Navigator,
    ) -> None:
        tap = await tap_of(rt, query, actor, ctx, nav)
        page, deps, lang = tap.page, tap.deps, tap.lang
        if page is None:
            await nav.refresh()
            return
        key = (tap.chat, tap.mid)
        if callback_data.act == "no":
            rt.mem.bulk.pop(key, None)
            await tap.list()
            return
        if callback_data.act == "ask":
            ids: list[OccurrenceId] = []
            names: list[str] = []
            content = (await deps.nudge_store.get(page.nudge_id)).content
            hidden = (  # behind a More button: the button counts only what the page shows
                {i for u in units_of(content) if u.more is not None for i in u.ids}
                if isinstance(content, CareMessageContent | EveningReminderContent)
                else set()
            )
            for oid in page.occurrence_ids:
                if oid in hidden:
                    continue
                try:
                    occ = await deps.tasks.get(oid)
                    if occ.kind in WATERINGS and occ.state in OPEN:
                        names.append((await deps.inventory.plant(occ.plant_id)).nickname)
                        ids.append(oid)
                except NotFound:  # gone since the page was sent: not part of the preview
                    continue
            if len(ids) < 2:
                await tap.list(COPY.t(lang, "line.nothing_bulk"))
                return
            rt.mem.bulk[key] = tuple(ids)
            lines = [
                COPY.n(lang, "bulk.title", len(ids)),
                *[f"• {esc(n)}" for n in names],
                COPY.t(lang, "line.bulk_note"),
            ]
            view = View(
                text="\n".join(lines),
                rows=(
                    (
                        Button(
                            label=COPY.t(lang, "bulk.yes", n=len(ids)),
                            intent=ButtonIntent.done,
                            callback_data=NaBulk(act="go").pack(),
                        ),
                        Button(
                            label=COPY.t(lang, "btn.cancel"),
                            callback_data=NaBulk(act="no").pack(),
                        ),
                    ),
                ),
                back=False,
            )

            async def build(_compact: bool) -> View:
                return view

            await put(rt, tap.chat, tap.mid, build)
            return
        todo = rt.mem.bulk.pop(key, ())
        if not todo:
            await tap.list()
            return
        # each plant's care-state revision is part of the key: after an undo the same ids are a new batch,
        # and the stored result of the first one must not be replayed
        revs = []
        for oid in todo:
            try:
                plant = await deps.inventory.plant((await deps.tasks.get(oid)).plant_id)
                revs.append(f"{oid}@{plant.care_state_revision}")
            except NotFound:
                revs.append(f"{oid}@gone")
        digest = hashlib.sha256(",".join(revs).encode()).hexdigest()[:16]
        result = await deps.tasks.complete_bulk(
            actor, todo, operation_id=op_id("tg", tap.chat, tap.mid, "bulk", digest)
        )
        lines = []
        if result.completed:
            lines.append(COPY.n(lang, "bulk.marked", len(result.completed)))
        for skip in result.skipped:
            lines.append(await skip_line(deps, skip.occurrence_id, skip.reason, lang))
        await tap.list("\n".join(lines) or None)

    async def skip_line(deps: BotDeps, oid: OccurrenceId, reason: str, lang: Language) -> str:
        try:
            occ = await deps.tasks.get(oid)
            name = (await deps.inventory.plant(occ.plant_id)).nickname
        except NotFound:
            return COPY.t(lang, "line.skipped_gone")
        if reason == "already_resolved" and occ.state is not TaskState.superseded:
            who = (
                (await deps.users.member(occ.resolved_by)).display_name
                if occ.resolved_by is not None
                else UI.t(lang, "word.unknown_member")
            )
            return COPY.t(lang, "note.skip_handled", name=name, who=who)
        if reason in ("advice_changed", "already_resolved"):  # the rest: superseded by new advice
            return COPY.t(lang, "note.skip_changed", name=name)
        return COPY.t(lang, "note.skip_not_watering", name=name)

    @router.callback_query(NaUndo.filter())
    async def on_undo(
        query: CallbackQuery,
        callback_data: NaUndo,
        actor: Actor,
        ctx: ScreenContext,
        nav: Navigator,
    ) -> None:
        tap = await tap_of(rt, query, actor, ctx, nav)
        kind: Any = callback_data.kind
        target = (
            UndoTarget(kind="batch", batch_id=callback_data.batch)
            if kind == "batch"
            else UndoTarget(kind=kind, id=callback_data.target_id)
        )
        try:
            result = await tap.deps.care.undo(actor, target)
            notice = COPY.t(tap.lang, "line.undone" if result.undone else "line.already_undone")
        except Refused as exc:
            if exc.code != "undo_expired":
                raise
            notice = COPY.t(tap.lang, "line.too_late_undo")
        except PermissionDenied:
            notice = COPY.t(tap.lang, "line.not_allowed")
        sheet = rt.mem.sheets.get((tap.chat, tap.mid))
        if sheet is not None:
            await tap.draw(sheet, stay=True, notice=notice)
        else:
            await tap.list(notice)

    @router.callback_query(NaAck.filter())
    async def on_ack(query: CallbackQuery, callback_data: NaAck, actor: Actor) -> None:
        try:
            await rt.deps.nudge_store.acknowledge(callback_data.nudge_id, actor)
        except (Refused, PermissionDenied) as exc:
            logger.info("acknowledge refused", extra={"error_type": type(exc).__name__})
        except (
            NotFound
        ):  # the alert went with a purged plant: nothing left to acknowledge or redraw
            assert query.message is not None
            view = View(text=line(await rt.language(actor), "gone"), rows=(), back=False)

            async def build(_compact: bool) -> View:
                return view

            await put(rt, query.message.chat.id, query.message.message_id, build)
            return
        await rerender_nudge(rt, callback_data.nudge_id)

    @router.callback_query(NaCad.filter())
    async def on_cadence(
        query: CallbackQuery, callback_data: NaCad, actor: Actor, ctx: ScreenContext, nav: Navigator
    ) -> None:
        """Keep, half as often or stop for one plant's chore; an answer already given changes nothing."""
        tap = await tap_of(rt, query, actor, ctx, nav)
        page, deps, lang = tap.page, tap.deps, tap.lang
        if page is None:
            await nav.refresh()
            return
        cadence = CADENCE_ANSWERS.get(callback_data.act)
        try:
            kind = TaskKind(callback_data.kind)
        except ValueError:
            kind = None
        nudge = await deps.nudge_store.get(page.nudge_id)
        asked = isinstance(nudge.content, CareMessageContent) and any(
            q.plant_id == callback_data.plant_id and q.kind is kind
            for q in nudge.content.cadence_questions
        )
        if cadence is None or kind is None or not asked:
            await tap.list(COPY.t(lang, "line.cadence_gone"))
            return
        try:
            plant = await deps.inventory.plant(callback_data.plant_id)
        except NotFound:
            await tap.list(COPY.t(lang, "line.cadence_plant_gone"))
            return
        if (
            plant.added_at > nudge.created_at
        ):  # a new plant reusing a purged one's ID: not what was asked
            await tap.list(COPY.t(lang, "line.cadence_gone"))
            return
        nickname = plant.nickname
        who = f"{chore_word(kind, lang).capitalize()} ({nickname})"
        key = answer_key(callback_data.plant_id, kind)
        before = await answered_code(rt, callback_data.plant_id, kind)  # also an answer from Chores
        won = False
        if before is None:
            async with (
                rt.container.db.transaction() as session
            ):  # the answer is claimed first: one wins
                won = await deps.state.set_if_absent(session, key, callback_data.act)
            if not won:
                before = await answered_code(rt, callback_data.plant_id, kind)
                if (
                    before is None and key not in rt.mem.cadence_inflight
                ):  # a claim with no engine answer and no call under way (a crash): take it over
                    async with rt.container.db.transaction() as session:
                        await deps.state.delete(session, key)
                        won = await deps.state.set_if_absent(session, key, callback_data.act)
        if not won:
            said = said_word(lang, before)
            await tap.list(COPY.t(lang, "cadence.stale", who=who, said=said))
            return
        refusal = None
        rt.mem.cadence_inflight.add(key)
        try:
            await deps.engine.set_chore_cadence(actor, callback_data.plant_id, kind, cadence)
        except PermissionDenied:
            refusal = COPY.t(lang, "line.not_allowed")
        except NotFound:
            refusal = COPY.t(lang, "line.cadence_plant_gone")
        except ValidationFailed:
            refusal = COPY.t(lang, "line.cadence_not_a_chore")
        except Exception:  # nothing was set: the claim goes, so the question can be answered again
            async with rt.container.db.transaction() as session:
                await deps.state.delete(session, key)
            raise
        finally:
            rt.mem.cadence_inflight.discard(key)
        if refusal is not None:
            async with rt.container.db.transaction() as session:  # the engine refused: still open
                await deps.state.delete(session, key)
            await tap.list(refusal)
            return
        await rerender_nudge(rt, page.nudge_id)  # every member's copy shows the answer

    @router.callback_query(NaCq.filter())
    async def on_claim_answer(
        query: CallbackQuery, callback_data: NaCq, actor: Actor, ctx: ScreenContext, nav: Navigator
    ) -> None:
        tap = await tap_of(rt, query, actor, ctx, nav)
        notice: str | None = None
        try:
            occ = await tap.deps.tasks.get(callback_data.occurrence_id)  # NotFound: handled below
            if callback_data.act == "yes" and occ.state is TaskState.superseded:
                # advice changed meanwhile; "Yes, watered" is still real care (care-rules 5.3)
                await log_watering(
                    tap.deps,
                    actor,
                    occ,
                    op_id("tg", tap.chat, tap.mid, occ.id, "cq"),
                )
            else:
                await tap.deps.tasks.answer_claim(
                    actor, callback_data.occurrence_id, watered=callback_data.act == "yes"
                )
        except Refused as exc:
            logger.info("claim answer refused", extra={"error_type": type(exc).__name__})
            if exc.code == "no_claim" and callback_data.act == "yes":
                # the claim was dropped (snoozed, done, cancelled): "Yes, watered" is still real care
                try:
                    occ = await tap.deps.tasks.get(callback_data.occurrence_id)
                    if not (occ.state is TaskState.done and occ.resolved_by == actor.member_id):
                        await log_watering(
                            tap.deps, actor, occ, op_id("tg", tap.chat, tap.mid, occ.id, "cq")
                        )
                    # else: this member's own earlier tap completed it (a double tap): already recorded once
                    notice = thanks(tap.lang, occ, "line.thanks_recorded")
                except (Refused, Conflict, PermissionDenied, NotFound) as inner:
                    logger.info("watering not recorded", extra={"error_type": type(inner).__name__})
        except (Conflict, PermissionDenied, NotFound) as exc:
            logger.info("claim answer refused", extra={"error_type": type(exc).__name__})
        if tap.page is not None:
            nudge = await tap.deps.nudge_store.get(tap.page.nudge_id)
            if nudge.kind is NudgeKind.claim_question and isinstance(
                nudge.content, ClaimQuestionContent
            ):
                await show_list(rt, tap.page, actor, notice=notice)

    return router

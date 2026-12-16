"""The nudges sub-package of the bot (T40): delivery, care messages, action sheets and shared state.

It provides the NudgeSink the engine's release job calls, the `action_sheet` screen Today items open, the
Today annotations (claims, done-by lines) and the subscribers that keep every member's copy in step.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping

from plantnurse.bot.nudges import events
from plantnurse.bot.nudges.callbacks import (
    NaAck,
    NaAct,
    NaBack,
    NaBulk,
    NaCad,
    NaCq,
    NaItem,
    NaUndo,
)
from plantnurse.bot.nudges.constants import CADENCE_KEY, PHOTO_PRIORITY
from plantnurse.bot.nudges.copy import COPY
from plantnurse.bot.nudges.handlers import build_router, intake_params
from plantnurse.bot.nudges.photo import photo_fallback
from plantnurse.bot.nudges.render import OPEN, make_ctx
from plantnurse.bot.nudges.runtime import Nudges
from plantnurse.bot.nudges.sheets import render_sheet
from plantnurse.bot.nudges.sink import BotNudgeSink
from plantnurse.bot.ui.nav import Redirect
from plantnurse.domain.bot_framework import (
    BotExtensions,
    OccurrenceParams,
    PhotoFallbackEntry,
    Screen,
    ScreenContext,
    TodayAnnotationsEntry,
    View,
)
from plantnurse.domain.enums import ClaimState, TaskKind, TaskState
from plantnurse.domain.events import PlantPurgedEvent
from plantnurse.domain.ids import OccurrenceId
from plantnurse.domain.nudges import NudgeSink
from plantnurse.domain.services import Occurrence

CALLBACKS = (NaItem, NaBack, NaAct, NaBulk, NaUndo, NaAck, NaCq, NaCad)


class ActionSheetScreen(Screen[OccurrenceParams]):
    """The action sheet of one occurrence, opened from a Today item."""

    name = "action_sheet"
    code = "na"
    params_model = OccurrenceParams

    def __init__(self, rt: Nudges) -> None:
        self._rt = rt

    async def render(self, ctx: ScreenContext, params: OccurrenceParams) -> View:
        occ = await ctx.deps.tasks.get(params.occurrence_id)
        if occ.kind is TaskKind.intake_question and occ.state in OPEN:  # not one already closed
            intake = intake_params(occ)
            if intake is not None and self._rt.registry.screen("intake_question") is not None:
                raise Redirect("intake_question", intake, replace=True)
        c = await make_ctx(self._rt, ctx.actor, lang=ctx.lang)
        return await render_sheet(c, ctx.chat_id, params.occurrence_id, surface="screen")


def claim_annotations(
    rt: Nudges,
) -> Callable[[ScreenContext, tuple[Occurrence, ...]], Awaitable[Mapping[OccurrenceId, str]]]:
    async def annotate(
        ctx: ScreenContext, occurrences: tuple[Occurrence, ...]
    ) -> Mapping[OccurrenceId, str]:
        """Plain text lines for Today: who is on a watering, and who did an item."""
        found: dict[OccurrenceId, str] = {}
        for occ in occurrences:
            claim = occ.claim
            if (
                claim is not None
                and claim.state is not ClaimState.released
                and occ.state in (TaskState.open, TaskState.snoozed)
            ):
                who = (await ctx.deps.users.member(claim.member_id)).display_name
                key = (
                    "claim.unconfirmed"
                    if claim.state is ClaimState.expired_unconfirmed
                    else "claim.active"
                )
                found[occ.id] = COPY.t(ctx.lang, key, who=who)
            elif occ.state is TaskState.done and occ.resolved_by is not None:
                who = (await ctx.deps.users.member(occ.resolved_by)).display_name
                found[occ.id] = COPY.t(ctx.lang, "ann.done_by", who=who)
        return found

    return annotate


def register_bot(ext: BotExtensions) -> None:
    """Add this package's routers, screens and slot entries, and provide the NudgeSink."""
    rt = Nudges(ext.container)
    for factory in CALLBACKS:
        ext.callbacks.add(factory)
    ext.routers.add(build_router(rt))
    ext.screens.add(ActionSheetScreen(rt))
    ext.task_sheet.set("action_sheet")
    ext.today_annotations.add(
        TodayAnnotationsEntry(key="claims_and_done", order=10, annotate=claim_annotations(rt))
    )
    ext.photo_fallbacks.add(
        PhotoFallbackEntry(key="nudges_photo", priority=PHOTO_PRIORITY, handle=photo_fallback(rt))
    )
    ext.container.provide(NudgeSink, BotNudgeSink(rt))
    events.subscribe(rt)

    async def forget_answers(event: PlantPurgedEvent) -> None:
        """A purged plant's cadence answers go with it: its ID is reused by the next plant."""
        prefix = f"{CADENCE_KEY}{int(event.plant_id)}:"
        state = ext.container.state_for("bot")
        for key in await state.list(prefix):
            async with ext.container.db.transaction() as session:
                await state.delete(session, key)

    ext.container.events.subscribe(PlantPurgedEvent, "bot.nudges.plant_purged", forget_answers)

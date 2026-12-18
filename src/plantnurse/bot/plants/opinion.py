"""Second opinion on a plant's diagnosis (admin; brief step 10)."""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from plantnurse.bot.plants.callbacks import SoCb
from plantnurse.bot.plants.common import make_router, shown
from plantnurse.bot.plants.copy import COPY
from plantnurse.bot.plants.triage import plan_view_blocks, split_text
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import SendState, TelegramOut
from plantnurse.bot.ui.text import esc
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import SecondOpinionResult
from plantnurse.domain.bot_framework import BotDeps, ScreenContext, View
from plantnurse.domain.care_advisor import PlanView
from plantnurse.domain.enums import Language, PlanKind, SecondOpinionReason
from plantnurse.domain.errors import AIError
from plantnurse.domain.ids import HealthLogId, PlantId
from plantnurse.domain.services import SecondOpinion

logger = logging.getLogger(__name__)

PENDING = "so_pending"  # flow data: the saved opinion whose send was not confirmed, per plant


def opinion_blocks(
    nickname: str,
    result: SecondOpinionResult,
    plan: PlanView | None,
    today: date,
    lang: Language = Language.en,
    *,
    had_diagnosis: bool = True,
) -> list[str]:
    """The opinion's texts are already in the reader's language (see localized).

    With no diagnosis to check, "the first diagnosis holds" would invent one: the card says so instead."""
    opinion = result.opinion
    applied = not result.superseded and result.health_log_id is not None
    blocks = [COPY.t(lang, "so.head", name=esc(nickname))]
    if opinion.diagnosis_holds:
        blocks.append(COPY.t(lang, "so.holds" if had_diagnosis else "so.no_diagnosis"))
    else:
        blocks.append(COPY.t(lang, "so.may_be_wrong"))
    if opinion.revised_cause is not None:
        cause = opinion.revised_cause
        blocks.append(
            COPY.t(lang, "so.cause", label=esc(cause.label), evidence=esc(cause.evidence))
        )
    if not applied:  # ai-routes 5.3: superseded means nothing was recorded, so no plan to show
        blocks.append(COPY.t(lang, "so.not_applied"))
    elif opinion.revised_plan is not None:
        # the guarded view, never the raw plan: held steps stay marked on hold
        blocks += (
            plan_view_blocks(plan, COPY.t(lang, "so.revised_plan"), today, lang)
            if plan
            else [COPY.t(lang, "so.plan_pending")]
        )
    if opinion.notes:
        blocks.append(esc(opinion.notes))
    return blocks


async def localized(
    deps: BotDeps, lang: Language, result: SecondOpinionResult
) -> SecondOpinionResult:
    """The opinion's model-written texts in the reader's language (Translations.show, one call)."""
    if lang is Language.en:
        return result
    opinion = result.opinion
    cause = opinion.revised_cause
    texts = [*([cause.label, cause.evidence] if cause is not None else []), opinion.notes]
    got = iter(await shown(deps, lang, *texts))
    update: dict[str, object] = {}
    if cause is not None:
        update["revised_cause"] = cause.model_copy(
            update={"label": next(got), "evidence": next(got)}
        )
    update["notes"] = next(got)
    return result.model_copy(update={"opinion": opinion.model_copy(update=update)})


async def _unseen_opinion(
    deps: BotDeps, state: FSMContext, plant_id: PlantId
) -> tuple[SecondOpinionResult, bool] | None:
    """The saved opinion that did not arrive last time, read back from Health (no AI call).

    Only while it is still the plant's latest second opinion; any other record clears the note."""
    data = await state.get_data()
    pending = dict(data.get(PENDING) or {})
    note = pending.get(str(int(plant_id)))
    if note is None:
        return None
    latest = await deps.health.plans(plant_id, kinds=(PlanKind.second_opinion,))
    entry = max(latest, key=lambda e: e.id, default=None)
    if entry is None or int(entry.id) != note["log"] or entry.payload is None:
        await _forget(state, plant_id)
        return None
    opinion = SecondOpinion.model_validate(entry.payload)
    result = SecondOpinionResult(
        kind="second_opinion",
        plant_id=plant_id,
        reason=SecondOpinionReason.admin_request,
        opinion=opinion,
        health_log_id=entry.id,
        superseded=False,
        from_cache=True,
        served_model="saved",
    )
    return result, bool(note["had"])


async def _remember(
    state: FSMContext, plant_id: PlantId, log_id: HealthLogId, *, had_diagnosis: bool
) -> None:
    data = await state.get_data()
    pending = dict(data.get(PENDING) or {})
    pending[str(int(plant_id))] = {"log": int(log_id), "had": had_diagnosis}
    await state.update_data({PENDING: pending})


async def _forget(state: FSMContext, plant_id: PlantId) -> None:
    data = await state.get_data()
    pending = dict(data.get(PENDING) or {})
    if pending.pop(str(int(plant_id)), None) is not None:
        await state.update_data({PENDING: pending})


def build_router() -> Any:
    router = make_router("plants_opinion")

    @router.callback_query(SoCb.filter())
    async def on_second_opinion(
        query: CallbackQuery,
        callback_data: SoCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        out: TelegramOut,
        state: FSMContext,
    ) -> None:
        lang = ctx.lang
        plant = await deps.inventory.plant(callback_data.plant_id)
        if not actor.is_admin:  # the button is hidden from helpers; this is a button they never saw
            await nav.refresh(notice=COPY.t(lang, "line.not_allowed"))
            return
        if plant.archived_at is not None:  # a card sent before archiving keeps its button
            await nav.refresh(notice=COPY.t(lang, "line.archived"))
            return
        unseen = await _unseen_opinion(
            deps, state, plant.id
        )  # asked again: show the saved one, free
        if unseen is not None:
            result, had_diagnosis = unseen
        else:
            had_diagnosis = await deps.health.open_diagnosis(plant.id) is not None
            fresh: Any = None
            try:
                async with nav.working():
                    fresh = await deps.intelligence.second_opinion(
                        plant.id, SecondOpinionReason.admin_request, actor
                    )
            except AIError:
                fresh = None
            if not isinstance(fresh, SecondOpinionResult):
                await nav.refresh(notice=COPY.t(lang, "so.unavailable"))
                return
            result = fresh
        chat_id = query.from_user.id
        view = (
            await deps.care_advisor.current_plan(plant.id, lang=lang)
            if result.opinion.revised_plan is not None and not result.superseded
            else None
        )
        result = await localized(deps, lang, result)
        blocks = opinion_blocks(
            plant.nickname, result, view, ctx.today, lang, had_diagnosis=had_diagnosis
        )
        delivered = True
        for text in split_text(blocks):
            sent = await out.send(chat_id, View(text=text))
            if sent.message_id is not None:
                await deps.message_map.record(chat_id, sent.message_id, plant.id)
            elif sent.state is not SendState.sent:
                delivered = (
                    False  # the opinion is recorded already: say so, and send no later part first
                )
                break
        if delivered:
            await _forget(state, plant.id)
            await nav.refresh()
        else:
            logger.warning("second opinion not delivered plant=%s", int(plant.id))
            if result.health_log_id is not None:  # saved: asking again shows it, with no new call
                await _remember(state, plant.id, result.health_log_id, had_diagnosis=had_diagnosis)
            await nav.refresh(notice=COPY.t(lang, "so.not_delivered"))

    return router

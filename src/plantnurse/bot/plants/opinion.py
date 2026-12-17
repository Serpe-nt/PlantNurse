"""Second opinion on a plant's diagnosis (admin; brief step 10)."""

from __future__ import annotations

from datetime import date
from typing import Any

from aiogram.types import CallbackQuery

from plantnurse.bot.plants.callbacks import SoCb
from plantnurse.bot.plants.common import make_router, shown
from plantnurse.bot.plants.copy import COPY
from plantnurse.bot.plants.triage import plan_view_blocks, split_text
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.bot.ui.text import esc
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import SecondOpinionResult
from plantnurse.domain.bot_framework import BotDeps, ScreenContext, View
from plantnurse.domain.care_advisor import PlanView
from plantnurse.domain.enums import Language, SecondOpinionReason
from plantnurse.domain.errors import AIError


def opinion_blocks(
    nickname: str,
    result: SecondOpinionResult,
    plan: PlanView | None,
    today: date,
    lang: Language = Language.en,
) -> list[str]:
    """The opinion's texts are already in the reader's language (see localized)."""
    opinion = result.opinion
    applied = not result.superseded and result.health_log_id is not None
    blocks = [COPY.t(lang, "so.head", name=esc(nickname))]
    blocks.append(COPY.t(lang, "so.holds" if opinion.diagnosis_holds else "so.may_be_wrong"))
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
    ) -> None:
        lang = ctx.lang
        plant = await deps.inventory.plant(callback_data.plant_id)
        if not actor.is_admin:  # the button is hidden from helpers; this is a button they never saw
            await nav.refresh(notice=COPY.t(lang, "line.not_allowed"))
            return
        if plant.archived_at is not None:  # a card sent before archiving keeps its button
            await nav.refresh(notice=COPY.t(lang, "line.archived"))
            return
        result: Any = None
        try:
            async with nav.working():
                result = await deps.intelligence.second_opinion(
                    plant.id, SecondOpinionReason.admin_request, actor
                )
        except AIError:
            result = None
        if not isinstance(result, SecondOpinionResult):
            await nav.refresh(notice=COPY.t(lang, "so.unavailable"))
            return
        chat_id = query.from_user.id
        view = (
            await deps.care_advisor.current_plan(plant.id, lang=lang)
            if result.opinion.revised_plan is not None and not result.superseded
            else None
        )
        result = await localized(deps, lang, result)
        for text in split_text(opinion_blocks(plant.nickname, result, view, ctx.today, lang)):
            sent = await out.send(chat_id, View(text=text))
            if sent.message_id is not None:
                await deps.message_map.record(chat_id, sent.message_id, plant.id)
        await nav.refresh()

    return router

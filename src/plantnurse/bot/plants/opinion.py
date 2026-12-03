"""Second opinion on a plant's diagnosis (admin; brief step 10)."""

from __future__ import annotations

from typing import Any

from aiogram.types import CallbackQuery

from plantnurse.bot.plants.callbacks import SoCb
from plantnurse.bot.plants.common import make_router
from plantnurse.bot.plants.constants import NOT_ALLOWED_LINE
from plantnurse.bot.plants.triage import split_text, staged_plan_blocks
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.bot.ui.text import esc
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import SecondOpinionResult
from plantnurse.domain.bot_framework import BotDeps, View
from plantnurse.domain.enums import SecondOpinionReason
from plantnurse.domain.errors import AIError

UNAVAILABLE = "A second opinion is not available right now."


def opinion_blocks(nickname: str, result: SecondOpinionResult) -> list[str]:
    opinion = result.opinion
    blocks = [f"🔎 <b>{esc(nickname)}</b> · second opinion"]
    blocks.append(
        "The first diagnosis holds."
        if opinion.diagnosis_holds
        else "The first diagnosis may not be right."
    )
    if opinion.revised_cause is not None:
        cause = opinion.revised_cause
        blocks.append(f"Likelier cause (an estimate): {esc(cause.label)}. {esc(cause.evidence)}")
    if opinion.revised_plan is not None:
        blocks += staged_plan_blocks(opinion.revised_plan, "<b>Revised plan</b>")
    if opinion.notes:
        blocks.append(esc(opinion.notes))
    return blocks


def build_router() -> Any:
    router = make_router("plants_opinion")

    @router.callback_query(SoCb.filter())
    async def on_second_opinion(
        query: CallbackQuery,
        callback_data: SoCb,
        actor: Actor,
        deps: BotDeps,
        nav: Navigator,
        out: TelegramOut,
    ) -> None:
        plant = await deps.inventory.plant(callback_data.plant_id)
        if not actor.is_admin:  # the button is hidden from helpers; this is a button they never saw
            await nav.refresh(notice=NOT_ALLOWED_LINE)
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
            await nav.refresh(notice=UNAVAILABLE)
            return
        chat_id = query.from_user.id
        for text in split_text(opinion_blocks(plant.nickname, result)):
            sent = await out.send(chat_id, View(text=text))
            if sent.message_id is not None:
                await deps.message_map.record(chat_id, sent.message_id, plant.id)
        await nav.refresh()

    return router

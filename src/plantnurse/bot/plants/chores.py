"""Edit, Chores: the plant's changed chores, each with "Back to normal" (care-rules.md 7.11)."""

from __future__ import annotations

from contextlib import suppress
from typing import Any

from aiogram.types import CallbackQuery

from plantnurse.bot.plants.callbacks import ChoreCb
from plantnurse.bot.plants.common import make_router
from plantnurse.bot.plants.constants import NOT_ALLOWED_LINE
from plantnurse.bot.ui.chores import CADENCE_WORD, changed_chores, chore_word
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import ARCHIVED_MARK, TASK_MARK
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    Button,
    PlantParams,
    Screen,
    ScreenContext,
    View,
)
from plantnurse.domain.enums import ChoreCadence, TaskKind
from plantnurse.domain.errors import NotFound, PermissionDenied, ValidationFailed

GONE_PLANT_LINE = "That plant is no longer here."
NOT_A_CHORE_LINE = "That chore cannot be changed."
NONE_LINE = "No chore has been changed."
ARCHIVED_LINE = "This plant is archived. Restore it to change its chores."


class EditChoresScreen(Screen[PlantParams]):
    name = "edit_chores"
    code = "pco"
    params_model = PlantParams

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: PlantParams) -> View:
        deps = ctx.deps
        try:
            plant = await deps.inventory.plant(params.plant_id)
        except NotFound:  # purged while the screen was open: expected, said plainly
            return View(text=f"🔧 <b>Chores</b>\n{GONE_PLANT_LINE}")
        head = f"🔧 <b>{esc(plant.nickname)}</b> · Chores"
        if not ctx.actor.can_log_care:  # the Engine lets the admin and any helper set a cadence
            return View(text=f"{head}\nOnly the household's members can change it.")
        if (
            plant.archived_at is not None
        ):  # the engine refuses an archived plant: say so, not "none"
            return View(text=f"{head}\n{ARCHIVED_MARK} {ARCHIVED_LINE}")
        chores = await changed_chores(deps.engine, plant.id)
        if not chores:
            return View(text=f"{head}\n{NONE_LINE}")
        lines = [head]
        rows: list[tuple[Button, ...]] = []
        for kind, cadence in chores.items():
            lines.append(
                f"{TASK_MARK[kind]} {esc(chore_word(kind).capitalize())}: {CADENCE_WORD[cadence]}"
            )
            rows.append(
                (
                    Button(
                        label=f"↩ {chore_word(kind).capitalize()}: back to normal",
                        callback_data=ChoreCb(plant_id=plant.id, kind=kind.value).pack(),
                    ),
                )
            )
        return View(text="\n".join(lines), rows=tuple(rows))


def build_router() -> Any:
    router = make_router("plants_chores")

    @router.callback_query(ChoreCb.filter())
    async def on_back_to_normal(
        query: CallbackQuery,
        callback_data: ChoreCb,
        actor: Actor,
        deps: BotDeps,
        nav: Navigator,
    ) -> None:
        notice: str | None = None
        try:
            kind = TaskKind(callback_data.kind)
            await deps.engine.set_chore_cadence(
                actor, callback_data.plant_id, kind, ChoreCadence.normal
            )
        except PermissionDenied:
            notice = NOT_ALLOWED_LINE
        except NotFound:
            notice = GONE_PLANT_LINE
            with suppress(NotFound):  # an archived plant is still there
                if (await deps.inventory.plant(callback_data.plant_id)).archived_at is not None:
                    notice = ARCHIVED_LINE
        except (ValidationFailed, ValueError):
            notice = NOT_A_CHORE_LINE
        await nav.refresh(notice=notice)

    return router

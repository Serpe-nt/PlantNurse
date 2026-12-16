"""Edit, Chores: the plant's changed chores, each with "Back to normal" (care-rules.md 7.11)."""

from __future__ import annotations

from contextlib import suppress
from typing import Any

from aiogram.types import CallbackQuery

from plantnurse.bot.plants.callbacks import ChoreCb
from plantnurse.bot.plants.common import make_router
from plantnurse.bot.plants.copy import COPY
from plantnurse.bot.ui.chores import changed_chores, chore_word
from plantnurse.bot.ui.copy import cadence_word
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


class EditChoresScreen(Screen[PlantParams]):
    name = "edit_chores"
    code = "pco"
    params_model = PlantParams

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: PlantParams) -> View:
        deps = ctx.deps
        lang = ctx.lang
        try:
            plant = await deps.inventory.plant(params.plant_id)
        except NotFound:  # purged while the screen was open: expected, said plainly
            return View(text=COPY.t(lang, "chores.head_gone", line=COPY.t(lang, "chores.gone")))
        head = COPY.t(lang, "chores.head", name=esc(plant.nickname))
        if not ctx.actor.can_log_care:  # the Engine lets the admin and any helper set a cadence
            return View(text=f"{head}\n{COPY.t(lang, 'chores.members_only')}")
        if (
            plant.archived_at is not None
        ):  # the engine refuses an archived plant: say so, not "none"
            return View(text=f"{head}\n{ARCHIVED_MARK} {COPY.t(lang, 'chores.archived')}")
        chores = await changed_chores(deps.engine, plant.id)
        if not chores:
            return View(text=f"{head}\n{COPY.t(lang, 'chores.none')}")
        lines = [head]
        rows: list[tuple[Button, ...]] = []
        for kind, cadence in chores.items():
            word = chore_word(kind, lang).capitalize()
            lines.append(f"{TASK_MARK[kind]} {esc(word)}: {cadence_word(lang, cadence)}")
            rows.append(
                (
                    Button(
                        label=f"↩ {word}: {cadence_word(lang, ChoreCadence.normal)}",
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
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
    ) -> None:
        lang = ctx.lang
        notice: str | None = None
        try:
            kind = TaskKind(callback_data.kind)
            await deps.engine.set_chore_cadence(
                actor, callback_data.plant_id, kind, ChoreCadence.normal
            )
        except PermissionDenied:
            notice = COPY.t(lang, "line.not_allowed")
        except NotFound:
            notice = COPY.t(lang, "chores.gone")
            with suppress(NotFound):  # an archived plant is still there
                if (await deps.inventory.plant(callback_data.plant_id)).archived_at is not None:
                    notice = COPY.t(lang, "chores.archived")
        except (ValidationFailed, ValueError):
            notice = COPY.t(lang, "chores.not_a_chore")
        await nav.refresh(notice=notice)

    return router

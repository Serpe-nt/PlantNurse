"""A second test sub-package: a task sheet and an intake question, to see how the core hands over."""

from __future__ import annotations

from plantnurse.domain.bot_framework import (
    BotExtensions,
    IntakeQuestionParams,
    OccurrenceParams,
    Screen,
    ScreenContext,
    View,
)


class SheetScreen(Screen[OccurrenceParams]):
    name = "tsheet"
    code = "tsh"
    params_model = OccurrenceParams

    async def render(self, ctx: ScreenContext, params: OccurrenceParams) -> View:
        return View(text=f"sheet for occurrence {params.occurrence_id}")


class IntakeScreen(Screen[IntakeQuestionParams]):
    name = "intake_question"
    code = "tiq"
    params_model = IntakeQuestionParams

    async def render(self, ctx: ScreenContext, params: IntakeQuestionParams) -> View:
        return View(text=f"question {params.fact.value} about plant {params.plant_id}")


def register_bot(ext: BotExtensions) -> None:
    ext.screens.add(SheetScreen())
    ext.screens.add(IntakeScreen())
    ext.task_sheet.set("tsheet")

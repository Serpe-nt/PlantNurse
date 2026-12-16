"""One overdue-trouble alert per overdue occurrence must not print the same line twice under one item."""

from __future__ import annotations

from typing import Any

from plantnurse.bot.plants.common import advice_lines
from plantnurse.domain.engine import AdviceAlert
from plantnurse.domain.enums import Language, TaskKind
from tests.bot.nudges.conftest import HELPER, Runner

LINE = "A plant in trouble has a care task two days overdue."


def repeat_alerts(runner: Runner) -> None:
    engine = runner.world.engine
    real = engine.guarded_advice

    async def twice(plant_id: Any, *, lang: Language = Language.en) -> Any:
        advice = await real(plant_id)
        alert = AdviceAlert(kind="urgent", summary=LINE)
        return advice.model_copy(update={"alerts": (alert, alert, *advice.alerts)})

    engine.guarded_advice = twice


async def test_repeated_alert_summaries_appear_once_on_the_sheet(runner: Runner) -> None:
    repeat_alerts(runner)
    await runner.sheet("monstera", TaskKind.water, days_late=2)
    assert runner.text(HELPER).count(LINE) == 1


async def test_repeated_alert_summaries_appear_once_in_the_plant_advice_lines(
    runner: Runner,
) -> None:
    repeat_alerts(runner)
    advice = await runner.world.engine.guarded_advice(runner.plant("monstera"))
    assert len(advice.alerts) >= 2
    assert advice_lines(advice).count(f"⚠️ {LINE}") == 1


async def test_repeated_alert_summaries_appear_once_per_item(runner: Runner) -> None:
    repeat_alerts(runner)
    items = [
        await runner.item("monstera", TaskKind.water, days_late=2),
        await runner.item("monstera", TaskKind.check, days_late=2),
    ]
    await runner.create(await runner.care_content(items), ["anna"])
    await runner.release()
    text = runner.text(HELPER)
    assert text.count(LINE) == 2  # once under each of the two items, not twice

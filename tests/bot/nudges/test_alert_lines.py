"""One overdue-trouble alert per overdue occurrence must not print the same line twice under one item."""

from __future__ import annotations

from typing import Any

from plantnurse.domain.engine import AdviceAlert
from plantnurse.domain.enums import TaskKind
from tests.bot.nudges.conftest import HELPER, Runner

LINE = "A plant in trouble has a care task two days overdue."


async def test_repeated_alert_summaries_appear_once_per_item(runner: Runner) -> None:
    engine = runner.world.engine
    real = engine.guarded_advice

    async def twice(plant_id: Any) -> Any:
        advice = await real(plant_id)
        alert = AdviceAlert(kind="urgent", summary=LINE)
        return advice.model_copy(update={"alerts": (alert, alert, *advice.alerts)})

    engine.guarded_advice = twice
    items = [
        await runner.item("monstera", TaskKind.water, days_late=2),
        await runner.item("monstera", TaskKind.check, days_late=2),
    ]
    await runner.create(await runner.care_content(items), ["anna"])
    await runner.release()
    text = runner.text(HELPER)
    assert text.count(LINE) == 2  # once under each of the two items, not twice

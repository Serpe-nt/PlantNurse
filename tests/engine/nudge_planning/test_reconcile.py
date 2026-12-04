"""Planning reconciles occurrences first (engine.md section 4 rule 2), whatever order events arrived in."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from plantnurse.container import JobRunner
from plantnurse.domain.enums import DecisionAction, TaskOrigin
from plantnurse.engine.care_windows import reconcile_occurrences
from plantnurse.engine.nudge_planning import planner as planner_module
from tests.engine.conftest import proposal
from tests.engine.nudge_planning.conftest import NudgeWorld
from tests.engine.support import past_calibration


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What the planner did, in order: "reconcile" and "plan" (the care message step)."""
    log: list[str] = []
    real_plan: Callable[..., Awaitable[None]] = planner_module.Planner.plan_care_message

    async def reconcile(container: Any, day: Any) -> None:
        log.append("reconcile")
        await reconcile_occurrences(container, day)

    async def plan_care_message(self: Any, now: Any) -> None:
        log.append("plan")
        await real_plan(self, now)

    monkeypatch.setattr(planner_module, "reconcile_occurrences", reconcile)
    monkeypatch.setattr(planner_module.Planner, "plan_care_message", plan_care_message)
    return log


async def decision_occurrences(nw: NudgeWorld) -> list[Any]:
    return [o for o in await nw.w.tasks.open_all() if o.origin is TaskOrigin.decision]


def watering_due_today(nw: NudgeWorld) -> None:
    nw.w.advisor.reply = lambda s: proposal(
        s, action=DecisionAction.water, due_in_days=0, review_in_days=1
    )


async def test_the_plan_job_reconciles_before_it_plans(
    nudge_world: NudgeWorld, calls: list[str]
) -> None:
    nw = nudge_world
    watering_due_today(nw)
    await past_calibration(nw.w)
    # the evaluation stored its decisions, but the events (and so T35's subscriber) were not delivered
    await nw.w.container.get(JobRunner).run_now("engine.evaluate", nw.clock.now())
    assert await decision_occurrences(nw) == []
    await nw.w.container.jobs.get("engine.plan").fn(nw.clock.now())
    assert calls and calls[0] == "reconcile" and "plan" in calls
    assert calls.index("reconcile") < calls.index("plan")
    assert len(await decision_occurrences(nw)) == 1  # the item planning then worked from


async def test_the_evaluation_completed_handler_reconciles_before_it_plans(
    nudge_world: NudgeWorld, calls: list[str]
) -> None:
    nw = nudge_world
    watering_due_today(nw)
    await past_calibration(nw.w)
    # T35's own subscriber is out of the way, so only planning can bring the occurrence about
    subscription = nw.w.container.events._subs["engine.care_windows.decision_stored"]

    async def nothing(event: Any) -> None:
        return None

    object.__setattr__(subscription, "handler", nothing)
    await nw.evaluate()  # the engine.evaluate job only; evaluation_completed is then delivered
    assert "reconcile" in calls and calls.index("reconcile") < calls.index("plan")
    assert len(await decision_occurrences(nw)) == 1
    assert nw.w.container.jobs.get("engine.plan") is not None
    assert await nw.w.events("evaluation_completed") != []

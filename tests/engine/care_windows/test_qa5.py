"""QA round 5 (2026-12-16), engine windows: a watering tie, and an undone reading."""

from __future__ import annotations

from datetime import timedelta

from plantnurse.domain.enums import CheckKind, DecisionAction, ReadingLevel, TaskKind, TaskState
from plantnurse.domain.services import UndoTarget
from tests.engine.care_windows.conftest import occurrences_of, planner_of
from tests.engine.care_windows.test_occurrences import evaluate
from tests.engine.conftest import EngineWorld, proposal
from tests.engine.support import MIN, past_calibration, read_ago


async def test_a_watering_recorded_at_the_decision_instant_counts_as_later(
    engine_world: EngineWorld,
) -> None:
    w = engine_world  # QA5 care-windows-2: the docstring said the opposite of the code; the code is the rule
    pid = await w.new_plant()
    at = w.clock.now()
    await w.watering(pid, happened_at=at, recorded_at=at)
    planner = planner_of(w)
    assert await planner._watered_since(pid, at)
    assert not await planner._watered_since(pid, at + timedelta(seconds=1))


async def test_undoing_the_reading_that_superseded_a_decision_watering_brings_the_watering_back(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await past_calibration(w)
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=0)
    (before,) = await occurrences_of(w, pid, TaskKind.water)
    w.clock.advance(
        timedelta(minutes=40)
    )  # past the 30-minute collapse: the reading re-evaluates at once
    w.advisor.reply = lambda s: proposal(
        s, action=DecisionAction.skip, due_in_days=3
    )  # sees the wet reading
    rid = await read_ago(w, pid, CheckKind.finger_depth, ReadingLevel.wet, timedelta(0))
    await w.drain()
    assert await occurrences_of(w, pid, TaskKind.water) == []
    assert (await w.tasks.get(before.id)).state is TaskState.superseded
    w.clock.advance(MIN)
    w.advisor.reply = lambda s: proposal(s, action=DecisionAction.water, due_in_days=0)
    await w.care.undo(w.admin, UndoTarget(kind="reading", id=rid))
    await (
        w.drain()
    )  # the voided event queues the re-evaluation, 30 minutes after the last one began
    w.clock.advance(timedelta(minutes=31))
    await w.container.jobs.get("engine.reevaluate").fn(w.clock.now())
    await w.drain()
    (after,) = await occurrences_of(w, pid, TaskKind.water)
    assert (after.kind, after.due_on, after.origin) == (before.kind, before.due_on, before.origin)
    assert await occurrences_of(w, pid, TaskKind.check) == []

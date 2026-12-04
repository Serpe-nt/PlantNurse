"""The morning run end to end: evaluation through the real job runner, then the occurrences the
decisions imply, with `engine.care_windows` registered."""

from __future__ import annotations

from datetime import timedelta

from plantnurse.container import JobOutcome, JobRunner
from plantnurse.domain.enums import DecisionAction, TaskKind, TaskOrigin
from tests.engine.care_windows.conftest import occurrences_of
from tests.engine.conftest import EngineWorld
from tests.engine.support import past_calibration


async def test_a_morning_run_leaves_each_plant_with_the_occurrence_its_decision_implies(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    healthy = await past_calibration(w)  # three completed cycles, last watering six days ago
    new = await w.new_plant()  # no cycle yet
    outcome = await w.container.get(JobRunner).run_now("engine.evaluate", w.clock.now())
    assert outcome is JobOutcome.ok
    await w.drain()

    decisions = {d.plant_id: d for d in await w.store.for_date(w.today)}
    assert set(decisions) == {healthy, new}
    assert decisions[healthy].action is DecisionAction.water
    assert decisions[new].action is DecisionAction.check_first  # a new plant needs a check first

    (water,) = await occurrences_of(w, healthy, TaskKind.water, TaskKind.check)  # chores aside
    assert (water.kind, water.origin) == (TaskKind.water, TaskOrigin.decision)
    assert water.due_on == w.today and water.earliest_on == w.today - timedelta(days=1)
    first = [o for o in await occurrences_of(w, new) if o.kind is TaskKind.check]
    assert [(o.origin, o.due_on) for o in first] == [
        (TaskOrigin.first_check, w.today + timedelta(days=1))
    ]
    assert not [o for o in await occurrences_of(w, new) if o.kind is TaskKind.water]

    completed = [e for e in await w.events("evaluation_completed") if e.local_date == w.today]
    assert len(completed) == 1 and (completed[0].plants, completed[0].failed) == (2, 0)
    await w.container.get(JobRunner).run_now("engine.evaluate", w.clock.now())  # a second run
    await w.drain()
    assert len([e for e in await w.events("evaluation_completed") if e.local_date == w.today]) == 1
    assert len(await occurrences_of(w, healthy, TaskKind.water)) == 1  # and nothing is added

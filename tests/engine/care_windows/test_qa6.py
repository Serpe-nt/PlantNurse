"""QA round 6 (2026-12-16), engine windows: an admin void after a re-evaluation."""

from __future__ import annotations

from datetime import timedelta

import pytest

from plantnurse.domain.enums import ChoreCadence, DecisionAction, TaskKind
from plantnurse.domain.errors import NotFound
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import UndoTarget
from tests.engine.care_windows.conftest import occurrences_of, planner_of
from tests.engine.care_windows.test_occurrences import evaluate
from tests.engine.conftest import EngineWorld
from tests.engine.support import past_calibration


async def test_voiding_a_watering_after_a_guard_held_decision_brings_the_watering_back(
    engine_world: EngineWorld,
) -> None:
    w = engine_world  # QA6 undo-1: the skip was only the 12-hour hold of the watering that is now void
    pid = await past_calibration(w)
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=0)
    entry = await w.watering(pid, happened_at=w.clock.now(), recorded_at=w.clock.now())
    w.clock.advance(timedelta(minutes=40))
    await evaluate(
        w, pid, action=DecisionAction.water, due_in_days=0
    )  # held: watered 40 minutes ago
    assert await occurrences_of(w, pid, TaskKind.water) == []
    await w.care.void(w.admin, UndoTarget(kind="care", id=entry))
    await planner_of(w).sync_plant(pid)
    await w.drain()
    (item,) = await occurrences_of(w, pid, TaskKind.water)
    assert item.due_on == (await w.engine.guarded_advice(pid)).next_on


async def test_cadence_answered_follows_any_set_chore_cadence_keep_included(
    engine_world: EngineWorld,
) -> None:
    w = engine_world  # engine.md section 1 rule 13, through the Engine and the part it delegates to
    pid = await w.new_plant()
    assert not await w.engine.cadence_answered(pid, TaskKind.rotate)
    await w.engine.set_chore_cadence(w.admin, pid, TaskKind.rotate, ChoreCadence.normal)  # Keep
    assert await w.engine.chore_cadences(pid) == {}
    assert await w.engine.cadence_answered(pid, TaskKind.rotate)
    assert not await w.engine.cadence_answered(pid, TaskKind.mist)
    gone = await w.new_plant()
    await w.inventory.archive(w.admin, gone)
    with pytest.raises(NotFound):
        await w.engine.cadence_answered(gone, TaskKind.rotate)
    with pytest.raises(NotFound):
        await w.engine.cadence_answered(PlantId(999_999), TaskKind.rotate)

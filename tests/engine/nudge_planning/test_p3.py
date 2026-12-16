"""P3: no watering item from a decision made before the plant's latest watering was recorded
(care-rules.md 10, `decision` row)."""

from __future__ import annotations

from datetime import date, timedelta

from plantnurse.container import JobRunner
from plantnurse.domain.engine import DecisionStore
from plantnurse.domain.enums import CareKind, TaskKind, TaskResponse
from plantnurse.domain.ids import OperationId, PlantId
from plantnurse.domain.services import CareInput, Completed, CompletionInput, UndoTarget
from plantnurse.engine.care_windows import reconcile_occurrences
from plantnurse.engine.evaluation.reeval import ReevalQueue
from tests.engine.nudge_planning.conftest import NudgeWorld
from tests.engine.support import past_calibration

DAY = timedelta(days=1)


async def _waters(nw: NudgeWorld, plant: PlantId) -> list[TaskKind]:
    return [
        o.kind
        for o in await nw.w.tasks.open_for_plant(plant)
        if o.kind in (TaskKind.water, TaskKind.refill)
    ]


async def _morning(nw: NudgeWorld) -> tuple[PlantId, date]:
    """Two decisions to water (yesterday's item still open stands in for today's), 6:00 on the day."""
    plant = await past_calibration(nw.w)
    await nw.settle()
    first = nw.w.today
    await nw.evaluate()
    await nw.set_clock_time(6, day=first + DAY)
    await nw.evaluate()
    assert await _waters(nw, plant) == [TaskKind.water]
    await nw.set_clock_time(9, day=first + DAY)
    # an on-demand evaluation started minutes ago: the next re-evaluation waits for the collapse window
    await ReevalQueue(nw.w.container).mark_started(plant, nw.clock.now())
    nw.clock.advance(timedelta(minutes=5))  # the watering comes after the morning's decisions
    return plant, first + DAY


async def _sync(nw: NudgeWorld, day: date) -> None:
    """The care-window sync that can run before the plant's re-evaluation does."""
    await reconcile_occurrences(nw.w.container, day)
    await nw.w.drain()


async def test_a_watering_done_through_its_task_is_not_made_again_by_a_sync_before_the_re_evaluation(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant, day = await _morning(nw)
    (item,) = [o for o in await nw.w.tasks.open_for_plant(plant) if o.kind is TaskKind.water]
    row = await nw.w.inventory.plant(plant)
    done = await nw.w.tasks.complete(
        nw.w.admin,
        item.id,
        row.care_state_revision,
        CompletionInput(response=TaskResponse.watered),
        operation_id=OperationId("p3:task"),
    )
    assert isinstance(done, Completed)
    await nw.w.drain()
    await _sync(nw, day)  # the decision is older than the watering
    assert await _waters(nw, plant) == []
    nw.clock.advance(timedelta(minutes=31))
    await nw.w.container.get(JobRunner).run_now("engine.reevaluate", nw.clock.now())
    await nw.w.drain()
    assert await _waters(nw, plant) == []  # the newer decision says what it says: skip


async def test_a_direct_watering_withdraws_the_open_item_of_the_older_decision(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant, day = await _morning(nw)
    now = nw.clock.now()
    await nw.w.watering(plant, happened_at=now, recorded_at=now)  # logged in the app, no task
    await nw.w.drain()
    await _sync(nw, day)
    assert await _waters(nw, plant) == []


async def test_a_watering_logged_for_an_earlier_time_still_counts_when_it_is_recorded_after_the_decision(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant, day = await _morning(nw)
    now = nw.clock.now()
    await nw.w.watering(plant, happened_at=now - 5 * DAY, recorded_at=now)  # a late entry
    await nw.w.drain()
    await _sync(nw, day)
    assert await _waters(nw, plant) == []


async def test_a_watering_recorded_at_the_very_instant_of_the_decision_counts_as_later(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant, day = await _morning(nw)
    decision = await nw.w.container.get(DecisionStore).current(plant, day)
    assert decision is not None
    made = decision.made_at
    await nw.w.watering(plant, happened_at=made, recorded_at=made)  # one clock reading for both
    await nw.w.drain()
    await _sync(nw, day)
    assert await _waters(nw, plant) == []


async def test_undoing_the_watering_brings_the_older_decisions_item_back(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant, day = await _morning(nw)
    now = nw.clock.now()
    store = nw.w.container.get(DecisionStore)
    decision = await store.current(plant, day)
    assert decision is not None
    entry = await nw.w.watering(plant, happened_at=now, recorded_at=now)
    await nw.w.drain()
    await _sync(nw, day)
    assert await _waters(nw, plant) == []
    await nw.w.care.undo(nw.w.admin, UndoTarget(kind="care", id=int(entry)))
    await nw.w.drain()
    # no re-evaluation has run: the hold itself lifts, and the older decision's item is back
    again = await store.current(plant, day)
    assert again is not None and again.id == decision.id  # the same decision, not a newer one
    assert await _waters(nw, plant) == [TaskKind.water]


async def test_a_back_dated_watering_counts_beyond_thirty_newer_entries(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant, day = await _morning(nw)
    now = nw.clock.now()
    for n in range(31):  # newer by happened_at than the watering below: mists, one a minute
        await nw.w.care.log_care(
            nw.w.admin, plant, CareInput(kind=CareKind.mist, happened_at=now - timedelta(minutes=n))
        )
    await nw.w.watering(plant, happened_at=now - 5 * DAY, recorded_at=now)  # back-dated
    await nw.w.drain()
    await _sync(nw, day)
    assert await _waters(nw, plant) == []

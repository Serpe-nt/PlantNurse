"""QA round 3 on chore cadence and side-effect chores (care-rules.md 7.11, engine.md section 1 rules 13)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from plantnurse.clock import ManualClock
from plantnurse.domain import events as ev
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    ChoreCadence,
    ResolvedVia,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.services import NewOccurrence
from plantnurse.engine.care_windows import constants as k
from plantnurse.engine.care_windows.cadence import Cadences
from tests.engine.care_windows.conftest import planner_of
from tests.engine.conftest import EngineWorld

DAY = timedelta(days=1)


@pytest.fixture
def manual_clock(request: pytest.FixtureRequest) -> ManualClock:
    """06:00 in Berlin on the day the test asks for (default: the suites' own day)."""
    start = getattr(request, "param", datetime(2026, 12, 1, 5, 0, tzinfo=UTC))
    return ManualClock(start)


async def open_chores(w: EngineWorld, pid: int, kind: TaskKind) -> list[int]:
    await w.drain()
    return [
        o.id
        for o in await w.tasks.open_for_plant(pid)  # type: ignore[arg-type]
        if o.kind is kind and o.origin is TaskOrigin.recurrence
    ]


async def test_stopping_and_resuming_twice_on_one_day_makes_a_chore_each_time(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    await w.drain()
    assert len(await open_chores(w, pid, TaskKind.rotate)) == 1
    seen: set[int] = set()
    for _ in range(3):
        await w.engine.set_chore_cadence(w.admin, pid, TaskKind.rotate, ChoreCadence.stopped)
        assert await open_chores(w, pid, TaskKind.rotate) == []
        await w.engine.set_chore_cadence(w.admin, pid, TaskKind.rotate, ChoreCadence.normal)
        (chore,) = await open_chores(w, pid, TaskKind.rotate)
        assert chore not in seen  # a new occurrence, never the superseded one returned again
        seen.add(chore)


async def test_a_resume_counter_goes_with_the_plant(engine_world: EngineWorld) -> None:
    w = engine_world
    pid = await w.new_plant()
    await w.drain()
    for cadence in (ChoreCadence.stopped, ChoreCadence.normal):
        await w.engine.set_chore_cadence(w.admin, pid, TaskKind.rotate, cadence)
    state = w.container.state_for(k.PACKAGE)
    assert await state.list(k.CADENCE_RESUME_PREFIX)
    await Cadences(w.container).purge(pid)
    assert not await state.list(k.CADENCE_RESUME_PREFIX)


async def test_back_to_normal_from_half_moves_the_open_chore_back_never_before_today(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    await w.drain()
    (first,) = await open_chores(w, pid, TaskKind.rotate)
    original = (await w.tasks.get(first)).due_on  # type: ignore[arg-type]
    await w.engine.set_chore_cadence(w.admin, pid, TaskKind.rotate, ChoreCadence.half)
    assert (await w.tasks.get(first)).due_on == original + 14 * DAY  # type: ignore[arg-type]
    w.clock.advance(timedelta(days=original.toordinal() - w.today.toordinal() + 3))
    await w.engine.set_chore_cadence(w.admin, pid, TaskKind.rotate, ChoreCadence.normal)
    moved = await w.tasks.get(first)  # type: ignore[arg-type]
    assert moved.due_on == max(w.today, original + 14 * DAY - 14 * DAY)  # clamped at today
    assert moved.due_on == w.today and moved.state is TaskState.open


@pytest.mark.parametrize(
    ("manual_clock", "applies"),
    [
        (datetime(2026, 9, 1, 4, 0, tzinfo=UTC), True),  # 15 September: still a feeding month
        (datetime(2026, 9, 20, 4, 0, tzinfo=UTC), False),  # 4 October: the plant rests
    ],
    indirect=["manual_clock"],
)
async def test_half_as_often_does_not_move_a_chore_where_its_kind_does_not_apply(
    engine_world: EngineWorld, applies: bool
) -> None:
    w = engine_world
    pid = await w.new_plant()
    await w.drain()
    for old in await open_chores(w, pid, TaskKind.feed):
        await w.tasks.supersede(SYSTEM, old)  # type: ignore[arg-type]
    chore = await w.tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=pid,
            kind=TaskKind.feed,
            origin=TaskOrigin.recurrence,
            due_on=w.today,
            earliest_on=w.today - DAY,
            latest_on=w.today + 7 * DAY,
            idempotency_key="qa3:feed",
        ),
    )
    await w.engine.set_chore_cadence(w.admin, pid, TaskKind.feed, ChoreCadence.half)
    after = await w.tasks.get(chore.id)
    if applies:
        assert after.state is TaskState.open and after.due_on == w.today + 14 * DAY
    else:  # superseded, never parked in the resting months; recurrence makes the next one
        assert after.state is TaskState.superseded
        assert not [o for o in await w.tasks.open_for_plant(pid) if o.due_on.month >= 10]


async def test_a_chore_resolved_as_a_side_effect_starts_the_next_from_its_own_due_day(
    engine_world: EngineWorld,
) -> None:
    """Care or a reading that resolves other open chores sends occurrence_resolved for one occurrence
    and lists the rest in resolved_occurrence_ids; each chore anchors its successor (QA3 item 8)."""
    w = engine_world
    pid = await w.new_plant()
    await w.drain()
    for old in await open_chores(w, pid, TaskKind.rotate):
        await w.tasks.supersede(SYSTEM, old)  # type: ignore[arg-type]
    due = w.today + 9 * DAY
    chore = await w.tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=pid,
            kind=TaskKind.rotate,
            origin=TaskOrigin.recurrence,
            due_on=due,
            earliest_on=due - DAY,
            latest_on=due + 7 * DAY,
            idempotency_key="qa3:side-chore",
        ),
    )
    water = await w.occurrence(pid, TaskKind.water, w.today)
    await w.tasks.cancel(w.admin, chore.id, reason="side effect")  # a member's cancel is a skip
    event = ev.OccurrenceResolvedEvent(
        occurred_at=w.clock.now(),
        occurrence_id=water,
        plant_id=pid,
        kind=TaskKind.water,
        origin=TaskOrigin.decision,
        state=TaskState.done,
        via=ResolvedVia.task,
        by=None,
        response=TaskResponse.watered,
        record_ref=None,
        closed_diagnosis_id=None,
        closed_symptom_ids=(),
        resolved_occurrence_ids=(chore.id,),
        care_state_revision=0,
    )
    await planner_of(w).on_resolved(event)  # without the chore's own event: only the side path
    (nxt,) = [
        o
        for o in await w.tasks.open_for_plant(pid)
        if o.kind is TaskKind.rotate and o.origin is TaskOrigin.recurrence
    ]
    assert nxt.due_on == due + 14 * DAY and nxt.predecessor_id == chore.id

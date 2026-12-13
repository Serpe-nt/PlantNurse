"""QA round 2026-12-13, engine windows: the spring first feed, per-plant isolation, chores done early,
intake spreading and the snooze limit before the window opens."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime, timedelta

import pytest

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    CareKind,
    TaskKind,
    TaskOrigin,
    TaskResponse,
)
from plantnurse.domain.ids import OperationId, PlantId
from plantnurse.domain.services import CareInput, CompletionInput, UndoTarget
from plantnurse.engine.care_windows import constants as k
from plantnurse.engine.care_windows import reconcile_occurrences
from plantnurse.engine.care_windows.planner import Planner
from tests.engine.care_windows.conftest import WindowsArrange, occurrences_of
from tests.engine.care_windows.test_chores import MARCH, chores, complete, run_job
from tests.engine.care_windows.test_spring import APRIL_1, get, marker, put
from tests.engine.conftest import EngineWorld

DAY = timedelta(days=1)


async def feed_on(w: EngineWorld, pid: PlantId, at: datetime) -> int:
    done = await w.care.log_care(w.admin, pid, CareInput(kind=CareKind.feed, happened_at=at))
    await w.drain()
    return int(done.entry.id)


# -- Q2: the first feed of the season ------------------------------------------------------------


@pytest.mark.parametrize(
    ("fed_at", "moves"),
    [
        (datetime(2027, 3, 30, 9, 0, tzinfo=UTC), False),  # fed since October: not the first
        (datetime(2026, 9, 20, 9, 0, tzinfo=UTC), True),  # fed before the dark months: first
    ],
)
async def test_a_feed_after_a_real_one_this_dark_season_is_not_pulled_forward(
    engine_world: EngineWorld, fed_at: datetime, moves: bool
) -> None:
    w = engine_world
    w.clock.set(APRIL_1)
    pid = await w.new_plant()
    await w.drain()
    await feed_on(w, pid, fed_at)
    feed = await put(w, pid, TaskKind.feed, date(2027, 4, 20))
    await reconcile_occurrences(w.container, date(2027, 4, 1))
    assert (await get(w, feed)).due_on == (date(2027, 4, 1) if moves else date(2027, 4, 20))


async def test_a_voided_feed_does_not_count_as_fed(engine_world: EngineWorld) -> None:
    w = engine_world
    w.clock.set(APRIL_1)
    pid = await w.new_plant()
    await w.drain()
    entry = await feed_on(w, pid, datetime(2027, 3, 30, 9, 0, tzinfo=UTC))
    await w.care.undo(w.admin, UndoTarget(kind="care", id=entry))
    await w.drain()
    feed = await put(w, pid, TaskKind.feed, date(2027, 4, 20))
    await reconcile_occurrences(w.container, date(2027, 4, 1))
    assert (await get(w, feed)).due_on == date(2027, 4, 1)


# -- Q26: one plant's error never blocks the others ----------------------------------------------


async def test_one_plants_error_in_the_spring_round_does_not_block_the_others(
    engine_world: EngineWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = engine_world
    w.clock.set(APRIL_1)
    bad, good = await w.new_plant(), await w.new_plant()
    await w.drain()
    a = await put(w, bad, TaskKind.repot_check, date(2027, 8, 1))
    b = await put(w, good, TaskKind.repot_check, date(2027, 8, 1))
    real = Planner.ensure_chores

    async def broken(self: Planner, plant: object, today: date) -> None:
        if getattr(plant, "id", None) == bad:
            raise RuntimeError("boom")
        await real(self, plant, today)  # type: ignore[arg-type]

    monkeypatch.setattr(Planner, "ensure_chores", broken)
    await reconcile_occurrences(w.container, date(2027, 4, 1))  # must not raise
    assert (await get(w, b)).due_on == date(2027, 4, 1)
    assert (await get(w, a)).due_on == date(2027, 8, 1)
    assert await marker(w, 2027) is None  # the round is retried while the window lasts
    monkeypatch.undo()
    await reconcile_occurrences(w.container, date(2027, 4, 2))
    assert (await get(w, a)).due_on == date(2027, 4, 2)
    assert await marker(w, 2027) is not None


# -- Q20: the cycle's start day decides rest or growing -------------------------------------------


async def test_the_due_date_does_not_jump_when_the_lead_window_begins(
    engine_world: EngineWorld,
) -> None:
    w = engine_world  # dark months October to March (the fallback): the lead window opens Sep 17
    w.clock.set(datetime(2026, 9, 10, 10, 0, tzinfo=UTC))
    pid = await w.new_plant()
    await w.watering(pid, happened_at=w.clock.now(), recorded_at=w.clock.now())
    seen = set()
    for day in (16, 17, 18, 25):
        w.clock.set(datetime(2026, 9, day, 10, 0, tzinfo=UTC))
        est = await w.engine.estimate(pid)
        (cycle,) = await w.engine.cycle_estimates(pid)
        assert est.ready_on == cycle.estimated_ready_on
        assert est.season.value == "growing"  # the cycle started on Sep 10
        seen.add(est.ready_on)
    assert len(seen) == 1


# -- Q9: a chore done early does not come back early ----------------------------------------------


async def test_a_chore_done_early_is_counted_from_its_due_day(engine_world: EngineWorld) -> None:
    w = engine_world
    pid = await w.new_plant()
    w.clock.set(MARCH)
    await run_job(w)
    first = (await chores(w, pid))[TaskKind.rotate]
    window = await w.engine.window_for(TaskKind.rotate, TaskOrigin.recurrence, pid, MARCH.date())
    due = MARCH.date() + 10 * DAY
    await w.tasks.redate(
        SYSTEM, first.id, due_on=due, earliest_on=window.earliest_on, latest_on=due,
        reset_original=True,
    )  # fmt: skip
    await complete(w, first, MARCH)  # ten days early
    assert (await chores(w, pid))[TaskKind.rotate].due_on == due + 14 * DAY


async def test_a_chore_done_late_is_counted_from_the_day_it_was_done(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    w.clock.set(MARCH)
    await run_job(w)
    first = (await chores(w, pid))[TaskKind.rotate]
    done_on = first.due_on + 5 * DAY
    w.clock.set(datetime.combine(done_on, datetime.min.time(), tzinfo=UTC).replace(hour=10))
    await complete(w, first, w.clock.now())
    assert (await chores(w, pid))[TaskKind.rotate].due_on == done_on + 14 * DAY


# -- Q18: intake questions are spread -------------------------------------------------------------


async def test_intake_questions_come_at_most_two_a_day_in_plant_order(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    plants = [await w.new_plant() for _ in range(5)]
    await run_job(w)
    due = {}
    for pid in plants:
        (q,) = await occurrences_of(w, pid, TaskKind.intake_question)
        due[pid] = q.due_on
        assert q.earliest_on == q.due_on  # not shown before its day
    assert max(Counter(due.values()).values()) == k.INTAKE_QUESTIONS_PER_DAY
    assert [due[p] for p in plants] == sorted(due.values())  # lower plant IDs first
    assert due[plants[0]] == w.today and due[plants[-1]] == w.today + 2 * DAY


async def test_questions_put_off_together_do_not_all_return_on_one_day(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    plants = [await w.new_plant() for _ in range(6)]
    await run_job(w)
    w.clock.advance(3 * DAY)
    for pid in plants:  # all put off on the same day
        (q,) = await occurrences_of(w, pid, TaskKind.intake_question)
        await w.tasks.complete(
            w.admin,
            q.id,
            (await w.inventory.plant(pid)).care_state_revision,
            CompletionInput(response=TaskResponse.not_now),
            operation_id=OperationId(f"qa:{pid}"),
        )
    await w.drain()
    w.clock.advance(timedelta(days=k.INTAKE_ASK_GAP_DAYS))
    await run_job(w)
    due_on = [
        q.due_on for pid in plants for q in await occurrences_of(w, pid, TaskKind.intake_question)
    ]
    back = Counter(due_on)
    assert sum(back.values()) == 6
    assert max(back.values()) <= k.INTAKE_QUESTIONS_PER_DAY


# -- Q16 (Upcoming side): a healthy plant's overdue item backs off ------------------------------------


async def test_upcoming_backs_off_for_a_healthy_plants_overdue_watering(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    await w.drain()
    for other in await w.tasks.open_for_plant(pid):  # leave only the arranged watering
        await w.tasks.cancel(w.admin, other.id, reason="arranged")
    occ = await WindowsArrange(w).occurrence(pid, TaskKind.water, w.today)
    latest = (await w.tasks.get(occ)).latest_on
    result = await w.engine.upcoming(latest, 7)
    got = [d.day - latest for d in result.days if d.is_care_day]
    assert got == [timedelta(days=n) for n in (0, 1, 2, 5)]


# -- Q8: no snooze before the window opens --------------------------------------------------------


async def test_snooze_is_not_offered_before_the_window_opens(engine_world: EngineWorld) -> None:
    w = engine_world
    pid = await w.new_plant()
    occ = await WindowsArrange(w).occurrence(pid, TaskKind.water, w.today + 5 * DAY)
    assert (await w.tasks.get(occ)).earliest_on == w.today + 4 * DAY
    assert await w.container.get(Engine).snooze_limit(occ) is None
    w.clock.advance(4 * DAY)  # the window opens
    assert await w.container.get(Engine).snooze_limit(occ) is not None

"""Occurrences from decisions, readings, new plants, calibration and diagnoses (care-rules.md 7, 10)."""

from __future__ import annotations

import itertools
from datetime import UTC, date, datetime, timedelta

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    CareOrigin,
    CheckKind,
    DecisionAction,
    GrowingMedium,
    IssueKey,
    ObservationKind,
    PlantStatus,
    ReadingLevel,
    ReadingMeaning,
    StatusSource,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
    WateringSensitivity,
)
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import (
    CompletionInput,
    DiagnosisContent,
    FollowUpSpec,
    NewOccurrence,
    Occurrence,
    UndoTarget,
)
from plantnurse.engine.care_windows import reconcile_occurrences
from tests.engine.care_windows.conftest import WindowsArrange, occurrences_of, planner_of
from tests.engine.conftest import EngineWorld, proposal
from tests.engine.support import AVG, MIN, past_calibration, read_ago

FD = CheckKind.finger_depth
DAY = timedelta(days=1)
HOUR = timedelta(hours=1)
WET = ReadingLevel.wet


async def evaluate(w: EngineWorld, pid: PlantId, **changes: object) -> None:
    w.advisor.reply = lambda s: proposal(s, **changes)
    await w.engine.evaluate_now(pid)
    await w.drain()


async def only(
    w: EngineWorld, pid: PlantId, *kinds: TaskKind, origin: TaskOrigin | None = None
) -> Occurrence:
    found = await occurrences_of(w, pid, *kinds, origin=origin)
    assert len(found) == 1, found
    return found[0]


def offsets(occ: Occurrence, day: date) -> tuple[int, int, int]:
    return (
        (occ.earliest_on - day).days,
        (occ.due_on - day).days,
        (occ.latest_on - day).days,
    )


# -- from decisions ------------------------------------------------------------------------------


async def test_a_decision_creates_the_watering_with_the_window_of_the_rules(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await past_calibration(w)
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=2)
    occ = await only(w, pid, TaskKind.water)
    assert occ.origin is TaskOrigin.decision
    assert offsets(occ, w.today) == (1, 2, 3)  # average plant: a day either side of its due day


async def test_a_new_decision_redates_the_same_occurrence_and_a_replay_adds_nothing(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await past_calibration(w)
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=2)
    first = await only(w, pid, TaskKind.water)
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=4)
    second = await only(w, pid, TaskKind.water)
    assert second.id == first.id and second.due_on == w.today + 4 * DAY
    assert second.original_latest_on == second.latest_on  # a new date, so escalation counts from it
    await reconcile_occurrences(w.container, w.today)
    await reconcile_occurrences(w.container, w.today)
    await w.drain()
    assert await only(w, pid, TaskKind.water) == second  # idempotent: nothing moved, nothing added


async def test_a_decision_that_no_longer_applies_supersedes_the_occurrence(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await past_calibration(w)
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=2)
    old = await only(w, pid, TaskKind.water)
    await evaluate(w, pid, action=DecisionAction.skip, due_in_days=9)
    assert await occurrences_of(w, pid, TaskKind.water, TaskKind.check) == []
    assert (await w.tasks.get(old.id)).state is TaskState.superseded


async def test_a_different_kind_replaces_the_old_item(engine_world: EngineWorld) -> None:
    w = engine_world
    pid = await past_calibration(w)
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=0)
    old = await only(w, pid, TaskKind.water)
    await evaluate(w, pid, action=DecisionAction.check_first, due_in_days=1)
    new = await only(w, pid, TaskKind.check)
    assert new.id != old.id and (await w.tasks.get(old.id)).state is TaskState.superseded
    assert await occurrences_of(w, pid, TaskKind.water) == []


async def test_an_overdue_item_stays_overdue_when_the_decision_still_says_now(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await past_calibration(w)
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=0)
    occ = await only(w, pid, TaskKind.water)
    w.clock.advance(3 * DAY)
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=0)
    again = await only(w, pid, TaskKind.water)
    assert (again.id, again.due_on, again.latest_on) == (occ.id, occ.due_on, occ.latest_on)
    assert again.latest_on < w.today  # still overdue: moving it each day would hide it


async def test_a_reevaluation_on_the_latest_day_leaves_the_window_and_original_day_alone(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await past_calibration(w)
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=0)
    occ = await only(w, pid, TaskKind.water)
    w.clock.advance(DAY)  # its latest day
    assert occ.latest_on == w.today
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=0)
    again = await only(w, pid, TaskKind.water)
    assert (again.id, again.due_on, again.earliest_on, again.latest_on) == (
        occ.id,
        occ.due_on,
        occ.earliest_on,
        occ.latest_on,
    )
    assert again.original_latest_on == occ.original_latest_on


async def test_a_recheck_item_dropped_by_a_skip_decision_comes_back_with_the_next_water_decision(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await past_calibration(w)
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=0)
    await read_ago(w, pid, FD, ReadingLevel.dry, timedelta(0))  # a must-do for today
    w.clock.advance(MIN)
    await read_ago(w, pid, FD, ReadingLevel.moist, timedelta(0))  # not ready: the must-do goes
    await w.drain()
    assert await occurrences_of(w, pid, TaskKind.water, origin=TaskOrigin.ready_reading) == []
    recheck = await only(
        w, pid, TaskKind.water
    )  # the decision's watering, not before the floor day
    assert recheck.due_on > w.today
    await evaluate(w, pid, action=DecisionAction.skip)  # a later decision says "no water"
    assert await occurrences_of(w, pid, TaskKind.water) == []
    w.clock.advance(25 * HOUR)  # the 24-hour guard has lapsed
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=0)  # and then "water" again
    assert (await only(w, pid, TaskKind.water)).due_on == recheck.due_on


async def test_a_status_change_to_critical_on_the_due_day_narrows_the_window(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await past_calibration(w)
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=0)
    occ = await only(w, pid, TaskKind.water)
    assert (occ.due_on, occ.earliest_on, occ.latest_on) == (w.today, w.today - DAY, w.today + DAY)
    await w.health.set_status(
        w.admin, pid, PlantStatus.critical, reason="test", source=StatusSource.admin
    )
    await planner_of(w).sync_plant(pid)
    narrowed = await only(w, pid, TaskKind.water)
    assert (narrowed.id, narrowed.earliest_on, narrowed.latest_on) == (occ.id, w.today, w.today)


async def test_a_status_change_to_critical_narrows_the_window_to_the_due_day(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await past_calibration(w)
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=3)
    occ = await only(w, pid, TaskKind.water)
    assert occ.latest_on == occ.due_on + DAY
    await w.health.set_status(
        w.admin, pid, PlantStatus.critical, reason="test", source=StatusSource.admin
    )
    await planner_of(w).sync_plant(pid)
    narrowed = await only(w, pid, TaskKind.water)
    assert (narrowed.id, narrowed.earliest_on, narrowed.latest_on) == (
        occ.id,
        occ.due_on,
        occ.due_on,
    )
    assert narrowed.original_latest_on == narrowed.latest_on


async def test_nothing_is_created_for_an_archived_plant(engine_world: EngineWorld) -> None:
    w = engine_world
    gone = await past_calibration(w)
    await evaluate(w, gone, action=DecisionAction.water, due_in_days=1)
    assert await occurrences_of(w, gone, TaskKind.water)
    await w.inventory.archive(
        w.admin, gone
    )  # cancels its open occurrences (services.md Inventory 7)
    await reconcile_occurrences(w.container, w.today)
    await planner_of(w).sync_plant(gone)
    await planner_of(w).run_first_chores(w.clock.now())
    await w.drain()
    assert await w.tasks.open_for_plant(gone) == ()


# -- readings -------------------------------------------------------------------------------------


async def critical(w: EngineWorld, sensitivity: WateringSensitivity | None = AVG) -> PlantId:
    return await past_calibration(w, status=PlantStatus.critical, sensitivity=sensitivity)


async def test_a_wet_reading_on_a_critical_plant_puts_the_next_check_two_days_out(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await critical(w)
    await read_ago(w, pid, FD, WET, MIN)
    check = await only(w, pid, TaskKind.check)
    assert check.due_on >= w.today + 2 * DAY  # Monday's wet reading: not before Wednesday
    assert (check.earliest_on, check.latest_on) == (check.due_on, check.due_on)  # zero width
    assert check.source_ref is not None and check.source_ref.startswith("reading:")


async def test_the_next_check_is_due_exactly_the_interval_based_days_out_up_to_the_cap(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    short = await critical(w, WateringSensitivity.moisture_loving)
    assert await w.engine.next_check_in_days(short, ReadingMeaning.not_ready) == 2
    await read_ago(w, short, CheckKind.top_2cm, ReadingLevel.still_moist, MIN)
    assert (await only(w, short, TaskKind.check)).due_on == w.today + 2 * DAY  # not capped
    long = await critical(w, WateringSensitivity.drought_tolerant)
    assert (
        await w.engine.next_check_in_days(long, ReadingMeaning.not_ready) > 4
    )  # a 28-day interval
    await read_ago(w, long, CheckKind.whole_pot, ReadingLevel.moist_below, MIN)
    assert (await only(w, long, TaskKind.check)).due_on == w.today + 4 * DAY  # the cap
    await read_ago(w, long, CheckKind.whole_pot, WET, MIN)
    assert (await only(w, long, TaskKind.check)).due_on == w.today + 4 * DAY  # also after a wet one


async def test_a_not_ready_reading_on_a_critical_plant_waits_at_least_a_day(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await critical(w)
    await read_ago(w, pid, FD, ReadingLevel.moist, MIN)
    check = await only(w, pid, TaskKind.check)
    assert w.today + DAY <= check.due_on <= w.today + 4 * DAY


async def test_repeated_not_ready_readings_never_give_checks_on_consecutive_days(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await critical(w, WateringSensitivity.moisture_loving)
    assert await w.engine.next_check_in_days(pid, ReadingMeaning.not_ready) == 2
    dues: list[date] = []
    for _ in range(4):
        await read_ago(w, pid, CheckKind.top_2cm, ReadingLevel.still_moist, MIN)
        dues.append((await only(w, pid, TaskKind.check)).due_on)
        w.clock.set(datetime.combine(dues[-1], w.clock.now().timetz()))
    assert all(b - a >= timedelta(days=2) for a, b in itertools.pairwise(dues)), dues


async def test_a_check_completed_with_a_wet_reading_puts_the_next_check_two_days_out(
    engine_world: EngineWorld,
) -> None:
    """Completing the check task emits occurrence_resolved only, never reading_recorded."""
    w = engine_world
    pid = await critical(w)
    await evaluate(w, pid, action=DecisionAction.check_first, due_in_days=0)
    asked = await only(w, pid, TaskKind.check)
    assert asked.due_on == w.today
    await w.tasks.complete(
        w.admin,
        asked.id,
        (await w.inventory.plant(pid)).care_state_revision,
        CompletionInput(response=TaskResponse.reading, check_kind=FD, level=WET),
        operation_id="wet-from-task",
    )
    await w.drain()
    assert (await w.tasks.get(asked.id)).state is TaskState.done
    check = await only(w, pid, TaskKind.check)
    assert check.id != asked.id and check.due_on >= w.today + 2 * DAY
    assert check.source_ref is not None and check.source_ref.startswith("reading:")


async def test_two_open_decision_items_of_one_kind_become_one(engine_world: EngineWorld) -> None:
    """An undo reopens the original watering while the re-evaluation after its completion made a fresh one."""
    w = engine_world
    pid = await past_calibration(w)
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=0)
    original = await only(w, pid, TaskKind.water)
    await w.tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=pid,
            kind=TaskKind.water,
            origin=TaskOrigin.decision,
            due_on=original.due_on,
            earliest_on=original.earliest_on,
            latest_on=original.latest_on,
            idempotency_key="engine:decision:fresh:water",
        ),
    )
    assert len(await occurrences_of(w, pid, TaskKind.water)) == 2
    await planner_of(w).sync_plant(pid)
    (left,) = await occurrences_of(w, pid, TaskKind.water)
    assert left.id == original.id  # the older one stays; the other is superseded by it


async def test_a_reading_event_delivered_again_changes_nothing(engine_world: EngineWorld) -> None:
    w = engine_world
    pid = await critical(w)
    await read_ago(w, pid, FD, WET, MIN)
    check = await only(w, pid, TaskKind.check)
    w.clock.advance(3 * DAY)  # redelivery after a restart, days later
    (event,) = await w.events("reading_recorded")
    await planner_of(w).on_reading(event)
    again = await only(w, pid, TaskKind.check)
    assert (again.id, again.due_on) == (check.id, check.due_on)


async def test_a_healthy_plants_watering_is_redated_after_not_yet(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await past_calibration(w)
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=0)
    occ = await only(w, pid, TaskKind.water)
    await read_ago(w, pid, FD, ReadingLevel.moist, MIN)
    redated = await only(w, pid, TaskKind.water)
    days = await w.engine.next_check_in_days(pid, ReadingMeaning.not_ready)
    assert redated.id == occ.id and redated.due_on == w.today + days * DAY


async def test_a_healthy_calibrating_plant_is_asked_again_like_a_plant_in_trouble(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    await w.watering(pid, happened_at=w.clock.now(), recorded_at=w.clock.now())  # cycle one
    await read_ago(w, pid, FD, WET, MIN)
    check = await only(w, pid, TaskKind.check, origin=TaskOrigin.decision)
    assert check.due_on >= w.today + 2 * DAY  # (its window is row 10's: it is not stressed)


async def test_undoing_the_reading_undoes_its_next_check(engine_world: EngineWorld) -> None:
    w = engine_world
    pid = await critical(w)
    rid = await read_ago(w, pid, FD, WET, MIN)
    check = await only(w, pid, TaskKind.check)
    await w.care.undo(w.admin, UndoTarget(kind="reading", id=rid))
    await w.drain()
    assert await occurrences_of(w, pid, TaskKind.check) == []
    assert (await w.tasks.get(check.id)).state is TaskState.cancelled


async def test_a_ready_reading_on_a_critical_plant_opens_todays_must_do_and_a_void_cancels_it(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await critical(w)
    w.clock.set(datetime(2026, 12, 1, 9, 0, tzinfo=UTC))  # 10:00 in Berlin
    rid = await read_ago(w, pid, FD, ReadingLevel.dry, timedelta(0))
    occ = await only(w, pid, TaskKind.water)
    assert occ.origin is TaskOrigin.ready_reading
    assert (occ.earliest_on, occ.latest_on) == (w.today, w.today)
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=0)
    assert (await only(w, pid, TaskKind.water)).id == occ.id  # the decision adds no second watering
    w.clock.advance(5 * MIN)
    await w.care.undo(w.admin, UndoTarget(kind="reading", id=rid))
    await w.drain()
    assert (await w.tasks.get(occ.id)).state is TaskState.cancelled
    assert await occurrences_of(w, pid, TaskKind.water, origin=TaskOrigin.ready_reading) == []


async def test_a_wet_reading_after_a_ready_one_supersedes_the_must_do_and_asks_for_a_check(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await critical(w)
    w.clock.set(datetime(2026, 12, 1, 9, 0, tzinfo=UTC))
    await read_ago(w, pid, FD, ReadingLevel.dry, timedelta(0))
    must_do = await only(w, pid, TaskKind.water, origin=TaskOrigin.ready_reading)
    w.clock.advance(MIN)
    await read_ago(w, pid, FD, WET, timedelta(0))
    await w.drain()
    assert (await w.tasks.get(must_do.id)).state is TaskState.superseded
    assert await occurrences_of(w, pid, TaskKind.water, origin=TaskOrigin.ready_reading) == []
    check = await only(w, pid, TaskKind.check)
    assert check.due_on >= w.today + 2 * DAY  # the floor after a veto, never today's must-do


async def test_the_planner_supersedes_a_must_do_the_guards_forbid_but_keeps_a_stale_ready_one(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await critical(w)
    arrange = WindowsArrange(w)
    await read_ago(
        w, pid, FD, ReadingLevel.dry, timedelta(hours=30)
    )  # no longer fresh: check first
    stale = await arrange.occurrence(pid, TaskKind.water, w.today, origin=TaskOrigin.ready_reading)
    await planner_of(w).sync_plant(pid)
    assert (await w.tasks.get(stale)).state is TaskState.open  # it stays: it is still a must-do
    await read_ago(w, pid, FD, WET, MIN)
    await planner_of(w).sync_plant(pid)
    assert (await w.tasks.get(stale)).state is TaskState.superseded  # a veto forbids water
    assert (await only(w, pid, TaskKind.check)).due_on >= w.today + 2 * DAY


async def test_a_ready_reading_the_guards_still_hold_creates_nothing(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await critical(w)
    await read_ago(w, pid, FD, WET, timedelta(hours=3))
    await read_ago(w, pid, FD, ReadingLevel.dry, MIN)
    assert await occurrences_of(w, pid, TaskKind.water, origin=TaskOrigin.ready_reading) == []


# -- new plants and calibration -------------------------------------------------------------------


async def test_a_new_plant_with_an_intake_watering_gets_a_first_check_and_no_watering(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    await w.watering(
        pid,
        happened_at=w.clock.now() - 3 * DAY,
        recorded_at=w.clock.now(),
        origin=CareOrigin.intake,
    )
    await w.drain()
    check = await only(w, pid, TaskKind.check)
    assert check.origin is TaskOrigin.first_check
    assert (check.earliest_on, check.latest_on) == (w.today + DAY, w.today + 2 * DAY)
    assert await occurrences_of(w, pid, TaskKind.water) == []
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=0)
    assert (
        await occurrences_of(w, pid, TaskKind.water) == []
    )  # the decision waits for the first check
    await planner_of(w).ensure_first_check(await w.inventory.plant(pid))
    assert (await only(w, pid, TaskKind.check)).id == check.id  # one first check per plant, ever


async def test_a_reservoir_plants_first_check_is_a_reservoir_check_and_water_culture_has_none(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    reservoir = await w.new_plant(medium=GrowingMedium.clay_pebbles_reservoir)
    culture = await w.new_plant(medium=GrowingMedium.water_culture)
    await w.drain()
    assert (await only(w, reservoir, TaskKind.reservoir_check)).origin is TaskOrigin.first_check
    assert await occurrences_of(w, culture, TaskKind.check, TaskKind.reservoir_check) == []


async def water_all(w: EngineWorld, plants: list[PlantId]) -> None:
    for pid in plants:
        await w.watering(pid, happened_at=w.clock.now(), recorded_at=w.clock.now())
    await w.drain()


async def calibration_checks(w: EngineWorld) -> list[Occurrence]:
    everything = await w.tasks.with_latest_between(date(2020, 1, 1), date(2040, 1, 1))
    return [o for o in everything if o.origin is TaskOrigin.calibration]


async def test_eight_calibrating_plants_never_have_more_than_five_checks_due_on_a_day(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    plants = [await w.new_plant() for _ in range(8)]
    await water_all(w, plants)
    checks = await calibration_checks(w)
    assert len(checks) == 8
    per_day = {d: [o for o in checks if o.due_on == d] for d in {o.due_on for o in checks}}
    assert max(len(v) for v in per_day.values()) == 5
    first, second = sorted(per_day)
    assert (second - first).days == 1  # the excess moves to the next day with room
    assert sorted(o.plant_id for o in per_day[second]) == sorted(plants)[5:]  # stable order by ID
    assert all(
        o.payload and "ideal_on" in o.payload for o in checks
    )  # a moved item keeps its payload


async def test_a_lower_plant_id_displaces_a_higher_one_and_the_move_keeps_the_payload(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    plants = [await w.new_plant() for _ in range(8)]
    for pid in reversed(plants):  # the highest IDs ask first
        await water_all(w, [pid])
    by_plant = {o.plant_id: o for o in await calibration_checks(w)}
    first = min(o.due_on for o in by_plant.values())
    assert [by_plant[p].due_on for p in plants] == [first] * 5 + [first + DAY] * 3
    moved = by_plant[plants[-1]]  # it was first on the earlier day and was pushed back
    assert moved.payload is not None and moved.payload["ideal_on"] == first.isoformat()
    assert moved.original_latest_on == moved.latest_on  # a new date: escalation counts from it


async def test_each_plant_gets_exactly_one_extra_check_in_each_of_its_first_three_cycles(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    plants = [await w.new_plant() for _ in range(3)]
    for _ in range(5):  # five waterings: cycles one to four begin, the fourth is not calibrating
        await water_all(w, plants)
        w.clock.advance(10 * DAY)
    checks = await calibration_checks(w)
    for pid in plants:
        mine = [o for o in checks if o.plant_id == pid]
        assert len(mine) == 3, mine
        assert len({o.source_ref for o in mine}) == 3  # one per cycle-starting watering
    assert all(o.origin is TaskOrigin.calibration for o in checks)


async def test_undoing_a_watering_cancels_its_calibration_check(engine_world: EngineWorld) -> None:
    w = engine_world
    pid = await w.new_plant()
    entry = await w.watering(pid, happened_at=w.clock.now(), recorded_at=w.clock.now())
    await w.drain()
    check = await only(w, pid, TaskKind.check, origin=TaskOrigin.calibration)
    assert check.source_ref == f"care:{entry}"
    await w.care.undo(w.admin, UndoTarget(kind="care", id=entry))
    await w.drain()
    assert (await w.tasks.get(check.id)).state is TaskState.cancelled


# -- diagnosis follow-ups ----------------------------------------------------------------------------


def diagnosis(issue: IssueKey, due_in_days: int | None) -> DiagnosisContent:
    return DiagnosisContent(
        summary="Pale leaves",
        causes=(),
        actions=(),
        do_not=(),
        issue_key=issue,
        pest_type=None,
        risks_noticed=(),
        suggested_status=None,
        follow_up=None
        if due_in_days is None
        else FollowUpSpec(
            due_in_days=due_in_days, observation=ObservationKind.same, what_to_look_for="Look"
        ),
        staged_plan=None,
    )


async def test_a_diagnosis_with_a_follow_up_creates_it_without_anyone_accepting(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await past_calibration(w)
    stored = await w.health.record_diagnosis(
        SYSTEM, pid, diagnosis(IssueKey.underwatering, 3), analysis_id=None
    )
    follow = await only(w, pid, TaskKind.follow_up)
    assert follow.origin is TaskOrigin.diagnosis_follow_up
    assert (follow.due_on, follow.latest_on) == (w.today + 3 * DAY, w.today + 4 * DAY)
    assert follow.issue_key is IssueKey.underwatering and follow.observation is ObservationKind.same
    assert follow.source_ref == f"diagnosis:{stored.id}"
    (event,) = await w.events("diagnosis_recorded")
    await planner_of(w).on_diagnosis(event)  # the event delivered again
    assert (await only(w, pid, TaskKind.follow_up)).id == follow.id


async def test_a_newer_diagnosis_supersedes_only_the_follow_up_of_the_same_issue(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await past_calibration(w)
    await w.health.record_diagnosis(
        SYSTEM, pid, diagnosis(IssueKey.underwatering, 3), analysis_id=None
    )
    await w.drain()
    await w.health.record_diagnosis(SYSTEM, pid, diagnosis(IssueKey.low_light, 5), analysis_id=None)
    await w.drain()
    assert len(await occurrences_of(w, pid, TaskKind.follow_up)) == 2
    await w.health.record_diagnosis(
        SYSTEM, pid, diagnosis(IssueKey.underwatering, 7), analysis_id=None
    )
    await w.drain()
    open_ = await occurrences_of(w, pid, TaskKind.follow_up)
    assert sorted(o.issue_key.value for o in open_ if o.issue_key) == ["low_light", "underwatering"]
    assert sorted(o.due_on for o in open_) == [w.today + 5 * DAY, w.today + 7 * DAY]


async def test_a_diagnosis_without_a_follow_up_creates_none(engine_world: EngineWorld) -> None:
    w = engine_world
    pid = await past_calibration(w)
    await w.health.record_diagnosis(SYSTEM, pid, diagnosis(IssueKey.other, None), analysis_id=None)
    assert await occurrences_of(w, pid, TaskKind.follow_up) == []

"""Chore recurrence, intake questions and the engine.first_chores job (care-rules.md 10)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest

from plantnurse.container import Daily, JobOutcome, JobRunner
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    CareOrigin,
    CheckKind,
    FactState,
    GrowingMedium,
    LazyFact,
    PlantStatus,
    ReadingLevel,
    StatusSource,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.ids import OperationId, PlantId
from plantnurse.domain.light_weather import Weather
from plantnurse.domain.services import Completed, CompletionInput, Occurrence, UndoTarget
from plantnurse.engine.care_windows import constants as k
from tests.contracts.light_weather import ELEV, LAT, LON, ZONE, measured_hours
from tests.engine.care_windows.conftest import occurrences_of, planner_of
from tests.engine.conftest import EngineWorld
from tests.engine.support import past_calibration
from tests.fakes.light_weather import FakeWeather

DAY = timedelta(days=1)
MARCH = datetime(2027, 3, 5, 10, 0, tzinfo=UTC)
JUNE = datetime(2027, 6, 14, 10, 0, tzinfo=UTC)


async def run_job(w: EngineWorld) -> None:
    await planner_of(w).run_first_chores(w.clock.now())
    await w.drain()


async def chores(w: EngineWorld, pid: PlantId) -> dict[TaskKind, Occurrence]:
    return {o.kind: o for o in await occurrences_of(w, pid, origin=TaskOrigin.recurrence)}


async def set_profile(w: EngineWorld, pid: PlantId, **changes: Any) -> None:
    key = (await w.inventory.plant(pid)).species_key
    assert key is not None
    profile = await w.book.get(key)
    assert profile is not None
    w.book.put(profile.model_copy(update=changes))


async def complete(w: EngineWorld, occ: Occurrence, happened_at: datetime) -> str | None:
    plant = await w.inventory.plant(occ.plant_id)
    done = await w.tasks.complete(
        w.admin,
        occ.id,
        plant.care_state_revision,
        CompletionInput(response=TaskResponse.done, happened_at=happened_at),
        operation_id=OperationId(f"test:{occ.id}:{happened_at.isoformat()}"),
    )
    assert isinstance(done, Completed)
    await w.drain()
    return done.record_ref


async def test_the_first_chores_come_when_the_plant_has_a_class_at_an_offset_by_plant_id(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    plants = [await w.new_plant() for _ in range(3)]
    await w.drain()
    for pid in plants:
        mine = await chores(w, pid)
        assert set(mine) == {
            TaskKind.rotate,
            TaskKind.clean_leaves,
            TaskKind.pest_check,
            TaskKind.repot_check,
        }  # December: no feeding; the profile says misting does not help; no heating season known
        for kind, occ in mine.items():
            interval = k.CHORE_INTERVAL_DAYS[kind]
            assert occ.due_on == w.today + timedelta(days=int(pid) % interval), kind
    assert len({(await chores(w, p))[TaskKind.rotate].due_on for p in plants}) == 3  # spread out


async def test_an_unknown_class_waits_for_a_species_and_then_gets_its_chores(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant(sensitivity=None)
    await w.drain()
    assert await chores(w, pid) == {}
    key = (await w.inventory.plant(await w.new_plant())).species_key  # a species the book knows
    await w.inventory.set_species(w.admin, pid, key, "Known", 0.9, confirmed=True)
    await w.drain()
    assert TaskKind.rotate in await chores(w, pid)


async def test_water_culture_and_clay_pebbles_get_their_own_recurrences(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    culture = await w.new_plant(medium=GrowingMedium.water_culture, sensitivity=None)
    pebbles = await w.new_plant(medium=GrowingMedium.clay_pebbles_reservoir, sensitivity=None)
    soil = await w.new_plant(sensitivity=None)
    await w.drain()
    assert set(await chores(w, culture)) == {TaskKind.water_change}
    assert set(await chores(w, pebbles)) == {TaskKind.flush}
    assert await chores(w, soil) == {}
    water_change = (await chores(w, culture))[TaskKind.water_change]
    assert (water_change.earliest_on, water_change.latest_on) == (
        water_change.due_on - DAY,
        water_change.due_on + DAY,
    )


async def test_misting_only_where_the_profile_says_it_helps(engine_world: EngineWorld) -> None:
    w = engine_world
    no, yes = await w.new_plant(), await w.new_plant()
    await set_profile(w, yes, misting_helps=True)
    await run_job(w)
    assert TaskKind.mist not in await chores(w, no)
    assert TaskKind.mist in await chores(w, yes)


async def test_humidity_care_only_in_the_heating_season(engine_world: EngineWorld) -> None:
    w = engine_world
    weather = FakeWeather(w.clock)
    await weather.arrange.set_location(LAT, LON, ELEV, ZONE)
    await weather.arrange.archive_ready()
    w.container.provide(Weather, cast(Any, weather))
    pid = await w.new_plant()
    await run_job(w)
    assert TaskKind.humidity_care not in await chores(w, pid)  # no cold spell yet
    weather.store(measured_hours(w.clock.now(), 120, temperature_c=5.0))
    await run_job(w)
    assert TaskKind.humidity_care in await chores(w, pid)


async def test_feeding_only_in_the_species_months_and_never_for_a_critical_plant(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    healthy = await w.new_plant()
    sick = await w.new_plant(status=PlantStatus.critical)
    await run_job(w)  # December: outside the feeding months of the profile (April to September)
    assert TaskKind.feed not in await chores(w, healthy)
    w.clock.set(JUNE)
    await run_job(w)
    feed = (await chores(w, healthy))[TaskKind.feed]
    assert (feed.earliest_on, feed.latest_on) == (feed.due_on - 3 * DAY, feed.due_on + 7 * DAY)
    assert TaskKind.feed not in await chores(w, sick)  # the feed guard holds for a critical plant


async def test_an_open_feed_chore_is_superseded_while_feeding_is_held_and_comes_back_after(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    w.clock.set(JUNE)
    await run_job(w)
    feed = (await chores(w, pid))[TaskKind.feed]
    await w.health.set_status(
        w.admin, pid, PlantStatus.stressed, reason="test", source=StatusSource.admin
    )
    await planner_of(w).sync_plant(pid)
    await w.drain()
    assert (await w.tasks.get(feed.id)).state is TaskState.superseded
    assert TaskKind.feed not in await chores(w, pid)
    await run_job(w)
    assert TaskKind.feed not in await chores(w, pid)  # still held: none is made
    await w.health.set_status(
        w.admin, pid, PlantStatus.healthy, reason="test", source=StatusSource.admin
    )
    w.clock.advance(DAY)
    await run_job(w)
    assert TaskKind.feed in await chores(w, pid)


async def test_completing_a_rotation_creates_the_next_from_the_day_it_happened_and_undo_cancels(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    w.clock.set(MARCH)
    await run_job(w)
    first = (await chores(w, pid))[TaskKind.rotate]
    ref = await complete(w, first, datetime(2027, 3, 3, 12, 0, tzinfo=UTC))
    nxt = (await chores(w, pid))[TaskKind.rotate]
    # done on the third, before its due day: counted from the due day (QA Q9)
    assert nxt.id != first.id and nxt.due_on == first.due_on + 14 * DAY
    assert nxt.predecessor_id == first.id
    await run_job(w)
    await run_job(w)  # running the generator again creates nothing more
    assert len(await occurrences_of(w, pid, TaskKind.rotate)) == 1
    assert ref is not None
    await w.care.undo(w.admin, UndoTarget(kind="care", id=int(ref.removeprefix("care:"))))
    await w.drain()
    assert (await chores(w, pid))[TaskKind.rotate].id == first.id  # the completion is reopened ...
    assert (await w.tasks.get(nxt.id)).state.value == "cancelled"  # ... and its successor cancelled
    await run_job(w)
    assert len(await occurrences_of(w, pid, TaskKind.rotate)) == 1
    again = await complete(w, first, datetime(2027, 3, 4, 12, 0, tzinfo=UTC))  # done again
    assert again != ref
    assert (await chores(w, pid))[TaskKind.rotate].due_on == first.due_on + 14 * DAY


async def test_care_logged_without_its_task_still_starts_the_next_chore(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant(medium=GrowingMedium.water_culture, sensitivity=None)
    await w.drain()
    first = (await chores(w, pid))[TaskKind.water_change]
    await w.watering(
        pid, happened_at=w.clock.now() - 2 * DAY, recorded_at=w.clock.now(), origin=CareOrigin.app
    )
    await w.drain()
    nxt = (await chores(w, pid))[TaskKind.water_change]
    assert nxt.id != first.id and nxt.due_on == max(first.due_on, w.today - 2 * DAY) + 7 * DAY


async def test_a_members_cancel_counts_as_a_skip_and_the_systems_does_not(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    kept, archived = await w.new_plant(), await w.new_plant()
    await w.drain()
    skipped = (await chores(w, kept))[TaskKind.clean_leaves]
    await w.tasks.cancel(w.admin, skipped.id, reason="not needed")
    await w.drain()
    nxt = (await chores(w, kept))[TaskKind.clean_leaves]
    assert nxt.id != skipped.id and nxt.due_on == max(skipped.due_on, w.today) + timedelta(days=30)
    await w.inventory.archive(w.admin, archived)
    await w.drain()
    assert await w.tasks.open_for_plant(archived) == ()  # nothing follows an archive


async def test_the_job_is_registered_at_quarter_to_six(engine_world: EngineWorld) -> None:
    jobs = {j.name: j for j in engine_world.container.jobs.list()}
    job = jobs["engine.first_chores"]
    assert (job.schedule, job.after) == (Daily(k.JOB_FIRST_CHORES_AT), ())
    assert k.JOB_FIRST_CHORES_AT.hour * 60 + k.JOB_FIRST_CHORES_AT.minute == 5 * 60 + 45


async def test_the_job_runs_through_the_runner_and_creates_what_is_missing(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    await w.drain()
    for occ in await occurrences_of(w, pid, origin=TaskOrigin.recurrence):
        await w.tasks.cancel(w.admin, occ.id, reason="cleared")  # a member's cancel: chain goes on
    other = await w.new_plant()
    await w.drain()
    for occ in await occurrences_of(w, other, TaskKind.rotate):
        await w.tasks.supersede(SYSTEM, occ.id)
    w.clock.advance(DAY)  # a day later: the plant is back, say, and nothing of its chores is open
    outcome = await w.container.get(JobRunner).run_now("engine.first_chores", w.clock.now())
    assert outcome is JobOutcome.ok
    await w.drain()
    assert TaskKind.rotate in await chores(w, other)  # no state, no open item: a first one again


# -- intake questions ---------------------------------------------------------------------------------


async def test_one_intake_question_per_plant_with_the_next_missing_fact(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    await run_job(w)
    await run_job(w)
    (question,) = await occurrences_of(w, pid, TaskKind.intake_question)
    fact = await w.inventory.next_missing_fact(pid)
    assert fact is not None and question.payload == {"fact": fact.value}
    assert (question.earliest_on, question.latest_on) == (w.today, w.today + 14 * DAY)
    assert question.origin is TaskOrigin.intake_question


async def test_a_postponed_question_comes_again_only_after_the_gap(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    await run_job(w)
    (question,) = await occurrences_of(w, pid, TaskKind.intake_question)
    plant = await w.inventory.plant(pid)
    await w.tasks.complete(
        w.admin,
        question.id,
        plant.care_state_revision,
        CompletionInput(response=TaskResponse.not_now),
        operation_id=OperationId("test:not_now"),
    )
    w.clock.advance(timedelta(days=k.INTAKE_ASK_GAP_DAYS - 1))
    await run_job(w)
    assert await occurrences_of(w, pid, TaskKind.intake_question) == []
    w.clock.advance(DAY)
    await run_job(w)
    (again,) = await occurrences_of(w, pid, TaskKind.intake_question)
    assert (
        again.id != question.id and again.payload == question.payload
    )  # the skipped fact is asked again


@pytest.mark.parametrize("how", ["not_now", "cancel"])
async def test_the_gap_counts_from_the_day_the_question_was_resolved_not_created(
    engine_world: EngineWorld, how: str
) -> None:
    w = engine_world
    pid = await w.new_plant()
    await run_job(w)
    (question,) = await occurrences_of(w, pid, TaskKind.intake_question)
    w.clock.advance(5 * DAY)  # it waits five days, then is put off
    if how == "cancel":
        await w.tasks.cancel(w.admin, question.id, reason="not interested")
    else:
        await w.tasks.complete(
            w.admin,
            question.id,
            (await w.inventory.plant(pid)).care_state_revision,
            CompletionInput(response=TaskResponse.not_now),
            operation_id=OperationId("test:gap"),
        )
    resolved_on = w.today
    w.clock.advance(timedelta(days=k.INTAKE_ASK_GAP_DAYS - 1))  # resolution day + 13
    await run_job(w)
    assert w.today == resolved_on + timedelta(days=13)
    assert await occurrences_of(w, pid, TaskKind.intake_question) == []
    w.clock.advance(DAY)  # resolution day + 14
    await run_job(w)
    assert len(await occurrences_of(w, pid, TaskKind.intake_question)) == 1


async def test_an_answered_question_is_followed_at_once_by_the_next_missing_fact(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    await run_job(w)
    (first,) = await occurrences_of(w, pid, TaskKind.intake_question)
    assert first.payload is not None
    await w.inventory.set_fact_state(
        w.admin, pid, LazyFact(first.payload["fact"]), FactState.unknown, occurrence_id=first.id
    )
    (second,) = await occurrences_of(w, pid, TaskKind.intake_question)  # no job run, no wait
    assert second.id != first.id and second.payload != first.payload
    assert (await w.tasks.get(first.id)).response is TaskResponse.answered


async def test_a_cancelled_question_waits_the_gap_like_a_postponed_one(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    await run_job(w)
    (first,) = await occurrences_of(w, pid, TaskKind.intake_question)
    await w.tasks.cancel(w.admin, first.id, reason="not interested")
    w.clock.advance(timedelta(days=k.INTAKE_ASK_GAP_DAYS - 1))
    await run_job(w)
    assert await occurrences_of(w, pid, TaskKind.intake_question) == []
    w.clock.advance(DAY)
    await run_job(w)
    assert len(await occurrences_of(w, pid, TaskKind.intake_question)) == 1


async def test_a_plant_nobody_has_missing_facts_for_gets_no_question(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await past_calibration(w)
    for fact in LazyFact:
        await w.inventory.set_fact_state(
            w.admin,
            pid,
            fact,
            FactState.unknown,
        )
    await run_job(w)
    assert await occurrences_of(w, pid, TaskKind.intake_question) == []


async def test_purging_a_plant_removes_the_state_this_package_kept(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await past_calibration(w, status=PlantStatus.critical)
    at = w.clock.now()
    await w.reading(pid, CheckKind.finger_depth, ReadingLevel.wet, happened_at=at, recorded_at=at)
    await run_job(w)
    state = w.container.state_for(k.PACKAGE)
    assert any(f":{pid}" in key for key in await state.list(k.STATE_PREFIX))
    await w.inventory.purge(w.admin, pid)
    await w.drain()
    assert not [key for key in await state.list(k.STATE_PREFIX) if f":{pid}" in key]

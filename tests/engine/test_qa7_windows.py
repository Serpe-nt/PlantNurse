"""QA round 7 (2026-12-16), engine windows: undo of a watering, a skip due today, chore keys, the input
hash of outdoor plants, and the interrupted record of a retried job."""

from __future__ import annotations

from datetime import date, time, timedelta

from sqlalchemy import select

from plantnurse.container import Daily, JobOutcome, JobRegistry
from plantnurse.db.models.engine import JobRunRow
from plantnurse.domain.enums import (
    DecisionAction,
    PlantStatus,
    StatusSource,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
    WeatherCondition,
)
from plantnurse.domain.ids import OperationId
from plantnurse.domain.light_weather import WeatherSummary
from plantnurse.domain.services import Completed, CompletionInput, UndoTarget
from plantnurse.engine.evaluation.state import state_hash
from tests.engine.care_windows.conftest import occurrences_of, planner_of
from tests.engine.care_windows.test_chores import JUNE, chores, run_job, set_profile
from tests.engine.care_windows.test_occurrences import evaluate
from tests.engine.conftest import EngineWorld
from tests.engine.support import MIN, past_calibration
from tests.engine.test_job_runner import DAY1, local, runner_for

DAY = timedelta(days=1)


async def test_undoing_a_watering_brings_its_item_back_though_a_skip_was_made_with_it(
    engine_world: EngineWorld,
) -> None:
    w = engine_world  # lang_two_members_inputs-1, lang_two_members_timing-1
    pid = await past_calibration(w)
    await evaluate(w, pid, action=DecisionAction.water, due_in_days=0)
    (item,) = await occurrences_of(w, pid, TaskKind.water)
    plant = await w.inventory.plant(pid)
    done = await w.tasks.complete(
        w.admin,
        item.id,
        plant.care_state_revision,
        CompletionInput(response=TaskResponse.watered),
        operation_id=OperationId("qa7-water"),
    )
    assert isinstance(done, Completed)
    await evaluate(w, pid, action=DecisionAction.skip, due_in_days=7)  # made with the watering
    await w.drain()
    assert await occurrences_of(w, pid, TaskKind.water) == []
    w.clock.advance(MIN)
    assert (await w.care.undo(w.admin, UndoTarget(kind="care", id=_entry_id(done)))).undone
    await planner_of(w).sync_plant(pid)  # the re-evaluation the void queued has not run yet
    await w.drain()
    (back,) = await occurrences_of(w, pid, TaskKind.water)
    assert back.id == item.id and back.state is TaskState.open
    assert (back.earliest_on, back.due_on, back.latest_on) == (
        item.earliest_on,
        item.due_on,
        item.latest_on,
    )


def _entry_id(done: Completed) -> int:
    assert done.record_ref is not None
    return int(done.record_ref.split(":")[1])


async def test_a_skip_due_today_gives_its_item_and_keeps_it_when_carried(
    engine_world: EngineWorld,
) -> None:
    w = engine_world  # care_windows_contract-1
    pid = await past_calibration(w, last_hours_ago=8 * 24)
    await evaluate(w, pid, action=DecisionAction.skip, due_in_days=0, review_in_days=3)
    item = (
        await occurrences_of(w, pid, TaskKind.water, TaskKind.check, origin=TaskOrigin.decision)
    )[0]
    assert item.earliest_on <= w.today
    await planner_of(w).sync_plant(pid, w.today)  # the next morning's sync: the same item stays
    assert (await w.tasks.get(item.id)).state is TaskState.open


async def test_a_withdrawn_feed_chore_is_made_again_when_feeding_is_back_before_its_due_day(
    engine_world: EngineWorld,
) -> None:
    w = engine_world  # chores_contract-1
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
    await w.health.set_status(
        w.admin, pid, PlantStatus.healthy, reason="test", source=StatusSource.admin
    )
    await run_job(w)  # the same day: before the old due day passes
    again = (await chores(w, pid))[TaskKind.feed]
    assert again.id != feed.id and again.due_on == feed.due_on


async def test_a_mist_chore_withdrawn_by_the_profile_is_made_again_before_its_due_day(
    engine_world: EngineWorld,
) -> None:
    w = engine_world  # chores_contract-1, the withdraw_inapplicable path
    pid = await w.new_plant()
    await set_profile(w, pid, misting_helps=True)
    await run_job(w)
    mist = (await chores(w, pid))[TaskKind.mist]
    await set_profile(w, pid, misting_helps=False)
    assert await planner_of(w).withdraw_inapplicable()
    await w.drain()
    assert (await w.tasks.get(mist.id)).state is TaskState.superseded
    await set_profile(w, pid, misting_helps=True)
    await run_job(w)  # before the old due day
    again = (await chores(w, pid))[TaskKind.mist]
    assert again.id != mist.id and again.due_on == mist.due_on


def _weather(day: date) -> WeatherSummary:
    return WeatherSummary(
        local_date=day,
        condition=next(iter(WeatherCondition)),
        mean_daytime_cloud_cover=40.0,
        max_temperature_c=12.0,
        min_temperature_c=4.0,
        precipitation_mm=0.0,
        low_light_day=False,
        global_light_ratio=1.0,
        is_forecast=False,
    )


def test_the_hash_ignores_the_date_inside_the_outdoor_weather() -> None:
    def core(day: date, rain: float = 0.0) -> dict[str, object]:
        weather = _weather(day).model_copy(update={"precipitation_mm": rain})
        return {"local_date": day, "outdoor_weather": weather, "_trend_for_hash": "unclear"}

    assert state_hash(core(date(2026, 12, 16))) == state_hash(core(date(2026, 12, 17)))
    assert state_hash(core(date(2026, 12, 16))) != state_hash(core(date(2026, 12, 16), rain=5.0))


async def test_a_run_a_restart_left_running_is_recorded_interrupted_before_its_retry(
    bare_world: EngineWorld, monkeypatch: object
) -> None:
    w = bare_world  # job_runner_contract-2
    registry = JobRegistry()

    async def job(now: object) -> None:
        return None

    registry.add("daily", Daily(time(6, 0)), (), job)
    scheduled = local(DAY1, 6, 0)
    async with w.db.transaction() as session:
        session.add(
            JobRunRow(
                job="daily",
                run_key="daily:2026-12-01",
                scheduled_for=scheduled,
                started_at=scheduled,
                outcome=JobOutcome.running,
                attempts=1,
            )
        )
    runner = runner_for(w, registry)
    seen: list[JobOutcome] = []
    begin = runner._begin

    async def watching(*args: object, **kwargs: object) -> None:
        async with w.db.session() as session:
            row = (await session.execute(select(JobRunRow))).scalar_one()
            seen.append(row.outcome)
        await begin(*args, **kwargs)  # type: ignore[arg-type]

    runner._begin = watching  # type: ignore[method-assign]
    await runner.run_due(local(DAY1, 6, 5))
    assert seen == [JobOutcome.interrupted]
    async with w.db.session() as session:
        row = (await session.execute(select(JobRunRow))).scalar_one()
        assert (row.outcome, row.attempts) == (JobOutcome.ok, 2)
        assert row.note == "attempt 1 was interrupted; retried"

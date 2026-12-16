"""The job runner with the engine's own jobs: catch-up, ordering, isolation, DST, restarts."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from plantnurse.container import Daily, Interval, JobFn, JobOutcome, JobRegistry
from plantnurse.db.models.engine import JobRunRow
from plantnurse.domain.services import Household
from plantnurse.engine.job_runner import runner as runner_module
from plantnurse.engine.job_runner.runner import JobRunnerImpl
from tests.engine.conftest import EngineWorld, JobArrange
from tests.engine.support import MIN, past_calibration

BERLIN = ZoneInfo("Europe/Berlin")
LISBON = ZoneInfo("Europe/Lisbon")
DAY1 = date(2026, 12, 1)


def local(day: date, hour: int, minute: int = 0, zone: ZoneInfo = BERLIN) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=zone).astimezone(UTC)


def runner_for(w: EngineWorld, registry: JobRegistry) -> JobRunnerImpl:
    """A runner as a fresh process start would build it: same database, nothing in memory."""
    household = w.container.get(Household)

    async def settings() -> object:
        return await household.settings()

    return JobRunnerImpl(
        db=w.db,
        clock=w.clock,
        registry=registry,
        zone=w.engine.deps.zone,
        settings=settings,  # type: ignore[arg-type]
    )


async def runs(w: EngineWorld) -> dict[str, JobOutcome]:
    async with w.db.session() as session:
        rows = (await session.execute(select(JobRunRow))).scalars().all()
        return {r.job: r.outcome for r in rows}


def recorder(name: str, calls: list[tuple[str, datetime]]) -> JobFn:
    async def job(now: datetime) -> None:
        calls.append((name, now))

    return job


# -- the morning evaluation on the runner ------------------------------------------------------


async def test_a_restart_at_half_past_eleven_runs_the_missed_morning_evaluation(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    pid = await past_calibration(w)
    runner = runner_for(w, w.container.jobs)  # the process was down since 05:00 UTC
    await runner.run_due(local(DAY1, 11, 30))
    assert await w.store.current(pid, DAY1) is not None
    assert [at for _, at in w.advisor.calls] == [w.clock.now()]
    outcomes = await runs(w)
    assert outcomes["engine.evaluate"] is JobOutcome.ok
    assert set(outcomes.values()) == {JobOutcome.ok}  # nothing recorded as skipped or missed
    await runner_for(w, w.container.jobs).run_due(local(DAY1, 11, 31))
    assert len(w.advisor.calls) == 1


async def _with_light(w: EngineWorld, at: time | None, order: list[str]) -> JobRunnerImpl:
    async def light(_: datetime) -> None:
        order.append("light")

    async def during(_: object) -> None:
        order.append("evaluate")

    w.advisor.during = during
    if at is not None:
        w.container.jobs.add("light.yesterday", Daily(at), (), light)
    return runner_for(w, w.container.jobs)


async def test_evaluation_waits_for_the_light_job_it_runs_after(bare_world: EngineWorld) -> None:
    w = bare_world
    await past_calibration(w)
    order: list[str] = []
    runner = await _with_light(w, time(6, 10), order)
    await runner.run_due(local(DAY1, 6, 0))
    assert order == []
    await runner.run_due(local(DAY1, 6, 10))
    assert order == ["light", "evaluate"]


async def test_evaluation_runs_at_six_when_the_light_job_was_never_registered(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    await past_calibration(w)
    order: list[str] = []
    runner = await _with_light(w, None, order)
    await runner.run_due(local(DAY1, 6, 0))
    assert order == ["evaluate"]


async def test_evaluation_runs_at_half_past_six_and_logs_why_when_light_did_not_run(
    bare_world: EngineWorld, caplog: pytest.LogCaptureFixture
) -> None:
    w = bare_world
    await past_calibration(w)
    order: list[str] = []
    runner = await _with_light(w, time(9, 0), order)  # registered, but not due yet
    await runner.run_due(local(DAY1, 6, 0))
    await runner.run_due(local(DAY1, 6, 29))
    assert order == []
    with caplog.at_level(logging.WARNING):
        await runner.run_due(local(DAY1, 6, 30))
    assert order == ["evaluate"]
    why = [r for r in caplog.records if getattr(r, "missing", None) == "light.yesterday"]
    assert why and getattr(why[0], "job", None) == "engine.evaluate"


# -- failure, repeats and interruptions --------------------------------------------------------


async def test_a_failing_job_is_recorded_and_the_next_call_runs_the_others(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    registry = JobRegistry()
    calls: list[tuple[str, datetime]] = []

    async def boom(_: datetime) -> None:
        raise RuntimeError("boom")

    registry.add("boom", Interval(300), (), boom)
    registry.add("other", Interval(300), (), recorder("other", calls))
    runner = runner_for(w, registry)
    start = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    await runner.run_due(start)  # returns normally
    assert (await runs(w))["boom"] is JobOutcome.failed
    assert len(calls) == 1
    await runner.run_due(start + 2 * MIN)  # the same slot: nothing runs twice
    assert len(calls) == 1
    await runner.run_due(start + 5 * MIN)  # the next slot
    assert len(calls) == 2


async def test_an_interrupted_run_is_retried_once(bare_world: EngineWorld) -> None:
    w = bare_world
    registry = JobRegistry()
    calls: list[tuple[str, datetime]] = []
    registry.add("daily", Daily(time(6, 0)), (), recorder("daily", calls))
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
    await runner_for(w, registry).run_due(local(DAY1, 6, 5))  # the first start died mid-run
    assert len(calls) == 1
    assert (await runs(w))["daily"] is JobOutcome.ok
    await runner_for(w, registry).run_due(local(DAY1, 6, 6))
    assert len(calls) == 1


async def test_a_run_that_died_twice_is_not_retried_again(bare_world: EngineWorld) -> None:
    w = bare_world
    registry = JobRegistry()
    calls: list[tuple[str, datetime]] = []
    registry.add("daily", Daily(time(6, 0)), (), recorder("daily", calls))
    scheduled = local(DAY1, 6, 0)
    async with w.db.transaction() as session:
        session.add(
            JobRunRow(
                job="daily",
                run_key="daily:2026-12-01",
                scheduled_for=scheduled,
                started_at=scheduled,
                outcome=JobOutcome.running,
                attempts=2,
            )
        )
    await runner_for(w, registry).run_due(local(DAY1, 6, 5))
    assert calls == []
    assert (await runs(w))["daily"] is JobOutcome.interrupted


async def test_run_now_does_not_start_a_third_attempt(bare_world: EngineWorld) -> None:
    w = bare_world
    registry = JobRegistry()
    calls: list[tuple[str, datetime]] = []
    registry.add("daily", Daily(time(6, 0)), (), recorder("daily", calls))
    scheduled = local(DAY1, 6, 0)
    async with w.db.transaction() as session:
        session.add(
            JobRunRow(
                job="daily",
                run_key="daily:2026-12-01",
                scheduled_for=scheduled,
                started_at=scheduled,
                outcome=JobOutcome.running,
                attempts=2,
            )
        )
    outcome = await runner_for(w, registry).run_now("daily", local(DAY1, 6, 5))
    assert outcome is JobOutcome.interrupted
    assert calls == []
    assert (await runs(w))["daily"] is JobOutcome.interrupted


# -- daylight saving, with restarts ------------------------------------------------------------


async def _run_across(
    w: EngineWorld, registry: JobRegistry, start: datetime, minutes: int, restarts: tuple[int, ...]
) -> None:
    runner = runner_for(w, registry)
    for step in range(minutes):
        if step in restarts:
            runner = runner_for(w, registry)  # a new process
        await runner.run_due(start + step * MIN)


async def test_a_lisbon_job_at_half_past_one_runs_once_on_each_change_day(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    await JobArrange(w, JobRegistry()).set_time_zone("Europe/Lisbon")
    registry = JobRegistry()
    calls: list[tuple[str, datetime]] = []
    registry.add("night", Daily(time(1, 30)), (), recorder("night", calls))
    # 29 March 2026: 01:00 UTC is 02:00 local, the hour 01:00-02:00 does not exist
    await _run_across(w, registry, datetime(2026, 3, 29, 0, 0, tzinfo=UTC), 180, (50, 100, 150))
    assert len(calls) == 1
    assert calls[0][1].astimezone(LISBON).time() == time(2, 0)
    # 25 October 2026: 01:30 happens twice, at 00:30 UTC and 01:30 UTC
    calls.clear()
    await _run_across(w, registry, datetime(2026, 10, 25, 0, 0, tzinfo=UTC), 180, (50, 100, 150))
    assert len(calls) == 1
    assert calls[0][1] == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)


async def test_each_local_date_runs_exactly_once_across_three_restarts(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    registry = JobRegistry()
    calls: list[tuple[str, datetime]] = []
    registry.add("morning", Daily(time(6, 0)), (), recorder("morning", calls))
    for day in range(3):
        for hour in (5, 6, 6, 12):
            at = local(DAY1 + timedelta(days=day), hour, 30 if hour == 6 else 0)
            await runner_for(w, registry).run_due(at)  # every call is a fresh start
    assert [c[1].astimezone(BERLIN).date() for c in calls] == [
        DAY1 + timedelta(days=n) for n in range(3)
    ]


# -- background continuation, in-flight runs and shutdown --------------------------------------


class SlowJob:
    """A daily job that waits for a release, so a test decides when and how it ends."""

    def __init__(self, fail: bool = False) -> None:
        self.started = 0
        self.release = asyncio.Event()
        self.fail = fail

    async def __call__(self, _: datetime) -> None:
        self.started += 1
        await self.release.wait()
        if self.fail:
            raise RuntimeError("late failure")


async def row_of(w: EngineWorld, key: str) -> JobRunRow:
    async with w.db.session() as session:
        row = (
            await session.execute(select(JobRunRow).where(JobRunRow.run_key == key))
        ).scalar_one()
        session.expunge(row)
        return row


async def settled(w: EngineWorld, key: str) -> JobRunRow:
    for _ in range(100):
        row = await row_of(w, key)
        if row.outcome is not JobOutcome.running:
            return row
        await asyncio.sleep(0.02)
    raise AssertionError("the job never finished")


@pytest.fixture
def short_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner_module, "JOB_FOREGROUND_BUDGET_S", 0.2)


@pytest.mark.parametrize(("fail", "outcome"), [(False, JobOutcome.ok), (True, JobOutcome.failed)])
async def test_a_job_past_the_budget_goes_on_in_the_background(
    bare_world: EngineWorld, short_budget: None, fail: bool, outcome: JobOutcome
) -> None:
    w = bare_world
    registry, slow = JobRegistry(), SlowJob(fail)
    registry.add("slow", Daily(time(6, 0)), (), slow)
    runner = runner_for(w, registry)
    await asyncio.wait_for(runner.run_due(local(DAY1, 6, 0)), timeout=2)  # control comes back
    key = "slow:2026-12-01"
    running = await row_of(w, key)
    assert running.outcome is JobOutcome.running and running.finished_at is None
    await runner.run_due(local(DAY1, 6, 1))  # the same slot while it runs: not started again
    assert slow.started == 1
    slow.release.set()
    done = await settled(w, key)
    assert done.outcome is outcome and done.finished_at is not None
    await runner.run_due(local(DAY1, 6, 2))
    assert slow.started == 1


async def test_run_now_waits_for_a_run_in_flight_instead_of_starting_another(
    bare_world: EngineWorld, short_budget: None
) -> None:
    w = bare_world
    registry, slow = JobRegistry(), SlowJob()
    registry.add("slow", Daily(time(6, 0)), (), slow)
    runner = runner_for(w, registry)
    await runner.run_due(local(DAY1, 6, 0))  # past the budget: running in the background
    asked = asyncio.create_task(runner.run_now("slow", local(DAY1, 6, 5)))
    await asyncio.sleep(0.1)
    assert not asked.done()
    slow.release.set()
    assert await asyncio.wait_for(asked, timeout=2) is JobOutcome.ok
    assert slow.started == 1
    row = await row_of(w, "slow:2026-12-01")
    assert row.attempts == 1 and row.note is None


async def test_a_shutdown_mid_run_is_retried_once_and_a_second_death_is_final(
    bare_world: EngineWorld, short_budget: None
) -> None:
    w = bare_world
    registry, slow = JobRegistry(), SlowJob()
    registry.add("slow", Daily(time(6, 0)), (), slow)
    key = "slow:2026-12-01"
    first = runner_for(w, registry)
    await first.run_due(local(DAY1, 6, 0))
    await first.close()  # the process stops mid-run
    died = await row_of(w, key)
    assert (died.outcome, died.attempts) == (JobOutcome.running, 1)

    second = runner_for(w, registry)  # a restart: retried, and the first death stays on record
    await second.run_due(local(DAY1, 6, 1))
    retried = await row_of(w, key)
    assert (retried.outcome, retried.attempts) == (JobOutcome.running, 2)
    assert retried.note == "attempt 1 was interrupted; retried"
    await second.close()  # and it dies again

    third = runner_for(w, registry)
    await third.run_due(local(DAY1, 6, 2))
    final = await row_of(w, key)
    assert final.outcome is JobOutcome.interrupted and final.finished_at is not None
    assert final.note is not None and "attempt 1 was interrupted" in final.note
    assert slow.started == 2  # never a third run
    await third.run_due(local(DAY1, 6, 3))
    assert slow.started == 2


async def test_a_retry_that_finishes_keeps_the_note_of_the_first_death(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    registry = JobRegistry()
    calls: list[tuple[str, datetime]] = []
    registry.add("daily", Daily(time(6, 0)), (), recorder("daily", calls))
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
    await runner_for(w, registry).run_due(local(DAY1, 6, 5))
    row = await row_of(w, "daily:2026-12-01")
    assert (row.outcome, row.attempts) == (JobOutcome.ok, 2)
    assert row.note == "attempt 1 was interrupted; retried"


async def test_a_tick_while_the_outcome_is_being_written_does_not_rerun_the_job(
    bare_world: EngineWorld, short_budget: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = bare_world
    registry = JobRegistry()
    calls: list[tuple[str, datetime]] = []
    registry.add("daily", Daily(time(6, 0)), (), recorder("daily", calls))
    runner = runner_for(w, registry)
    finish = runner._finish

    async def slow_finish(*args: Any, **kwargs: Any) -> None:
        await asyncio.sleep(0.6)  # the body is done, the outcome is not written yet
        await finish(*args, **kwargs)

    monkeypatch.setattr(runner, "_finish", slow_finish)
    await runner.run_due(local(DAY1, 6, 0))  # returns after the budget, the run still finishing
    assert (await row_of(w, "daily:2026-12-01")).outcome is JobOutcome.running
    await runner.run_due(local(DAY1, 6, 1))  # inside the window
    assert len(calls) == 1
    done = await settled(w, "daily:2026-12-01")
    assert (done.outcome, done.attempts, done.note) == (JobOutcome.ok, 1, None)
    assert len(calls) == 1


async def test_run_now_rechecks_for_a_run_a_tick_started_while_it_waited_for_the_lock(
    bare_world: EngineWorld, short_budget: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = bare_world
    registry, slow = JobRegistry(), SlowJob()
    registry.add("slow", Daily(time(6, 0)), (), slow)
    runner = runner_for(w, registry)
    begin = runner._begin

    async def slow_begin(*args: Any, **kwargs: Any) -> None:
        await asyncio.sleep(0.1)  # the tick holds the lock before its job is in flight
        await begin(*args, **kwargs)

    monkeypatch.setattr(runner, "_begin", slow_begin)
    tick = asyncio.create_task(runner.run_due(local(DAY1, 6, 0)))
    await asyncio.sleep(0.03)
    asked = asyncio.create_task(runner.run_now("slow", local(DAY1, 6, 0)))
    await tick  # returns after the budget; the job goes on
    await asyncio.sleep(0.1)
    assert not asked.done()
    slow.release.set()
    assert await asyncio.wait_for(asked, timeout=2) is JobOutcome.ok
    assert slow.started == 1
    assert (await row_of(w, "slow:2026-12-01")).attempts == 1

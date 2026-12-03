"""The morning evaluation, the pipeline's failure handling, clamps, on-demand and re-evaluation."""

from __future__ import annotations

import inspect
from datetime import date, timedelta
from typing import Any

import pytest

from plantnurse.db.models.engine import EvaluationProgressRow
from plantnurse.domain.enums import (
    CheckKind,
    DecisionAction,
    DecisionSource,
    EvalState,
    GrowingMedium,
    PlantStatus,
    ReadingLevel,
    StatusSource,
    TaskKind,
)
from plantnurse.domain.ids import PlantId
from tests.engine.conftest import EngineWorld, proposal
from tests.engine.support import AVG, DAY, HOUR, MIN, past_calibration, read_ago

FD = CheckKind.finger_depth


async def three_plants(w: EngineWorld) -> list[PlantId]:
    return [await past_calibration(w) for _ in range(3)]


async def completed(w: EngineWorld) -> list[Any]:
    return await w.events("evaluation_completed")


async def progress(w: EngineWorld) -> dict[int, EvalState]:
    from sqlalchemy import select

    async with w.db.session() as session:
        rows = (await session.execute(select(EvaluationProgressRow))).scalars().all()
        return {r.plant_id: r.state for r in rows}


# -- the morning run ---------------------------------------------------------------------------


async def test_morning_decides_every_plant_and_completes_once(engine_world: EngineWorld) -> None:
    w = engine_world
    plants = await three_plants(w)
    await w.jobs.run_morning(w.clock.now())
    for pid in plants:
        current = await w.store.current(pid, w.today)
        assert current is not None and current.source is DecisionSource.ai
    assert len(w.advisor.calls) == 3
    assert len(await w.events("decision_stored")) == 3
    done = await completed(w)
    assert len(done) == 1 and (done[0].plants, done[0].failed) == (3, 0)
    assert set((await progress(w)).values()) == {EvalState.done}
    await w.jobs.run_morning(w.clock.now())  # a second run changes nothing
    assert len(w.advisor.calls) == 3
    assert len(await completed(w)) == 1


async def test_no_advisor_call_for_an_unchanged_plant_with_a_future_review(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    quiet, touched, due = await three_plants(w)
    w.advisor.reply = lambda s: proposal(s, review_in_days=1 if s.plant_id == due else 7)
    await w.jobs.run_morning(w.clock.now())
    w.advisor.calls.clear()
    w.clock.set(w.clock.now() + DAY)
    await read_ago(w, touched, FD, ReadingLevel.dry, MIN)  # a new reading changes its input
    await w.jobs.run_morning(w.clock.now())
    called = sorted(pid for pid, _ in w.advisor.calls)
    assert quiet not in called  # carried: future review, unchanged hash
    assert touched in called  # a new reading
    assert due in called  # a due review with an unchanged hash still runs
    assert len(called) == 2
    assert len(await completed(w)) == 2  # one per date


async def test_the_first_call_finishes_first_and_four_run_together_at_most(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    for _ in range(12):
        await past_calibration(w)
    finished_at_start: list[int] = []

    async def during(_: object) -> None:
        finished_at_start.append(len(w.advisor.finished))

    w.advisor.during = during
    w.advisor.delay = 0.15
    await w.jobs.run_morning(w.clock.now())
    assert finished_at_start[0] == 0
    assert all(n >= 1 for n in finished_at_start[1:])  # nobody started before the first finished
    assert w.advisor.max_running == 4
    assert len(w.advisor.calls) == 12


# -- failures ----------------------------------------------------------------------------------


@pytest.mark.parametrize("culture", [False, True])
async def test_a_plant_whose_state_builder_fails_gets_a_flagged_default(
    engine_world: EngineWorld, monkeypatch: pytest.MonkeyPatch, culture: bool
) -> None:
    w = engine_world
    good = await three_plants(w)
    bad = (
        await w.new_plant(medium=GrowingMedium.water_culture)
        if culture
        else await past_calibration(w)
    )
    original = w.engine._snapshot

    async def snapshot(plant_id: PlantId, extra: Any = None) -> Any:
        if plant_id == bad:
            raise RuntimeError("builder broke")
        return await original(plant_id, extra)

    monkeypatch.setattr(w.engine, "_snapshot", snapshot)
    await w.jobs.run_morning(w.clock.now())
    failed = await w.store.current(bad, w.today)
    assert failed is not None
    assert failed.source is DecisionSource.failure_default
    assert failed.failure_kind == "RuntimeError"
    assert failed.action is (DecisionAction.skip if culture else DecisionAction.check_first)
    for pid in good:
        decision = await w.store.current(pid, w.today)
        assert decision is not None and decision.source is DecisionSource.ai
    done = await completed(w)
    assert len(done) == 1 and (done[0].plants, done[0].failed) == (4, 1)
    assert (await progress(w))[int(bad)] is EvalState.failed


async def test_an_advisor_that_raises_uses_the_estimator(engine_world: EngineWorld) -> None:
    w = engine_world
    pid = await past_calibration(w, earlier=(70, 60, 50), last_hours_ago=20 * 24)
    w.advisor.unavailable = True
    decision = await w.engine.evaluate_now(pid)
    assert decision.source is DecisionSource.fallback
    assert decision.action is DecisionAction.water  # past its estimate, guards permit
    assert "estimate" in decision.reason


async def test_a_restart_evaluates_only_the_remaining_plants(engine_world: EngineWorld) -> None:
    w = engine_world
    plants = [await past_calibration(w) for _ in range(6)]
    for pid in plants[:3]:  # the process died after half of them
        await w.engine.evaluate_plant(pid)
    assert await completed(w) == []
    w.advisor.calls.clear()
    await w.jobs.run_morning(w.clock.now())
    assert sorted(pid for pid, _ in w.advisor.calls) == sorted(plants[3:])
    assert len(await completed(w)) == 1
    await w.jobs.run_morning(w.clock.now())
    assert len(await completed(w)) == 1


# -- clamping ----------------------------------------------------------------------------------


async def test_out_of_range_answers_are_clamped_and_counted(engine_world: EngineWorld) -> None:
    w = engine_world
    pid = await w.new_plant(sensitivity=AVG, status=PlantStatus.critical)
    await read_ago(w, pid, FD, ReadingLevel.dry, 30 * MIN)
    w.advisor.reply = lambda s: proposal(
        s, reason="word " * 60, review_in_days=8, confidence=1.4, due_in_days=90
    )
    decision = await w.engine.evaluate_now(pid)
    assert decision.action is DecisionAction.water
    assert len(decision.reason) <= 140 and decision.reason.endswith("…")
    assert decision.review_on == w.today + timedelta(days=1)  # critical: 1 day
    assert decision.confidence == 1.0
    assert decision.due_on == w.today + timedelta(days=60)
    assert {"reason", "review_in_days", "confidence", "due_in_days"} <= set(decision.clamped_fields)
    month = await w.container.state_for("engine").list("clamps:")
    counts = next(iter(month.values()))
    assert isinstance(counts, dict)
    assert all(counts[name] == 1 for name in ("reason", "review_in_days", "confidence"))


async def test_a_stressed_plant_review_is_capped_at_three_days(engine_world: EngineWorld) -> None:
    w = engine_world
    pid = await w.new_plant(status=PlantStatus.stressed)
    w.advisor.reply = lambda s: proposal(s, review_in_days=10)
    decision = await w.engine.evaluate_now(pid)
    assert decision.review_on == w.today + timedelta(days=3)
    assert "review_in_days" in decision.clamped_fields


async def test_extra_tasks_and_question_are_limited(engine_world: EngineWorld) -> None:
    w = engine_world
    pid = await past_calibration(w)
    from plantnurse.domain.engine import ExtraTask

    task = ExtraTask(kind=TaskKind.rotate, due_in_days=1, note="Turn it")
    w.advisor.reply = lambda s: proposal(s, extra_tasks=(task,) * 5, question="q" * 300)
    decision = await w.engine.evaluate_now(pid)
    assert len(decision.extra_tasks) == 3
    assert decision.question is not None and len(decision.question) <= 200
    assert {"extra_tasks", "question"} <= set(decision.clamped_fields)


# -- supersession ------------------------------------------------------------------------------


async def test_a_late_result_for_a_plant_that_changed_is_history_and_requeues(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await past_calibration(w)

    async def during(_: object) -> None:
        await w.health.set_status(
            w.admin, pid, PlantStatus.stressed, reason="in flight", source=StatusSource.admin
        )

    w.advisor.during = during
    decision = await w.engine.evaluate_now(pid)
    assert decision.superseded_at is not None
    assert await w.store.current(pid, w.today) is None
    assert decision in await w.store.history(pid)
    assert pid in await w.engine.reeval.queued()
    assert await w.events("decision_stored") == []  # history only


# -- on demand and re-evaluation ---------------------------------------------------------------


async def test_a_plant_created_after_the_morning_run_is_decided_at_once(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    await three_plants(w)
    await w.jobs.run_morning(w.clock.now())
    w.clock.set(w.clock.now() + 9 * HOUR)  # 15:00 local
    created = w.clock.now()
    pid = await w.new_plant()
    await w.drain()
    decision = await w.store.current(pid, w.today)
    assert decision is not None
    assert decision.made_at - created < timedelta(minutes=1)


async def test_readings_collapse_into_two_runs(engine_world: EngineWorld) -> None:
    w = engine_world
    pid = await past_calibration(w)
    w.clock.set(w.clock.now() + 4 * HOUR)  # 10:00 local
    ten = w.clock.now()
    for minutes in (0, 5, 20):
        w.clock.set(ten + timedelta(minutes=minutes))
        await read_ago(w, pid, FD, ReadingLevel.dry, timedelta(0))
        await w.drain()
    assert [at for _, at in w.advisor.calls] == [ten]
    w.clock.set(ten + timedelta(minutes=30))
    await w.jobs.reevaluate(w.clock.now())
    assert [at for _, at in w.advisor.calls] == [ten, ten + 30 * MIN]
    w.clock.set(ten + timedelta(minutes=31))
    await w.jobs.reevaluate(w.clock.now())
    assert len(w.advisor.calls) == 2  # nothing queued any more


async def test_a_snooze_and_a_claim_cause_no_evaluation(
    engine_world: EngineWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = engine_world
    pid = await past_calibration(w)
    claimed = await w.occurrence(pid, TaskKind.water, w.today)
    snoozed = await w.occurrence(pid, TaskKind.check, w.today)
    await w.drain()
    calls = len(w.advisor.calls)

    async def limit(_: object) -> date:
        return w.today + timedelta(days=3)

    monkeypatch.setattr(w.engine, "snooze_limit", limit)
    await w.tasks.claim(w.helper, claimed)
    await w.tasks.snooze(w.admin, snoozed, w.today + timedelta(days=1))
    await w.drain()
    assert len(w.advisor.calls) == calls


# -- the engine writes only its own records ----------------------------------------------------


async def test_the_engine_creates_no_care_reading_or_occurrence(engine_world: EngineWorld) -> None:
    w = engine_world
    plants = await three_plants(w)
    before = (
        [len(await w.care.entries(p)) for p in plants],
        [len(await w.care.readings(p)) for p in plants],
        len(await w.tasks.open_all()),
    )
    w.advisor.reply = lambda s: proposal(s, action=DecisionAction.water)
    await w.jobs.run_morning(w.clock.now())
    await w.drain()
    after = (
        [len(await w.care.entries(p)) for p in plants],
        [len(await w.care.readings(p)) for p in plants],
        len(await w.tasks.open_all()),
    )
    assert after == before


# -- completion waits for the morning run -------------------------------------------------------


async def test_no_completion_before_the_morning_run_of_that_date(engine_world: EngineWorld) -> None:
    w = engine_world
    plants = await three_plants(w)
    await w.jobs.run_morning(w.clock.now())  # 06:00, day one
    assert len(await completed(w)) == 1
    w.clock.set(w.clock.now() + 18 * HOUR + 5 * MIN)  # 00:05 on day two
    day_two = w.today
    await read_ago(w, plants[0], FD, ReadingLevel.dry, MIN)
    await w.drain()  # a re-evaluation; every other plant carries a decision with a future review
    assert await w.store.all_covered(day_two)
    assert [e.local_date for e in await completed(w)] == [day_two - timedelta(days=1)]
    w.clock.set(w.clock.now() + 6 * HOUR)  # 06:00: the run starts
    await w.jobs.run_morning(w.clock.now())
    assert [e.local_date for e in await completed(w)][-1] == day_two
    assert len(await completed(w)) == 2


async def test_a_morning_run_with_no_active_plants_still_completes(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    await w.jobs.run_morning(w.clock.now())
    done = await completed(w)
    assert len(done) == 1 and done[0].plants == 0


# -- cleanup and attribution -------------------------------------------------------------------


async def test_purging_a_plant_removes_its_reevaluation_key(engine_world: EngineWorld) -> None:
    w = engine_world
    pid = await past_calibration(w)
    state = w.container.state_for("engine")
    await w.engine.reeval.queue(pid, w.clock.now())
    assert f"reeval:{int(pid)}" in await state.list("reeval:")
    await w.inventory.archive(w.admin, pid)
    await w.inventory.purge(w.admin, pid)
    await w.drain()
    assert f"reeval:{int(pid)}" not in await state.list("reeval:")


async def test_the_engine_calls_no_service_that_takes_an_actor(
    engine_world: EngineWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every mutating service method takes an actor; the engine's writes are its own tables."""
    w = engine_world
    plants = await three_plants(w)
    seen: list[str] = []

    def spy(owner: object, name: str, original: Any) -> None:
        async def wrapped(*args: Any, **kwargs: Any) -> Any:
            seen.append(f"{type(owner).__name__}.{name}")
            return await original(*args, **kwargs)

        monkeypatch.setattr(owner, name, wrapped)

    for service in (w.care, w.health, w.inventory, w.tasks):
        for name in dir(type(service)):
            method = getattr(service, name)
            if name.startswith("_") or not inspect.iscoroutinefunction(method):
                continue
            if "actor" in inspect.signature(method).parameters:
                spy(service, name, method)
    await w.jobs.run_morning(w.clock.now())
    await w.engine.evaluate_now(plants[0])
    await w.jobs.request(plants[1])
    await w.jobs.reevaluate(w.clock.now())
    await w.drain()
    assert seen == []

"""register(container): providers, jobs, and the optional sub-packages present or absent."""

from __future__ import annotations

from datetime import timedelta
from typing import cast

import pytest

import plantnurse.engine as engine_package
from plantnurse.container import Container, Daily, EveryTick, JobRunner, SettingRef
from plantnurse.domain import events as ev
from plantnurse.domain.engine import CareGuard, DecisionStore, Engine
from plantnurse.domain.enums import (
    CheckKind,
    DecisionAction,
    PlantStatus,
    ReadingLevel,
    ResolvedVia,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import CompletionInput
from plantnurse.engine.evaluation.jobs import EvaluationJobs
from plantnurse.events import emit
from tests.engine.conftest import EngineWorld, build_container, fake_importlib, proposal
from tests.engine.support import MIN, past_calibration, read_ago

SUBS = ("plantnurse.engine.care_windows", "plantnurse.engine.nudge_planning")


def test_discovery_names_both_optional_sub_packages() -> None:
    assert tuple(engine_package.SUBPACKAGES) == SUBS


async def test_register_provides_the_protocols_and_the_jobs(bare_world: EngineWorld) -> None:
    c = bare_world.container
    assert cast(object, c.get(Engine)) is cast(object, c.get(CareGuard))
    assert c.has(DecisionStore) and c.has(JobRunner)
    jobs = {j.name: j for j in c.jobs.list()}
    evaluate = jobs["engine.evaluate"]
    assert evaluate.schedule == Daily(SettingRef("evaluation_time"))
    assert evaluate.after == ("light.yesterday", "care.risks")
    assert isinstance(jobs["engine.reevaluate"].schedule, EveryTick)
    assert jobs["engine.reevaluate"].wake is not None


@pytest.mark.parametrize("present", [(), SUBS[:1], SUBS[1:], SUBS])
async def test_register_works_with_and_without_the_sub_packages(
    bare_world: EngineWorld, monkeypatch: pytest.MonkeyPatch, present: tuple[str, ...]
) -> None:
    w = bare_world
    registered: list[tuple[str, Container]] = []
    monkeypatch.setattr(engine_package, "importlib", fake_importlib(present, registered))
    container = build_container(w.settings, w.clock, w.db)
    with container.registering():
        engine_package.register(container)
    assert [name for name, _ in registered] == list(present)
    assert all(c is container for _, c in registered)
    assert container.has(Engine)


async def test_the_engine_without_t35_refuses_window_questions_plainly(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    pid = await past_calibration(w)
    occ = await w.occurrence(pid, TaskKind.rotate, w.today)
    with pytest.raises(LookupError):
        await w.engine.snooze_limit(occ)


# -- the input hash ----------------------------------------------------------------------------


async def test_the_input_hash_ignores_the_day_and_follows_the_facts(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    pid = await past_calibration(w)
    first = await w.engine.input_hash(pid)
    assert first == await w.engine.input_hash(pid)
    w.clock.set(w.clock.now() + timedelta(hours=2))
    assert await w.engine.input_hash(pid) == first  # time passing alone changes nothing
    await read_ago(w, pid, CheckKind.finger_depth, ReadingLevel.dry, MIN)
    assert await w.engine.input_hash(pid) != first
    state = await w.engine.evaluation_state(pid)
    assert state.guards.plant_id == pid


# -- a check done with a reading queues a re-evaluation ----------------------------------------


def spy_requests(monkeypatch: pytest.MonkeyPatch) -> list[PlantId]:
    asked: list[PlantId] = []

    async def request(self: EvaluationJobs, plant_id: PlantId) -> None:
        asked.append(plant_id)

    monkeypatch.setattr(EvaluationJobs, "request", request)
    return asked


async def test_a_check_completed_through_its_task_with_a_reading_queues_a_re_evaluation(
    engine_world: EngineWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = engine_world
    pid = await past_calibration(w, status=PlantStatus.critical)
    w.advisor.reply = lambda s: proposal(s, action=DecisionAction.check_first, due_in_days=0)
    await w.engine.evaluate_now(pid)
    await w.drain()
    (check,) = [o for o in await w.tasks.open_for_plant(pid) if o.kind is TaskKind.check]
    asked = spy_requests(monkeypatch)
    await w.tasks.complete(
        w.admin,
        check.id,
        (await w.inventory.plant(pid)).care_state_revision,
        CompletionInput(
            response=TaskResponse.reading,
            check_kind=CheckKind.finger_depth,
            level=ReadingLevel.moist,
        ),
        operation_id="reading-by-task",
    )
    await w.drain()
    assert pid in asked  # the reading_recorded event is not emitted on this path


async def test_a_resolution_with_a_care_entry_queues_a_re_evaluation(
    engine_world: EngineWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """QA round 3 item 7: a watering done through a task makes the morning decision stale."""
    w = engine_world
    pid = await past_calibration(w)
    occ = await w.occurrence(pid, TaskKind.water, w.today)
    await w.drain()
    asked = spy_requests(monkeypatch)
    async with w.db.transaction() as session:
        await emit(
            session,
            ev.OccurrenceResolvedEvent(
                occurred_at=w.clock.now(),
                occurrence_id=occ,
                plant_id=pid,
                kind=TaskKind.water,
                origin=TaskOrigin.ready_reading,
                state=TaskState.done,
                via=ResolvedVia.task,
                by=None,
                response=TaskResponse.watered,
                record_ref="care:1",
                closed_diagnosis_id=None,
                closed_symptom_ids=(),
                care_state_revision=0,
            ),
        )
    await w.drain()
    assert pid in asked


async def test_a_resolution_without_a_reading_queues_nothing_here(
    engine_world: EngineWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = engine_world
    pid = await past_calibration(w)
    occ = await w.occurrence(pid, TaskKind.rotate, w.today)
    await w.drain()  # the events of the set-up first
    asked = spy_requests(monkeypatch)
    for ref in (None, "growth:1"):
        async with w.db.transaction() as session:
            await emit(
                session,
                ev.OccurrenceResolvedEvent(
                    occurred_at=w.clock.now(),
                    occurrence_id=occ,
                    plant_id=pid,
                    kind=TaskKind.rotate,
                    origin=TaskOrigin.recurrence,
                    state=TaskState.done,
                    via=ResolvedVia.task,
                    by=None,
                    response=TaskResponse.done,
                    record_ref=ref,
                    closed_diagnosis_id=None,
                    closed_symptom_ids=(),
                    care_state_revision=0,
                ),
            )
    await w.drain()
    assert asked == []

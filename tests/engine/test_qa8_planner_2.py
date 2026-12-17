"""QA8 batch 2: a Stop racing chore creation, a Stop repeated after a failed withdraw, and an intake
question after an archive and restore (care-rules.md 7.11, engine.md 1 rule 13, services.md Inventory 7)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import ChoreCadence, TaskKind, TaskOrigin
from plantnurse.domain.services import NewOccurrence, Occurrence
from plantnurse.services.care_tasks.tasks import TasksService
from tests.engine.care_windows.conftest import occurrences_of, planner_of
from tests.engine.conftest import EngineWorld

CHORE = TaskKind.rotate


async def open_chores(w: EngineWorld, pid: Any) -> list[Occurrence]:
    return await occurrences_of(w, pid, CHORE, origin=TaskOrigin.recurrence)


async def test_a_stop_racing_the_chore_write_leaves_no_open_chore(
    engine_world: EngineWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = engine_world
    pid = await w.new_plant()  # no event delivered yet: the chore is not made
    planner = planner_of(w)
    plant = await w.inventory.plant(pid)
    real = TasksService.create
    raced: list[int] = []

    async def racing(self: TasksService, actor: Actor, new: NewOccurrence) -> Occurrence:
        if new.kind is CHORE and new.origin is TaskOrigin.recurrence and not raced:
            raced.append(1)  # a member taps Stop after the chore was decided, before it is written
            await w.engine.set_chore_cadence(w.admin, pid, CHORE, ChoreCadence.stopped)
        return await real(self, actor, new)

    monkeypatch.setattr(TasksService, "create", racing)
    await planner.ensure_chores(plant, w.today)
    assert raced, "the chore was never written: the test shows nothing"
    assert await open_chores(w, pid) == []
    await planner.ensure_chores(plant, w.today)  # and none is made while it stays stopped
    assert await open_chores(w, pid) == []


async def test_a_repeated_stop_withdraws_after_a_failed_first_try(
    engine_world: EngineWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = engine_world
    pid = await w.new_plant()
    await w.drain()
    assert await open_chores(w, pid)
    real = TasksService.supersede
    calls: list[int] = []

    async def flaky(self: TasksService, *args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("database error")
        return await real(self, *args, **kwargs)

    monkeypatch.setattr(TasksService, "supersede", flaky)
    with pytest.raises(RuntimeError):
        await w.engine.set_chore_cadence(w.admin, pid, CHORE, ChoreCadence.stopped)
    await w.engine.set_chore_cadence(w.admin, pid, CHORE, ChoreCadence.stopped)  # the retry
    await w.drain()
    assert await open_chores(w, pid) == []
    # a third Stop changes nothing and, being stopped already, does not start the resume path
    await w.engine.set_chore_cadence(w.admin, pid, CHORE, ChoreCadence.stopped)
    await w.drain()
    assert await open_chores(w, pid) == []


async def test_an_archive_cancelled_intake_question_comes_back_at_once_on_restore(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    await w.drain()
    (question,) = await occurrences_of(w, pid, TaskKind.intake_question)
    await w.inventory.archive(w.admin, pid)
    await w.drain()
    assert await occurrences_of(w, pid, TaskKind.intake_question) == []
    # same day: the same key would hand back the cancelled row
    await w.inventory.restore(w.admin, pid)
    await w.drain()
    (again,) = await occurrences_of(w, pid, TaskKind.intake_question)
    assert again.id != question.id and again.payload == question.payload
    w.clock.advance(timedelta(days=1))
    await w.inventory.archive(w.admin, pid)  # a later round trip: no gap is waited for either
    await w.drain()
    await w.inventory.restore(w.admin, pid)
    await w.drain()
    assert len(await occurrences_of(w, pid, TaskKind.intake_question)) == 1

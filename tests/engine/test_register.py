"""register(container): providers, jobs, and the optional sub-packages present or absent."""

from __future__ import annotations

import importlib.util
from datetime import timedelta
from types import SimpleNamespace
from typing import Any, cast

import pytest

import plantnurse.engine as engine_package
from plantnurse.container import Container, Daily, EveryTick, JobRunner, SettingRef
from plantnurse.domain.engine import CareGuard, DecisionStore, Engine
from plantnurse.domain.enums import CheckKind, ReadingLevel, TaskKind
from tests.engine.conftest import EngineWorld, build_container
from tests.engine.support import MIN, past_calibration, read_ago

SUBS = ("plantnurse.engine.care_windows", "plantnurse.engine.nudge_planning")


def test_the_optional_sub_packages_are_absent_in_this_task() -> None:
    assert tuple(engine_package.SUBPACKAGES) == SUBS
    assert all(importlib.util.find_spec(name) is None for name in SUBS)


async def test_register_provides_the_protocols_and_the_jobs(engine_world: EngineWorld) -> None:
    c = engine_world.container
    assert cast(object, c.get(Engine)) is cast(object, c.get(CareGuard))
    assert c.has(DecisionStore) and c.has(JobRunner)
    jobs = {j.name: j for j in c.jobs.list()}
    evaluate = jobs["engine.evaluate"]
    assert evaluate.schedule == Daily(SettingRef("evaluation_time"))
    assert evaluate.after == ("light.yesterday", "care.risks")
    assert isinstance(jobs["engine.reevaluate"].schedule, EveryTick)
    assert jobs["engine.reevaluate"].wake is not None


def _fake_importlib(present: tuple[str, ...], registered: list[tuple[str, Container]]) -> Any:
    def find_spec(name: str) -> object | None:
        return object() if name in present else importlib.util.find_spec(name)

    def import_module(name: str) -> object:
        return SimpleNamespace(register=lambda container: registered.append((name, container)))

    return SimpleNamespace(util=SimpleNamespace(find_spec=find_spec), import_module=import_module)


@pytest.mark.parametrize("present", [(), SUBS[:1], SUBS[1:], SUBS])
async def test_register_works_with_and_without_the_sub_packages(
    engine_world: EngineWorld, monkeypatch: pytest.MonkeyPatch, present: tuple[str, ...]
) -> None:
    w = engine_world
    registered: list[tuple[str, Container]] = []
    monkeypatch.setattr(engine_package, "importlib", _fake_importlib(present, registered))
    container = build_container(w.settings, w.clock, w.db)
    with container.registering():
        engine_package.register(container)
    assert [name for name, _ in registered] == list(present)
    assert all(c is container for _, c in registered)
    assert container.has(Engine)


async def test_the_engine_without_t35_refuses_window_questions_plainly(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await past_calibration(w)
    occ = await w.occurrence(pid, TaskKind.rotate, w.today)
    with pytest.raises(LookupError):
        await w.engine.snooze_limit(occ)


# -- the input hash ----------------------------------------------------------------------------


async def test_the_input_hash_ignores_the_day_and_follows_the_facts(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await past_calibration(w)
    first = await w.engine.input_hash(pid)
    assert first == await w.engine.input_hash(pid)
    w.clock.set(w.clock.now() + timedelta(hours=2))
    assert await w.engine.input_hash(pid) == first  # time passing alone changes nothing
    await read_ago(w, pid, CheckKind.finger_depth, ReadingLevel.dry, MIN)
    assert await w.engine.input_hash(pid) != first
    state = await w.engine.evaluation_state(pid)
    assert state.guards.plant_id == pid

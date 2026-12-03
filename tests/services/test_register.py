"""register(container) on a real Container: protocols, startup step, clean-up job, T14 discovery."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
import types
from collections.abc import Callable
from datetime import time
from typing import Any

import pytest
from aiogram import Bot, Dispatcher
from fastapi import FastAPI

from plantnurse.container import Container, Daily, Heartbeats, JobRegistry
from plantnurse.domain.services import Household, Inventory, MessageMap, Photos, Users
from plantnurse.events import EventBus
from plantnurse.services import CARE_TASKS, register
from plantnurse.services.common.constants import PHOTO_CLEANUP_AT
from plantnurse.services.common.hooks import LifecycleHooks
from tests.services.conftest import World

PROVIDED = (Users, Household, Inventory, Photos, MessageMap, LifecycleHooks)


def real_container(world: World) -> Container:
    return Container(
        settings=world.settings,
        clock=world.clock,
        db=world.db,
        events=EventBus(world.db, world.clock),
        jobs=JobRegistry(),
        heartbeats=Heartbeats(world.clock, offline=True),
        bot=Bot(token=world.settings.telegram_bot_token.get_secret_value()),
        dispatcher=Dispatcher(),
        web=FastAPI(),
        ai_client=None,
    )


def register_into(container: Container) -> None:
    with container.registering():
        register(container)


def hide_care_tasks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the sub-module look absent whatever else is installed."""
    real: Callable[..., Any] = importlib.util.find_spec

    def find_spec(name: str, package: str | None = None) -> Any:
        return None if name == CARE_TASKS else real(name, package)

    monkeypatch.setattr(importlib.util, "find_spec", find_spec)
    monkeypatch.delitem(sys.modules, CARE_TASKS, raising=False)


async def test_register_provides_the_t10_protocols_and_the_hooks(
    bare_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    hide_care_tasks(monkeypatch)  # without services.care_tasks it still registers
    c = real_container(bare_world)
    register_into(c)
    for protocol in PROVIDED:
        assert c.has(protocol)
    job = c.jobs.get("services.photo_cleanup")
    assert job.schedule == Daily(PHOTO_CLEANUP_AT) and time(4, 30) == PHOTO_CLEANUP_AT
    assert [j.name for j in c.jobs.list()] == ["services.photo_cleanup"]


async def test_startup_creates_the_household_row_and_the_configured_admin(
    bare_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    hide_care_tasks(monkeypatch)
    c = real_container(bare_world)
    register_into(c)
    (startup,) = c.startup_hooks
    await startup()
    await startup()  # a restart changes nothing
    users = c.get(Users)
    admin = await users.admin()
    assert admin.telegram_user_id == bare_world.settings.admin_user_id
    assert len(await users.members()) == 1
    assert (await c.get(Household).settings()).care_round_time == time(8, 0)


async def test_the_cleanup_job_runs_the_photo_cleanup(
    bare_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    hide_care_tasks(monkeypatch)
    c = real_container(bare_world)
    register_into(c)
    await c.jobs.get("services.photo_cleanup").fn(bare_world.clock.now())  # nothing to remove


async def test_register_calls_care_tasks_when_it_exists(
    bare_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    registered: list[Container] = []
    module = types.ModuleType(CARE_TASKS)
    module.register = registered.append  # type: ignore[attr-defined]
    module.__spec__ = importlib.machinery.ModuleSpec(CARE_TASKS, None)
    monkeypatch.setitem(sys.modules, CARE_TASKS, module)
    c = real_container(bare_world)
    register_into(c)
    assert registered == [c]
    for protocol in PROVIDED:  # all there before T14's half runs, so it can look them up
        assert c.has(protocol)

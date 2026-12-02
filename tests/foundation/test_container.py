from __future__ import annotations

from collections.abc import Callable
from datetime import time
from typing import Protocol

import pytest
from aiogram.fsm.storage.memory import MemoryStorage

from plantnurse.app import PackageError, build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import (
    Daily,
    EveryTick,
    Interval,
    JobRegistry,
    Monthly,
    SettingRef,
    Weekly,
)

from . import pkg_a, pkg_b


class Greeter(Protocol):
    def hello(self) -> str: ...


class English:
    def hello(self) -> str:
        return "hello"


class French:
    def hello(self) -> str:
        return "bonjour"


def test_provide_get_has_and_replace(settings: Settings, clock: ManualClock) -> None:
    c = build_app(settings, clock, None, None, packages=[]).container
    assert not c.has(Greeter)
    with pytest.raises(LookupError, match="Greeter"):
        c.get(Greeter)
    c.provide(Greeter, English())
    assert c.get(Greeter).hello() == "hello"
    with pytest.raises(ValueError, match="Greeter"):
        c.provide(Greeter, French())
    c.provide(Greeter, French(), replace=True)
    assert c.get(Greeter).hello() == "bonjour"
    assert c.has(Greeter)


def test_packages_register_in_list_order_and_overrides_apply(
    settings: Settings, clock: ManualClock
) -> None:
    order: list[str] = []
    pkg_a.CALLS, pkg_b.CALLS = order, order
    app = build_app(
        settings,
        clock,
        None,
        None,
        packages=["tests.foundation.pkg_b", "tests.foundation.pkg_a"],
        overrides={Greeter: English()},
    )
    assert order == ["b", "a"]
    assert app.container.get(Greeter).hello() == "hello"
    assert app.container.dispatcher.storage is pkg_b.STORAGE


def test_failing_packages_fail_startup_naming_them(settings: Settings, clock: ManualClock) -> None:
    with pytest.raises(PackageError, match=r"tests\.foundation\.pkg_noreg"):
        build_app(settings, clock, None, None, packages=["tests.foundation.pkg_noreg"])
    with pytest.raises(PackageError, match=r"tests\.foundation\.nothing_here"):
        build_app(settings, clock, None, None, packages=["tests.foundation.nothing_here"])


def test_fsm_storage_only_while_registering(settings: Settings, clock: ManualClock) -> None:
    c = build_app(settings, clock, None, None, packages=[]).container
    with pytest.raises(RuntimeError):
        c.set_fsm_storage(MemoryStorage())
    with c.registering():
        c.set_fsm_storage(MemoryStorage())


async def noop(now: object) -> None:
    raise AssertionError("the registry never runs jobs")


def test_job_registry_stores_and_lists_without_running() -> None:
    jobs = JobRegistry()
    jobs.add("a.one", Daily(time(3, 30)), (), noop)
    jobs.add("b.two", Weekly(1, SettingRef("care_round_time")), ["a.one"], noop)
    jobs.add("c.three", Monthly(31, time(6, 30)), ("a.one", "b.two"), noop)
    jobs.add("d.four", Interval(600), [], noop)
    jobs.add("e.five", EveryTick(), [], noop, wake=None)
    listed = jobs.list()
    assert [j.name for j in listed] == ["a.one", "b.two", "c.three", "d.four", "e.five"]
    assert listed[1].schedule == Weekly(1, SettingRef("care_round_time"))
    assert listed[1].after == ("a.one",)
    assert jobs.get("c.three").after == ("a.one", "b.two")
    with pytest.raises(ValueError, match=r"a\.one"):
        jobs.add("a.one", EveryTick(), (), noop)
    with pytest.raises(LookupError, match="zzz"):
        jobs.get("zzz")


def test_build_app_registers_the_foundation_backup_job(
    make_settings: Callable[..., Settings], clock: ManualClock
) -> None:
    app = build_app(make_settings(), clock, None, None, packages=[])
    job = app.container.jobs.get("foundation.backup")
    assert job.schedule == Daily(time(3, 30)) and job.after == ()


async def test_offline_session_refuses_every_request(
    settings: Settings, clock: ManualClock
) -> None:
    app = build_app(settings, clock, None, None, packages=[])
    with pytest.raises(RuntimeError, match="offline"):
        await app.container.bot.get_me()
    await app.container.db.close()

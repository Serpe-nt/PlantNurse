from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramConflictError
from aiogram.methods import GetMe, GetUpdates, TelegramMethod
from aiogram.methods.base import TelegramType
from aiogram.types import User

from plantnurse import app as app_module
from plantnurse.app import CONFLICT_MESSAGE, App, Loop, build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import JobRunner
from plantnurse.events import Event, emit

from .conftest import START


class SlowPing(Event):
    event_type = "test_app_slow_ping"


@pytest.fixture
async def app(settings: Settings, clock: ManualClock) -> AsyncIterator[App]:
    built = build_app(settings, clock, None, None, packages=[])
    await built.prepare()
    yield built
    await built.stop()


async def until(condition: Callable[[], bool], timeout: float = 5.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not condition():
        assert asyncio.get_running_loop().time() < deadline, "condition not reached"
        await asyncio.sleep(0.01)


def client(app: App) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app.asgi), base_url="http://t")


def backups(settings: Settings, reason: str = "nightly") -> list[str]:
    if not settings.backups_dir.is_dir():
        return []
    return sorted(p.name for p in settings.backups_dir.iterdir() if p.name.endswith(reason))


# -- tick and jobs ----------------------------------------------------------------------------


class RecordingRunner:
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[datetime] = []
        self.fail = fail

    async def run_due(self, now: datetime) -> None:
        self.calls.append(now)
        if self.fail:
            raise RuntimeError("boom")

    async def next_due(self, now: datetime) -> datetime | None:
        return None

    async def run_now(self, name: str, now: datetime) -> Any:
        raise NotImplementedError


async def test_a_provided_runner_is_called_on_every_tick_and_a_failure_is_survived(
    app: App, clock: ManualClock, caplog: pytest.LogCaptureFixture
) -> None:
    runner = RecordingRunner(fail=True)
    app.container.provide(JobRunner, runner)
    await app.tick()
    clock.advance(timedelta(seconds=30))
    await app.tick()
    assert runner.calls == [START, START + timedelta(seconds=30)]
    assert app.container.heartbeats.snapshot().scheduler_at == START + timedelta(seconds=30)
    assert "job runner failed" in caplog.text
    assert not backups(app.container.settings)  # the minimal runner is not used


async def test_a_blocked_handler_stalls_neither_jobs_nor_the_heartbeat_and_close_ends_the_drain(
    app: App, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app_module, "DRAIN_FOREGROUND_BUDGET_S", 0.05)
    started: list[int] = []

    async def blocked(event: SlowPing) -> None:
        started.append(1)
        await asyncio.Event().wait()

    app.container.events.subscribe(SlowPing, "t.blocked", blocked)
    runner = RecordingRunner()
    app.container.provide(JobRunner, runner)
    drains = 0
    real_drain = app.container.events.drain

    async def counting_drain(now: datetime | None = None) -> None:
        nonlocal drains
        drains += 1
        await real_drain(now)

    monkeypatch.setattr(app.container.events, "drain", counting_drain)
    async with app.container.db.transaction() as session:
        await emit(session, SlowPing(occurred_at=clock.now()))

    await asyncio.wait_for(app.tick(), timeout=5)
    assert runner.calls == [START]  # the jobs ran in the tick that met the blocked handler
    assert app.container.heartbeats.snapshot().scheduler_at == START
    clock.advance(timedelta(seconds=30))
    await asyncio.wait_for(app.tick(), timeout=5)
    assert (drains, started) == (1, [1])  # no second drain while the first runs
    assert runner.calls == [START, START + timedelta(seconds=30)]
    assert app.container.heartbeats.snapshot().scheduler_at == START + timedelta(seconds=30)

    await app.stop()
    assert not [t for t in asyncio.all_tasks() if t.get_name() == "plantnurse-drain"]


async def test_scheduler_loop_ticks_until_stopped(app: App, clock: ManualClock) -> None:
    runner = RecordingRunner()
    app.container.provide(JobRunner, runner)
    await app.start(polling=False, web=False)
    await until(lambda: len(runner.calls) == 1)
    clock.advance(timedelta(seconds=30))
    await until(lambda: len(runner.calls) == 2)
    await app.stop()


# -- the nightly backup -----------------------------------------------------------------------


async def test_two_ticks_on_one_local_date_write_one_backup(app: App, clock: ManualClock) -> None:
    settings = app.container.settings
    await app.tick()
    await app.tick()
    assert backups(settings) == ["20261202T120000Z-nightly"]
    clock.advance(timedelta(minutes=5))
    await app.tick()
    assert len(backups(settings)) == 1
    clock.set(datetime(2026, 12, 3, 12, 0, tzinfo=UTC))
    await app.tick()
    assert len(backups(settings)) == 2
    async with app.container.db.session() as session:
        stored = await app.container.state_for("foundation").get(session, "backup_last_date")
    assert stored == {"local_date": "2026-12-03"}


async def test_nightly_backup_waits_for_its_local_time(
    make_settings: Callable[..., Settings], clock: ManualClock
) -> None:
    settings = make_settings(default_time_zone="America/New_York")
    clock.set(datetime(2026, 12, 2, 6, 0, tzinfo=UTC))  # 01:00 local
    built = build_app(settings, clock, None, None, packages=[])
    await built.prepare()
    await built.tick()
    assert backups(settings) == []
    clock.set(datetime(2026, 12, 2, 8, 45, tzinfo=UTC))  # 03:45 local, the previous local date
    await built.tick()
    assert len(backups(settings)) == 1
    clock.set(datetime(2026, 12, 3, 2, 0, tzinfo=UTC))  # 21:00 local on the same local date
    await built.tick()
    assert len(backups(settings)) == 1
    await built.stop()


async def test_the_nightly_backup_prunes_old_copies(app: App, clock: ManualClock) -> None:
    settings = app.container.settings
    for name in ("20261117T120000Z-nightly", "20261119T120000Z-nightly"):  # 15 and 13 days old
        (settings.backups_dir / name).mkdir(parents=True)
    await app.tick()
    assert backups(settings) == ["20261119T120000Z-nightly", "20261202T120000Z-nightly"]


async def test_a_failing_backup_is_logged_and_retried_next_tick(
    app: App, clock: ManualClock, caplog: pytest.LogCaptureFixture
) -> None:
    settings = app.container.settings
    settings.backups_dir.write_text("blocked")
    await app.tick()
    assert "job failed" in caplog.text
    settings.backups_dir.unlink()
    await app.tick()
    assert len(backups(settings)) == 1


# -- health ----------------------------------------------------------------------------------


async def test_health_ok_with_fresh_heartbeats(app: App, clock: ManualClock) -> None:
    app.container.heartbeats.record_polling(clock.now() - timedelta(seconds=12))
    app.container.heartbeats.record_scheduler(clock.now() - timedelta(seconds=3))
    async with client(app) as http:
        response = await http.get("/healthz")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "status": "ok",
        "checks": {
            "polling": {"state": "ok", "age_s": 12.0},
            "scheduler": {"state": "ok", "age_s": 3.0},
            "database": {"state": "ok"},
        },
    }


async def test_health_starting_then_stale(app: App, clock: ManualClock) -> None:
    async with client(app) as http:
        fresh = await http.get("/healthz")
        assert fresh.status_code == 200
        assert fresh.json()["checks"]["polling"] == {"state": "starting", "age_s": None}
        clock.advance(timedelta(seconds=121))
        late = await http.get("/healthz")
    assert late.status_code == 503
    checks = late.json()["checks"]
    assert checks["polling"]["state"] == "stale" and checks["scheduler"]["state"] == "stale"


async def test_health_names_a_stale_scheduler(app: App, clock: ManualClock) -> None:
    app.container.heartbeats.record_scheduler(clock.now())
    app.container.heartbeats.record_polling(clock.now())
    clock.advance(timedelta(seconds=120))
    app.container.heartbeats.record_polling(clock.now())
    clock.advance(timedelta(seconds=1))  # scheduler is 121 s old, polling 1 s
    async with client(app) as http:
        response = await http.get("/healthz")
    body = response.json()
    assert response.status_code == 503 and body["status"] == "fail"
    assert body["checks"]["scheduler"] == {"state": "stale", "age_s": 121.0}
    assert body["checks"]["polling"]["state"] == "ok"


async def test_health_names_stale_polling(app: App, clock: ManualClock) -> None:
    app.container.heartbeats.record_polling(clock.now())
    clock.advance(timedelta(seconds=121))
    app.container.heartbeats.record_scheduler(clock.now())
    async with client(app) as http:
        response = await http.get("/healthz")
    body = response.json()
    assert response.status_code == 503
    assert body["checks"]["polling"]["state"] == "stale"
    assert body["checks"]["scheduler"]["state"] == "ok"


async def test_health_names_a_closed_database(app: App, clock: ManualClock) -> None:
    app.container.heartbeats.record_polling(clock.now())
    app.container.heartbeats.record_scheduler(clock.now())
    await app.container.db.close()
    async with client(app) as http:
        response = await http.get("/healthz")
    assert response.status_code == 503
    assert response.json()["checks"]["database"] == {"state": "error"}


async def test_health_body_holds_no_configuration(app: App) -> None:
    async with client(app) as http:
        text = (await http.get("/healthz")).text
    settings = app.container.settings
    for secret in (
        *settings.secret_values(),
        str(settings.data_dir),
        settings.telegram_bot_username,
    ):
        assert secret not in text


# -- offline mode -------------------------------------------------------------------------------


async def test_offline_never_polls_and_health_says_offline(
    make_settings: Callable[..., Settings], clock: ManualClock
) -> None:
    built = build_app(make_settings(telegram_offline=True), clock, None, None, packages=[])
    await built.start(web=False)
    assert set(built._tasks) == {"scheduler"}
    built.container.heartbeats.record_scheduler(clock.now())
    async with client(built) as http:
        response = await http.get("/healthz")
    assert response.status_code == 200
    assert response.json()["checks"]["polling"]["state"] == "offline"
    clock.advance(timedelta(hours=1))
    built.container.heartbeats.record_scheduler(clock.now())
    async with client(built) as http:
        assert (await http.get("/healthz")).status_code == 200
    await built.stop()


# -- the dev fault hook ----------------------------------------------------------------------


async def test_fault_hook_ends_the_named_loop(
    make_settings: Callable[..., Settings], clock: ManualClock
) -> None:
    built = build_app(make_settings(env="dev"), clock, None, None, packages=[])
    ended = asyncio.Event()

    async def run() -> None:
        await ended.wait()

    async def stop() -> None:
        ended.set()

    built.loops["scheduler"] = Loop("scheduler", run, stop)
    await built.start(polling=False, web=False)
    async with client(built) as http:
        assert (await http.post("/__dev/fault/nope")).status_code == 404
        response = await http.post("/__dev/fault/scheduler")
        assert (response.status_code, response.json()) == (202, {"ending": "scheduler"})
    assert await asyncio.wait_for(built.wait(), 5) == 1
    assert built.ended == ["scheduler"]
    await built.stop()


@pytest.mark.parametrize(
    "header", ["X-Forwarded-For", "X-Real-IP", "Forwarded", "CF-Connecting-IP"]
)
async def test_fault_hook_refuses_forwarded_requests(
    make_settings: Callable[..., Settings], clock: ManualClock, header: str
) -> None:
    built = build_app(make_settings(env="dev"), clock, None, None, packages=[])
    async with client(built) as http:
        assert (await http.post("/__dev/fault/web", headers={header: "1.2.3.4"})).status_code == 403
    await built.container.db.close()


async def test_fault_hook_refuses_non_loopback_peers(
    make_settings: Callable[..., Settings], clock: ManualClock
) -> None:
    built = build_app(make_settings(env="dev"), clock, None, None, packages=[])
    transport = httpx.ASGITransport(app=built.asgi, client=("203.0.113.9", 4000))
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
        assert (await http.post("/__dev/fault/web")).status_code == 403
    await built.container.db.close()


@pytest.mark.parametrize("env", ["test", "production"])
async def test_fault_hook_is_absent_outside_dev(
    make_settings: Callable[..., Settings], clock: ManualClock, env: str
) -> None:
    built = build_app(make_settings(env=env), clock, None, None, packages=[])
    async with client(built) as http:
        assert (await http.post("/__dev/fault/scheduler")).status_code == 404
    await built.container.db.close()


# -- polling ------------------------------------------------------------------------------------


class StubSession(BaseSession):
    """A transport that answers getMe and getUpdates, or raises a 409 on getUpdates."""

    def __init__(self, conflict: bool = False) -> None:
        super().__init__()
        self.conflict = conflict
        self.updates_calls = 0

    async def close(self) -> None:
        return None

    async def make_request(
        self, bot: Bot, method: TelegramMethod[TelegramType], timeout: int | None = None
    ) -> TelegramType:
        if isinstance(method, GetMe):
            return User(id=1, is_bot=True, first_name="b", username="b")  # type: ignore[return-value]
        if isinstance(method, GetUpdates):
            self.updates_calls += 1
            if self.conflict:
                raise TelegramConflictError(method=method, message="Conflict: terminated")
            await asyncio.sleep(0.01)
            return []  # type: ignore[return-value]
        return True  # type: ignore[return-value]

    async def stream_content(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError
        yield b""


async def test_polling_records_a_heartbeat_after_each_getupdates(
    settings: Settings, clock: ManualClock
) -> None:
    stub = StubSession()
    built = build_app(settings, clock, stub, None, packages=[])
    await built.start(scheduler=False, web=False)
    await until(lambda: built.container.heartbeats.snapshot().polling_at is not None)
    assert built.container.heartbeats.snapshot().polling_at == START
    await built.stop()
    assert built.ended == []


async def test_a_409_on_getupdates_is_fatal_and_logged(
    settings: Settings, clock: ManualClock, caplog: pytest.LogCaptureFixture
) -> None:
    stub = StubSession(conflict=True)
    built = build_app(settings, clock, stub, None, packages=[])
    caplog.set_level(logging.ERROR)
    await built.start(scheduler=False, web=False)
    assert await asyncio.wait_for(built.wait(), 10) == 1
    assert built.ended == ["polling"]
    assert stub.updates_calls == 1  # not retried
    assert CONFLICT_MESSAGE in caplog.text
    await built.stop()


def test_scripts_may_build_an_app_on_a_directory_twice(
    settings: Settings, clock: ManualClock, tmp_path: Path
) -> None:
    first = build_app(settings, clock, None, None, packages=[])
    second = build_app(settings, clock, None, None, packages=[])
    assert first.container is not second.container

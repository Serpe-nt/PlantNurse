"""build_app and App: composition, loops, the scheduler tick and the dev fault hook (app.md)."""

from __future__ import annotations

import asyncio
import importlib
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, time
from typing import Any
from zoneinfo import ZoneInfo

import uvicorn
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.client.session.middlewares.base import BaseRequestMiddleware, NextRequestMiddlewareType
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramConflictError
from aiogram.methods import GetUpdates, TelegramMethod
from aiogram.methods.base import Response, TelegramType
from fastapi import FastAPI, HTTPException, Request

from plantnurse.clock import Clock, ManualClock
from plantnurse.config import DEFAULTS, Settings
from plantnurse.container import (
    Container,
    Daily,
    Database,
    Heartbeats,
    JobRegistry,
    JobRunner,
)
from plantnurse.db.backup import create_backup
from plantnurse.db.migrate import upgrade_to_head
from plantnurse.events import EventBus
from plantnurse.health import install_health

logger = logging.getLogger(__name__)

# The ordered package list (app.md section 2). The Chief adds a package when it is merged.
PACKAGES: list[str] = [
    "plantnurse.services",
    "plantnurse.engine",
    "plantnurse.care",
    "plantnurse.weather",
    "plantnurse.render",
    "plantnurse.art",
    "plantnurse.ai",
    "plantnurse.bot",
    "plantnurse.web",
]

LOOP_NAMES = ("polling", "scheduler", "web")  # also the shutdown order
BACKUP_AT = time(3, 30)  # foundation.backup runs Daily at this household-local time
CONFLICT_MESSAGE = "polling conflict: another process is using this bot token"
STOP_TIMEOUT_S = 10.0
# The tick waits this long for the outbox drain; a slower drain goes on in the background (None: no limit).
DRAIN_FOREGROUND_BUDGET_S: float | None = 20.0
LOOPBACK = frozenset({"127.0.0.1", "::1"})
FORWARDED_HEADERS = ("x-forwarded-for", "x-real-ip", "forwarded", "cf-connecting-ip")


class PackageError(RuntimeError):
    """A listed package could not be imported or has no register()."""


class PollingConflict(BaseException):
    """HTTP 409 on getUpdates: another process polls with this token. Fatal."""


class OfflineSession(BaseSession):
    """The session of a bot with no transport: every Telegram request raises RuntimeError."""

    async def close(self) -> None:
        return None

    async def make_request(
        self, bot: Bot, method: TelegramMethod[TelegramType], timeout: int | None = None
    ) -> TelegramType:
        raise RuntimeError("Telegram is offline: no transport was given")

    async def stream_content(
        self,
        url: str,
        headers: dict[str, Any] | None = None,
        timeout: int = 30,
        chunk_size: int = 65536,
        raise_for_status: bool = True,
    ) -> AsyncGenerator[bytes]:
        raise RuntimeError("Telegram is offline: no transport was given")
        yield b""  # pragma: no cover


class PollingMiddleware(BaseRequestMiddleware):
    """Heartbeat after each successful getUpdates; a 409 ends polling for good."""

    def __init__(self, heartbeats: Heartbeats, clock: Clock) -> None:
        self._heartbeats = heartbeats
        self._clock = clock

    async def __call__(
        self,
        make_request: NextRequestMiddlewareType[TelegramType],
        bot: Bot,
        method: TelegramMethod[TelegramType],
    ) -> Response[TelegramType]:
        try:
            response = await make_request(bot, method)
        except TelegramConflictError:
            if isinstance(method, GetUpdates):
                raise PollingConflict from None
            raise
        if isinstance(method, GetUpdates):
            self._heartbeats.record_polling(self._clock.now())
        return response


@dataclass
class Loop:
    """One of the three long-running loops. `run` returns when the loop ends; `stop` asks it to."""

    name: str
    run: Callable[[], Awaitable[None]]
    stop: Callable[[], Awaitable[None]]


class MinimalJobRunner:
    """Used until the engine provides a JobRunner: runs only foundation.backup, once per local date
    (from BACKUP_AT), keeping the date of its last run in package_state."""

    def __init__(self, container: Container) -> None:
        self._c = container

    async def _zone(self) -> ZoneInfo:
        try:
            services = importlib.import_module("plantnurse.domain.services")
        except ModuleNotFoundError:
            services = None
        household = getattr(services, "Household", None)
        if household is not None and self._c.has(household):
            zone = await self._c.get(household).time_zone()
            return zone if isinstance(zone, ZoneInfo) else ZoneInfo(str(zone))
        return ZoneInfo(self._c.settings.default_time_zone)

    async def run_due(self, now: datetime) -> None:
        local = now.astimezone(await self._zone())
        if local.time() < BACKUP_AT:
            return
        today = local.date().isoformat()
        handle = self._c.state_for("foundation")
        async with self._c.db.session() as session:
            last = await handle.get(session, "backup_last_date")
        if isinstance(last, dict) and last.get("local_date") == today:
            return
        try:
            await self._c.jobs.get("foundation.backup").fn(now)
        except Exception as exc:
            logger.error(
                "job failed", extra={"job": "foundation.backup", "error_type": type(exc).__name__}
            )
            return
        async with self._c.db.transaction() as session:
            await handle.set(session, "backup_last_date", {"local_date": today})


class App:
    container: Container
    asgi: FastAPI

    def __init__(self, container: Container) -> None:
        self.container = container
        self.asgi = container.web
        self.loops: dict[str, Loop] = {
            "polling": Loop("polling", self._run_polling, self._stop_polling),
            "scheduler": Loop("scheduler", self._run_scheduler, self._stop_scheduler),
            "web": Loop("web", self._run_web, self._stop_web),
        }
        self.ended: list[str] = []  # loops that ended on their own, in order
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._background: set[asyncio.Task[None]] = set()
        self._drain_task: asyncio.Task[None] | None = None
        self._scheduler_stop = asyncio.Event()
        self._server: uvicorn.Server | None = None
        self._prepared = False
        self._stopping = False
        self._stopped = False

    # -- lifecycle ----------------------------------------------------------------------------

    async def prepare(self) -> None:
        """Migrate (with the pre-migration backup), run startup hooks, replay the outbox."""
        c = self.container
        c.settings.data_dir.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(upgrade_to_head, c.settings, c.clock)
        await c.events.record_subscribers()  # before a startup hook can emit
        for hook in c.startup_hooks:
            await hook()
        await c.events.replay()
        self._prepared = True

    async def start(
        self, *, polling: bool = True, scheduler: bool = True, web: bool = True
    ) -> None:
        if not self._prepared:
            await self.prepare()
        c = self.container
        polling = polling and not c.settings.telegram_offline
        c.heartbeats.set_offline(not polling)
        c.events.enable_wake(True)
        for name, wanted in (("polling", polling), ("scheduler", scheduler), ("web", web)):
            if wanted:
                task = asyncio.create_task(self._run_loop(name), name=f"plantnurse-{name}")
                task.add_done_callback(lambda t, n=name: self._loop_done(n, t))  # type: ignore[misc]
                self._tasks[name] = task

    async def _run_loop(self, name: str) -> None:
        await self.loops[name].run()

    def _loop_done(self, name: str, task: asyncio.Task[None]) -> None:
        if self._stopping:
            return
        self.ended.append(name)
        error = None if task.cancelled() else task.exception()
        logger.error(
            "loop ended",
            extra={"loop": name, "error_type": type(error).__name__ if error else None},
        )

    async def wait(self) -> int:
        """Returns (1, the supervisor's exit code) when any started loop ends."""
        if self._tasks:
            await asyncio.wait(list(self._tasks.values()), return_when=asyncio.FIRST_COMPLETED)
        return 1

    async def stop(self) -> None:
        """The one shutdown path: polling, scheduler, web, then hooks and the database."""
        if self._stopped:
            return
        self._stopped = self._stopping = True
        c = self.container
        for name in LOOP_NAMES:
            task = self._tasks.get(name)
            if task is None:
                continue
            try:
                await self.loops[name].stop()
            except Exception as exc:
                logger.error(
                    "loop stop failed", extra={"loop": name, "error_type": type(exc).__name__}
                )
            _, pending = await asyncio.wait({task}, timeout=STOP_TIMEOUT_S)
            if pending:
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if self._drain_task is not None:
            self._drain_task.cancel()
            await asyncio.gather(self._drain_task, return_exceptions=True)
        for hook in reversed(c.shutdown_hooks):
            try:
                await hook()
            except Exception as exc:
                logger.error("shutdown hook failed", extra={"error_type": type(exc).__name__})
        await c.events.close()
        try:
            await c.bot.session.close()
        except Exception as exc:
            logger.error("bot session close failed", extra={"error_type": type(exc).__name__})
        await c.db.close()

    async def _stop_loop(self, name: str) -> None:
        await self.loops[name].stop()

    def end_loop(self, name: str) -> None:
        """Ask one loop to end (the dev fault hook); the supervisor then exits 1."""
        task = asyncio.get_running_loop().create_task(self._stop_loop(name))
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    # -- scheduler ----------------------------------------------------------------------------

    async def tick(self, now: datetime | None = None) -> None:
        """One scheduler tick: heartbeat, outbox dispatch, due jobs. Never raises."""
        c = self.container
        now = now if now is not None else c.clock.now()
        c.heartbeats.record_scheduler(now)
        if self._drain_task is None or self._drain_task.done():
            self._drain_task = asyncio.create_task(self._drain(now), name="plantnurse-drain")
            await asyncio.wait({self._drain_task}, timeout=DRAIN_FOREGROUND_BUDGET_S)
        try:
            runner: JobRunner | MinimalJobRunner = (
                c.get(JobRunner) if c.has(JobRunner) else MinimalJobRunner(c)
            )
            await runner.run_due(now)
        except Exception as exc:
            logger.error("job runner failed", extra={"error_type": type(exc).__name__})

    async def _drain(self, now: datetime) -> None:
        try:
            await self.container.events.drain(now)
        except Exception as exc:
            logger.error("outbox dispatch failed", extra={"error_type": type(exc).__name__})

    async def drain_events(self) -> None:
        await self.container.events.drain()

    async def _run_scheduler(self) -> None:
        stop = self._scheduler_stop
        while not stop.is_set():
            await self.tick()
            sleeper = asyncio.ensure_future(self.container.clock.sleep(DEFAULTS.tick_seconds))
            stopper = asyncio.ensure_future(stop.wait())
            _, pending = await asyncio.wait({sleeper, stopper}, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    async def _stop_scheduler(self) -> None:
        self._scheduler_stop.set()

    # -- polling ------------------------------------------------------------------------------

    async def _run_polling(self) -> None:
        c = self.container
        try:
            await c.dispatcher.start_polling(
                c.bot,
                handle_signals=False,
                close_bot_session=False,
                allowed_updates=c.dispatcher.resolve_used_update_types(),
            )
        except PollingConflict:
            logger.error(CONFLICT_MESSAGE)

    async def _stop_polling(self) -> None:
        with suppress(RuntimeError):  # polling is not running: it ended, or never started
            await self.container.dispatcher.stop_polling()

    # -- web ----------------------------------------------------------------------------------

    async def _run_web(self) -> None:
        s = self.container.settings
        config = uvicorn.Config(
            self.container.web,
            host=s.web_host,
            port=s.web_port,
            log_config=None,  # our logging setup stays in charge
            proxy_headers=False,
            access_log=True,
        )
        self._server = _Server(config)
        try:
            await self._server.serve()
        except SystemExit:
            logger.error("web server failed to start")  # uvicorn exits the process on a bind error

    async def _stop_web(self) -> None:
        if self._server is not None:
            self._server.should_exit = True


class _Server(uvicorn.Server):
    """uvicorn without its own signal handlers: the supervisor owns SIGTERM and SIGINT."""

    @contextmanager
    def capture_signals(self):  # type: ignore[no-untyped-def]
        yield


def _install_fault_hook(app: App) -> None:
    async def fault(loop: str, request: Request) -> dict[str, str]:
        if loop not in LOOP_NAMES:
            raise HTTPException(status_code=404)
        peer = request.client.host if request.client else None
        if peer not in LOOPBACK or any(h in request.headers for h in FORWARDED_HEADERS):
            raise HTTPException(status_code=403)
        asyncio.get_running_loop().call_soon(app.end_loop, loop)
        return {"ending": loop}

    app.asgi.add_api_route(
        "/__dev/fault/{loop}", fault, methods=["POST"], status_code=202, include_in_schema=False
    )


def _load_packages(container: Container, names: Sequence[str]) -> None:
    with container.registering():
        for name in names:
            try:
                module = importlib.import_module(name)
            except ImportError as exc:
                raise PackageError(f"cannot import package {name!r}: {exc}") from exc
            register = getattr(module, "register", None)
            if not callable(register):
                raise PackageError(f"package {name!r} has no register(container)")
            register(container)


def build_app(
    settings: Settings,
    clock: Clock,
    telegram_transport: BaseSession | None,
    ai_client: Any | None,
    *,
    packages: Sequence[str] | None = None,
    overrides: Mapping[type[object], object] | None = None,
) -> App:
    """Build the container and register everything. Starts nothing."""
    session = telegram_transport if telegram_transport is not None else OfflineSession()
    heartbeats = Heartbeats(clock, offline=settings.telegram_offline)
    session.middleware(PollingMiddleware(heartbeats, clock))
    bot = Bot(
        token=settings.telegram_bot_token.get_secret_value(),
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    db = Database(settings)
    container = Container(
        settings=settings,
        clock=clock,
        db=db,
        events=EventBus(db, clock),
        jobs=JobRegistry(),
        heartbeats=heartbeats,
        bot=bot,
        dispatcher=Dispatcher(),
        web=FastAPI(docs_url=None, redoc_url=None, openapi_url=None),
        ai_client=ai_client,
    )
    app = App(container)
    install_health(container)
    if settings.env == "dev":
        _install_fault_hook(app)

    async def nightly_backup(now: datetime) -> None:
        # A ManualClock pinned to the tick's now names the backup after the tick.
        await asyncio.to_thread(create_backup, settings, ManualClock(now), "nightly")

    container.jobs.add("foundation.backup", Daily(BACKUP_AT), (), nightly_backup)
    _load_packages(container, PACKAGES if packages is None else packages)
    for protocol, impl in (overrides or {}).items():
        container.provide(protocol, impl, replace=True)
    return app

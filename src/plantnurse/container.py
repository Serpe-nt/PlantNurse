"""The composition root: container, database handle, job registry, heartbeats and schedules.

Imports nothing from `plantnurse.domain` (it does not exist yet when this runs first). See app.md.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Sequence
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import datetime, time
from enum import StrEnum
from typing import Any, Literal, Protocol

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.base import BaseStorage
from fastapi import FastAPI
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from plantnurse.clock import Clock
from plantnurse.config import Settings
from plantnurse.db.engine import WRITE_OPTION, make_engine
from plantnurse.events import EMITTED_KEY, EventBus
from plantnurse.state import StateHandle

logger = logging.getLogger(__name__)


# -- jobs ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SettingRef:
    name: Literal["evaluation_time", "care_round_time", "evening_reminder_time"]


@dataclass(frozen=True)
class Daily:
    at: time | SettingRef


@dataclass(frozen=True)
class Weekly:
    weekday: int  # ISO weekday 1-7
    at: time | SettingRef


@dataclass(frozen=True)
class Monthly:
    day: int  # 1-31; the last day in shorter months
    at: time | SettingRef


@dataclass(frozen=True)
class Interval:
    seconds: int


@dataclass(frozen=True)
class EveryTick:
    pass


type Schedule = Daily | Weekly | Monthly | Interval | EveryTick


class JobOutcome(StrEnum):
    """domain.md section 2; plantnurse.domain.enums re-exports it."""

    running = "running"
    ok = "ok"
    failed = "failed"
    interrupted = "interrupted"


type JobFn = Callable[[datetime], Awaitable[None]]  # called with the tick's now (UTC)
type WakeFn = Callable[[datetime], Awaitable[datetime | None]]


@dataclass(frozen=True)
class Job:
    name: str
    schedule: Schedule
    after: tuple[str, ...]
    fn: JobFn
    wake: WakeFn | None


class JobRegistry:
    """Stores and lists jobs. It never runs anything."""

    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}

    def add(
        self,
        name: str,
        schedule: Schedule,
        after: Sequence[str],
        fn: JobFn,
        *,
        wake: WakeFn | None = None,
    ) -> None:
        if name in self._jobs:
            raise ValueError(f"job {name!r} is already registered")
        self._jobs[name] = Job(name, schedule, tuple(after), fn, wake)

    def list(self) -> tuple[Job, ...]:
        return tuple(self._jobs.values())

    def get(self, name: str) -> Job:
        try:
            return self._jobs[name]
        except KeyError:
            raise LookupError(f"no job named {name!r}") from None


class JobRunner(Protocol):
    """engine.md: provided by the engine; the tick loop calls run_due(now)."""

    async def run_due(self, now: datetime) -> None: ...
    async def next_due(self, now: datetime) -> datetime | None: ...
    async def run_now(self, name: str, now: datetime) -> JobOutcome: ...


# -- heartbeats ---------------------------------------------------------------------------------


class HeartbeatSnapshot(BaseModel):
    started_at: datetime
    polling_at: datetime | None
    scheduler_at: datetime | None
    offline: bool


class Heartbeats:
    def __init__(self, clock: Clock, *, offline: bool = False) -> None:
        self._started_at = clock.now()
        self._polling_at: datetime | None = None
        self._scheduler_at: datetime | None = None
        self._offline = offline

    def record_polling(self, at: datetime) -> None:
        self._polling_at = at

    def record_scheduler(self, at: datetime) -> None:
        self._scheduler_at = at

    def set_offline(self, offline: bool) -> None:
        self._offline = offline

    def snapshot(self) -> HeartbeatSnapshot:
        return HeartbeatSnapshot(
            started_at=self._started_at,
            polling_at=self._polling_at,
            scheduler_at=self._scheduler_at,
            offline=self._offline,
        )


# -- database -----------------------------------------------------------------------------------


class Database:
    """One SQLite file. `transaction()` is for writes, `session()` for reads."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.engine: AsyncEngine = make_engine(settings.db_path)
        self._factory = async_sessionmaker(self.engine, expire_on_commit=False)
        self._closed = False
        self.on_events_committed: Callable[[], None] | None = None

    @property
    def closed(self) -> bool:
        return self._closed

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[AsyncSession]:
        """Begins (taking the write lock at once); commits on exit, rolls back on an exception; then
        wakes the dispatcher when events were emitted."""
        self._check_open()
        async with self._factory() as session:
            await session.connection(execution_options={WRITE_OPTION: True})
            try:
                yield session
                await session.commit()
            except BaseException:
                await session.rollback()
                raise
            emitted = bool(session.info.get(EMITTED_KEY))
        if emitted and self.on_events_committed is not None:
            self.on_events_committed()

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """Read-only use; nothing is committed."""
        self._check_open()
        async with self._factory() as session:
            try:
                yield session
            finally:
                await session.rollback()

    def _check_open(self) -> None:
        if self._closed:
            raise RuntimeError("database is closed")

    async def close(self) -> None:
        self._closed = True
        await self.engine.dispose()


# -- container ----------------------------------------------------------------------------------


class Container:
    def __init__(
        self,
        *,
        settings: Settings,
        clock: Clock,
        db: Database,
        events: EventBus,
        jobs: JobRegistry,
        heartbeats: Heartbeats,
        bot: Bot,
        dispatcher: Dispatcher,
        web: FastAPI,
        ai_client: Any | None,
    ) -> None:
        self.settings = settings
        self.clock = clock
        self.db = db
        self.events = events
        self.jobs = jobs
        self.heartbeats = heartbeats
        self.bot = bot
        self.dispatcher = dispatcher
        self.web = web
        self.ai_client = ai_client
        self._impls: dict[type[object], object] = {}
        self._handles: dict[str, StateHandle] = {}
        self._startup: list[Callable[[], Awaitable[None]]] = []
        self._shutdown: list[Callable[[], Awaitable[None]]] = []
        self._registering = False
        db.on_events_committed = events.wake

    # protocol implementations
    def provide[T](self, protocol: type[T], impl: T, *, replace: bool = False) -> None:
        if protocol in self._impls and not replace:
            raise ValueError(f"{_name(protocol)} is already provided")
        self._impls[protocol] = impl

    def get[T](self, protocol: type[T]) -> T:
        try:
            return self._impls[protocol]  # type: ignore[return-value]
        except KeyError:
            raise LookupError(f"nothing provides {_name(protocol)}") from None

    def has(self, protocol: type[object]) -> bool:
        return protocol in self._impls

    def state_for(self, package: str) -> StateHandle:
        handle = self._handles.get(package)
        if handle is None:
            handle = self._handles[package] = StateHandle(package, self.db, self.clock)
        return handle

    # hooks
    def on_startup(self, hook: Callable[[], Awaitable[None]]) -> None:
        self._startup.append(hook)

    def on_shutdown(self, hook: Callable[[], Awaitable[None]]) -> None:
        self._shutdown.append(hook)

    @property
    def startup_hooks(self) -> tuple[Callable[[], Awaitable[None]], ...]:
        return tuple(self._startup)

    @property
    def shutdown_hooks(self) -> tuple[Callable[[], Awaitable[None]], ...]:
        return tuple(self._shutdown)

    # FSM storage
    def set_fsm_storage(self, storage: BaseStorage) -> None:
        if not self._registering:
            raise RuntimeError("set_fsm_storage may be called only while packages register")
        self.dispatcher.fsm.storage = storage

    @contextmanager
    def registering(self) -> Iterator[None]:
        """Open the register-time window (build_app does this around the register calls)."""
        self._registering = True
        try:
            yield
        finally:
            self._registering = False


def _name(protocol: type[object]) -> str:
    return f"{protocol.__module__}.{protocol.__qualname__}"


__all__ = [
    "Container",
    "Daily",
    "Database",
    "EveryTick",
    "HeartbeatSnapshot",
    "Heartbeats",
    "Interval",
    "Job",
    "JobFn",
    "JobOutcome",
    "JobRegistry",
    "JobRunner",
    "Monthly",
    "Schedule",
    "SettingRef",
    "WakeFn",
    "Weekly",
]

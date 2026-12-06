"""The transactional outbox: Event base model, type registry, emit/subscribe and the dispatcher.

The concrete event models live in `plantnurse.domain.events` (T02b). Delivery is at-least-once, in
outbox order, tracked per subscriber in `outbox_deliveries`. A handler may see the same event more
than once and must reach the same end state.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, ClassVar, Protocol

from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.clock import Clock
from plantnurse.config import DEFAULTS, OUTBOX_BACKOFF
from plantnurse.db.models.core import OutboxDeliveryRow, OutboxRow
from plantnurse.state import StateHandle, canonical_dumps

logger = logging.getLogger(__name__)

EMITTED_KEY = "plantnurse_outbox_emitted"  # session.info flag: this transaction wrote events
BATCH = 200
# package_state key prefix (package foundation): the outbox ID a subscriber starts after
FLOOR_PREFIX = "subscriber_from:"


class Event(BaseModel):
    """Base of every event. Payloads carry IDs and enum values, never user-written text."""

    model_config = ConfigDict(frozen=True)

    event_type: ClassVar[str]
    event_id: int | None = None  # the outbox ID; filled on delivery
    occurred_at: datetime  # aware UTC: the clock's now at emit

    @field_validator("occurred_at")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("occurred_at must be aware")
        return value

    @classmethod
    def __pydantic_init_subclass__(cls, **kwargs: Any) -> None:
        super().__pydantic_init_subclass__(**kwargs)
        if "event_type" in cls.__dict__:
            register_event_type(cls)


_REGISTRY: dict[str, type[Event]] = {}


def register_event_type(cls: type[Event]) -> None:
    """Record `cls` under its event_type so the dispatcher can rebuild stored events."""
    name = cls.event_type
    known = _REGISTRY.get(name)
    if known is not None and (known.__module__, known.__qualname__) != (
        cls.__module__,
        cls.__qualname__,
    ):
        raise ValueError(f"event type {name!r} is already registered by {known.__qualname__}")
    _REGISTRY[name] = cls


def event_class(event_type: str) -> type[Event]:
    try:
        return _REGISTRY[event_type]
    except KeyError:
        raise LookupError(f"unknown event type {event_type!r}") from None


async def emit(session: AsyncSession, event: Event) -> int:
    """Write `event` into the caller's open transaction; returns its outbox ID.

    The event commits or rolls back with the caller's change.
    """
    payload = event.model_dump(mode="json", exclude={"event_id", "occurred_at"})
    row = OutboxRow(
        event_type=event.event_type, payload=canonical_dumps(payload), emitted_at=event.occurred_at
    )
    session.add(row)
    await session.flush()
    session.info[EMITTED_KEY] = True
    return row.id


class TxSource(Protocol):
    def transaction(self) -> AbstractAsyncContextManager[AsyncSession]: ...
    def session(self) -> AbstractAsyncContextManager[AsyncSession]: ...


@dataclass(frozen=True)
class Subscription:
    event_type: type[Event]
    name: str
    handler: Callable[[Any], Awaitable[None]]


class EventBus:
    """Subscriptions and the dispatcher.

    Delivery rows are created lazily: the dispatcher scans the outbox for events past its cursor and
    gives each current subscriber of the type a pending row. A startup replay scans from the start,
    so rows left pending by a crash resume and no event is lost.
    """

    def __init__(
        self,
        db: TxSource,
        clock: Clock,
        *,
        attempts: int = DEFAULTS.outbox_attempts,
        backoff: tuple[Any, ...] = OUTBOX_BACKOFF,
    ) -> None:
        self._db = db
        self._clock = clock
        self._attempts = attempts
        self._backoff = backoff
        self._subs: dict[str, Subscription] = {}
        self._by_type: dict[str, list[Subscription]] = {}
        self._cursor = 0
        # subscriber name -> highest outbox ID it must not receive
        self._floors: dict[str, int] = {}
        # floors were recorded once, so later subscribers are run-time ones
        self._recorded = False
        # the highest outbox ID the dispatcher has scheduled
        self._high = 0
        # subscribed at run time: name -> `_high` at that moment
        self._runtime_floors: dict[str, int] = {}
        self._lock = asyncio.Lock()
        self._wake_enabled = False
        self._tasks: set[asyncio.Task[None]] = set()

    emit = staticmethod(emit)

    def subscribe[E: Event](
        self, event_type: type[E], name: str, handler: Callable[[E], Awaitable[None]]
    ) -> None:
        """Handlers are `async def handler(event)` and open their own transactions. Names are unique
        and written `<package>.<purpose>`."""
        if name in self._subs:
            raise ValueError(f"subscriber {name!r} is already registered")
        register_event_type(event_type)
        sub = Subscription(event_type, name, handler)
        self._subs[name] = sub
        self._by_type.setdefault(event_type.event_type, []).append(sub)
        # an event emitted from now on must reach it, however late the drain runs
        if self._recorded:
            self._runtime_floors[name] = self._high

    def subscribers(self) -> tuple[str, ...]:
        return tuple(self._subs)

    # -- wake ---------------------------------------------------------------------------------

    def enable_wake(self, on: bool = True) -> None:
        self._wake_enabled = on

    def wake(self) -> None:
        """Called after a commit that emitted events: dispatch in the background."""
        if not self._wake_enabled:
            return
        task = asyncio.get_running_loop().create_task(self._drain_quietly())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _drain_quietly(self) -> None:
        try:
            await self.drain()
        except Exception as exc:
            logger.error("outbox dispatch failed", extra={"error_type": type(exc).__name__})

    async def close(self) -> None:
        self._wake_enabled = False
        pending = list(self._tasks)
        if pending:
            _, still = await asyncio.wait(pending, timeout=10)
            for task in still:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    # -- dispatch -----------------------------------------------------------------------------

    async def replay(self) -> None:
        """Startup: deliver everything still pending, from the first outbox row."""
        self._cursor = 0
        await self.drain()

    async def record_subscribers(self) -> None:
        """Note every current subscriber that was never seen before (events.md section 1 rule 2).

        App.prepare calls this before any startup hook can emit, so a new subscriber's floor is
        written before an event it should receive exists.
        """
        async with self._lock:
            await self._record_floors()

    async def _record_floors(self) -> None:
        self._recorded = True
        fresh = [name for name in self._subs if name not in self._floors]
        if not fresh:
            return
        state = StateHandle("foundation", self._db, self._clock)
        # No floor was ever written: this bus has never run on this database (a fresh install, or one
        # from before floors existed), so every subscriber is as old as the outbox.
        first_run = not await state.list(FLOOR_PREFIX)
        async with self._db.transaction() as session:
            top = (await session.execute(select(func.max(OutboxRow.id)))).scalar_one() or 0
            for name in fresh:
                key = FLOOR_PREFIX + name
                stored = await state.get(session, key)
                if not isinstance(stored, dict):
                    has_rows = (
                        await session.execute(
                            select(OutboxDeliveryRow.outbox_id)
                            .where(OutboxDeliveryRow.subscriber == name)
                            .limit(1)
                        )
                    ).first()
                    runtime = self._runtime_floors.pop(name, top)
                    stored = {"outbox_id": 0 if first_run or has_rows else runtime}
                    await state.set(session, key, stored)
                floor = stored.get("outbox_id")
                self._floors[name] = floor if isinstance(floor, int) else 0

    async def drain(self, now: datetime | None = None) -> None:
        """Dispatch until nothing is due. A delivery in backoff waits until `now` passes its time."""
        async with self._lock:
            await self._record_floors()
            while True:
                await self._schedule_new()
                when = now if now is not None else self._clock.now()
                batch = await self._due(when)
                if not batch:
                    return
                for item in batch:
                    await self._deliver(item, when)

    async def _schedule_new(self) -> None:
        while True:
            async with self._db.session() as session:
                stmt = (
                    select(OutboxRow.id, OutboxRow.event_type)
                    .where(OutboxRow.id > self._cursor)
                    .order_by(OutboxRow.id)
                    .limit(BATCH)
                )
                rows = (await session.execute(stmt)).all()
            if not rows:
                return
            now = self._clock.now()
            async with self._db.transaction() as session:
                for outbox_id, event_type in rows:
                    for sub in self._by_type.get(event_type, ()):
                        if outbox_id <= self._floors.get(sub.name, 0):
                            continue
                        await session.execute(
                            insert(OutboxDeliveryRow)
                            .values(
                                outbox_id=outbox_id,
                                subscriber=sub.name,
                                state="pending",
                                attempts=0,
                                updated_at=now,
                            )
                            .on_conflict_do_nothing(index_elements=["outbox_id", "subscriber"])
                        )
            self._cursor = rows[-1][0]
            self._high = max(self._high, self._cursor)
            if len(rows) < BATCH:
                return

    async def _due(self, now: datetime) -> list[Any]:
        if not self._subs:
            return []
        stmt = (
            select(
                OutboxDeliveryRow.outbox_id,
                OutboxDeliveryRow.subscriber,
                OutboxDeliveryRow.attempts,
                OutboxRow.event_type,
                OutboxRow.payload,
                OutboxRow.emitted_at,
            )
            .join(OutboxRow, OutboxRow.id == OutboxDeliveryRow.outbox_id)
            .where(
                OutboxDeliveryRow.state == "pending",
                OutboxDeliveryRow.subscriber.in_(list(self._subs)),
                or_(
                    OutboxDeliveryRow.next_attempt_at.is_(None),
                    OutboxDeliveryRow.next_attempt_at <= now,
                ),
            )
            .order_by(OutboxDeliveryRow.outbox_id, OutboxDeliveryRow.subscriber)
            .limit(BATCH)
        )
        async with self._db.session() as session:
            return list((await session.execute(stmt)).all())

    async def _deliver(self, item: Any, now: datetime) -> None:
        outbox_id, name, attempts, event_type, payload, emitted_at = item
        error: str | None = None
        try:
            event = event_class(event_type).model_validate(
                {**json.loads(payload), "event_id": outbox_id, "occurred_at": emitted_at}
            )
            async with asyncio.timeout(DEFAULTS.outbox_handler_timeout.total_seconds()):
                await self._subs[name].handler(event)
        except Exception as exc:  # a TimeoutError from the hang guard counts as a failed attempt
            error = type(exc).__name__
        attempts += 1
        values: dict[str, Any] = {"attempts": attempts, "updated_at": now, "last_error": error}
        if error is None:
            values.update(state="done", next_attempt_at=None)
        elif attempts >= self._attempts:
            values.update(state="failed", next_attempt_at=None)
            logger.error(
                "event delivery failed for good",
                extra={
                    "event_id": outbox_id,
                    "event_type": event_type,
                    "subscriber": name,
                    "error_type": error,
                },
            )
        else:
            delay = self._backoff[min(attempts, len(self._backoff)) - 1]
            values.update(next_attempt_at=now + delay)
            logger.warning(
                "event delivery will be retried",
                extra={"event_id": outbox_id, "subscriber": name, "attempt": attempts},
            )
        async with self._db.transaction() as session:
            await session.execute(
                update(OutboxDeliveryRow)
                .where(
                    OutboxDeliveryRow.outbox_id == outbox_id, OutboxDeliveryRow.subscriber == name
                )
                .values(**values)
            )

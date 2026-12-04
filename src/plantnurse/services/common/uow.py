"""The unit of work: a short transaction that writes a change and exactly one outbox event.

`UnitOfWork.transaction()` yields a `Tx`. A mutating method opens one, changes rows through
`tx.session` and calls `tx.emit(...)` once. A transaction that ends without exactly one event is
rolled back and raises RuntimeError, except where the method declared `tx.no_event()` (an
idempotent replay or a call the contract exempts). A rolled-back transaction writes no event.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Hashable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, cast

from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.clock import Clock
from plantnurse.events import Event, TxSource, emit

logger = logging.getLogger(__name__)

type AfterCommit = Callable[[], Awaitable[None] | None]


@dataclass
class Tx:
    """One open write transaction."""

    session: AsyncSession
    now: datetime  # the clock's now when the transaction began: every stamp of this call
    expected_events: int = 1
    emitted: int = 0
    plants_bumped: set[int] = field(default_factory=set)  # plant revision raised once per call
    care_bumped: set[int] = field(default_factory=set)  # care-state revision raised once per call
    after_commit: list[AfterCommit] = field(default_factory=list)

    async def emit(self, event_cls: type[Event], /, **fields: Any) -> int:
        """Write one event into this transaction; returns its outbox ID."""
        self.emitted += 1
        return await emit(self.session, event_cls(occurred_at=self.now, **fields))

    def no_event(self) -> None:
        """This call writes no event (an idempotent replay, or a call the contract exempts)."""
        self.expected_events = 0

    def run_after_commit(self, callback: AfterCommit) -> None:
        """Run `callback` once the transaction has committed (file clean-up); never on rollback."""
        self.after_commit.append(callback)


@dataclass
class _ReadScope:
    db: TxSource
    session: AsyncSession
    task: asyncio.Task[Any] | None  # only this task may use the shared session
    dirty: bool = False  # this task wrote since the scope's reads began
    memo: dict[Hashable, Any] = field(default_factory=dict)  # answers of this snapshot, by key


_SCOPE: ContextVar[_ReadScope | None] = ContextVar("read_scope", default=None)


def _scope_of(db: TxSource) -> _ReadScope | None:
    scope = _SCOPE.get()
    if scope is not None and scope.db is db and scope.task is asyncio.current_task():
        return scope
    return None


@asynccontextmanager
async def read_scope(db: TxSource) -> AsyncIterator[None]:
    """Reads inside this block share one read session (one BEGIN, one connection, one snapshot) instead
    of opening a session each. It is for a short group of reads in one task, never across a wait.

    A write by the same task ends the shared read transaction before the next read, so a task always
    reads its own writes. A write by another task is not seen until the block ends (a consistent
    snapshot of committed data). Other tasks never use the shared session."""
    if _scope_of(db) is not None:  # nested: the outer block already shares
        yield
        return
    async with db.session() as session:
        token = _SCOPE.set(_ReadScope(db, session, asyncio.current_task()))
        try:
            yield
        finally:
            _SCOPE.reset(token)


@asynccontextmanager
async def read_session(db: TxSource) -> AsyncIterator[AsyncSession]:
    """A read-only session: the shared one inside `read_scope`, else a session of its own."""
    scope = _scope_of(db)
    if scope is None:
        async with db.session() as session:
            yield session
        return
    if scope.dirty:
        await scope.session.rollback()  # end the old snapshot: the next read sees the write
        scope.session.expunge_all()
        scope.memo.clear()
        scope.dirty = False
    yield scope.session  # rows it loaded stay in its identity map until the scope ends: one snapshot


async def _memo[T](scope: _ReadScope | None, key: Hashable, load: Callable[[], Awaitable[T]]) -> T:
    if scope is None:
        return await load()
    if scope.dirty:
        scope.memo.clear()
    if key in scope.memo:
        return cast(T, scope.memo[key])
    value = await load()
    if not scope.dirty:  # a write during the read would make the snapshot unreliable: do not keep
        scope.memo[key] = value
    return value


async def scope_memo[T](db: TxSource, key: Hashable, load: Callable[[], Awaitable[T]]) -> T:
    """`load()` once per read scope for `key`: the same question asked twice of one snapshot has one
    answer, so it is read once. Outside a scope, or after a write by this task, it is read afresh.
    Whatever `load` returns must not be changed by its callers."""
    return await _memo(_scope_of(db), key, load)


async def session_memo[T](
    session: AsyncSession, key: Hashable, load: Callable[[], Awaitable[T]]
) -> T:
    """`scope_memo` for code that holds only the session: it applies when that is the shared one."""
    scope = _SCOPE.get()
    shared = scope is not None and scope.session is session and scope.task is asyncio.current_task()
    return await _memo(scope if shared else None, key, load)


class UnitOfWork:
    def __init__(self, db: TxSource, clock: Clock) -> None:
        self.db = db
        self.clock = clock

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[Tx]:
        callbacks: list[AfterCommit]
        scope = _scope_of(self.db)
        try:
            async with self.db.transaction() as session:
                tx = Tx(session=session, now=self.clock.now())
                yield tx
                if tx.emitted != tx.expected_events:
                    raise RuntimeError(
                        f"a services transaction writes exactly {tx.expected_events} event(s), "
                        f"this one wrote {tx.emitted}"
                    )
                callbacks = list(tx.after_commit)
        finally:
            if scope is not None:
                scope.dirty = True  # set when the write is over: a read in between cannot clear it
        for callback in callbacks:
            try:
                result = callback()
                if inspect.isawaitable(result):
                    await result
            except OSError as exc:  # clean-up after a commit must never undo or hide the change
                logger.warning(
                    "after-commit clean-up failed", extra={"error_type": type(exc).__name__}
                )

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """A read-only session. Rows stay readable after it closes (its rollback would expire them)."""
        if _scope_of(self.db) is not None:  # the shared session: its rows belong to the snapshot
            async with read_session(self.db) as shared:
                yield shared
            return
        async with self.db.session() as session:
            try:
                yield session
            finally:
                session.expunge_all()

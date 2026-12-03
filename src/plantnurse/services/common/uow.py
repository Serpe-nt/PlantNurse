"""The unit of work: a short transaction that writes a change and exactly one outbox event.

`UnitOfWork.transaction()` yields a `Tx`. A mutating method opens one, changes rows through
`tx.session` and calls `tx.emit(...)` once. A transaction that ends without exactly one event is
rolled back and raises RuntimeError, except where the method declared `tx.no_event()` (an
idempotent replay or a call the contract exempts). A rolled-back transaction writes no event.
"""

from __future__ import annotations

import inspect
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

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


class UnitOfWork:
    def __init__(self, db: TxSource, clock: Clock) -> None:
        self.db = db
        self.clock = clock

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[Tx]:
        callbacks: list[AfterCommit]
        async with self.db.transaction() as session:
            tx = Tx(session=session, now=self.clock.now())
            yield tx
            if tx.emitted != tx.expected_events:
                raise RuntimeError(
                    f"a services transaction writes exactly {tx.expected_events} event(s), "
                    f"this one wrote {tx.emitted}"
                )
            callbacks = list(tx.after_commit)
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
        async with self.db.session() as session:
            try:
                yield session
            finally:
                session.expunge_all()

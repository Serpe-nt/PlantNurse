"""Time: the Clock protocol, SystemClock, ManualClock and household-zone helpers (app.md section 12).

This is the only module allowed to read the system clock; everything else takes a Clock.
"""

from __future__ import annotations

import asyncio
import heapq
import itertools
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime:
        """Aware UTC."""
        ...

    async def sleep(self, seconds: float) -> None: ...

    async def sleep_until(self, instant: datetime) -> None:
        """`instant` is aware; one not in the future returns at once."""
        ...


def _aware_utc(instant: datetime) -> datetime:
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError("naive datetime refused: instants are aware")
    return instant.astimezone(UTC)


class SystemClock:
    """Real time."""

    def now(self) -> datetime:
        return datetime.now(UTC)

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(max(0.0, seconds))

    async def sleep_until(self, instant: datetime) -> None:
        delta = (_aware_utc(instant) - self.now()).total_seconds()
        if delta > 0:
            await asyncio.sleep(delta)


class ManualClock:
    """Test clock: moves only on set() and advance(); wakes sleepers in instant order, FIFO on ties."""

    def __init__(self, start: datetime) -> None:
        self._now = _aware_utc(start)
        self._sleepers: list[tuple[datetime, int, asyncio.Future[None]]] = []
        self._seq = itertools.count()

    def now(self) -> datetime:
        return self._now

    async def sleep(self, seconds: float) -> None:
        await self.sleep_until(self._now + timedelta(seconds=seconds))

    async def sleep_until(self, instant: datetime) -> None:
        target = _aware_utc(instant)
        if target <= self._now:
            return
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        heapq.heappush(self._sleepers, (target, next(self._seq), future))
        await future

    def set(self, instant: datetime) -> None:
        self._now = _aware_utc(instant)
        while self._sleepers and self._sleepers[0][0] <= self._now:
            _, _, future = heapq.heappop(self._sleepers)
            if not future.done():  # a cancelled sleeper is skipped
                future.set_result(None)

    def advance(self, delta: timedelta) -> None:
        self.set(self._now + delta)


def to_local(instant: datetime, zone: tzinfo) -> datetime:
    """An aware instant in the household zone."""
    return _aware_utc(instant).astimezone(zone)


def local_date(instant: datetime, zone: tzinfo) -> date:
    return to_local(instant, zone).date()


def local_to_utc(day: date, at: time, zone: tzinfo) -> datetime:
    """A household-local wall time as a UTC instant. A time skipped by a clock change maps to the next
    valid minute (the clock change itself); a repeated time maps to its first occurrence
    (engine.md, local-date jobs; nudges.md §2)."""
    wall = datetime.combine(day, at)
    instant = wall.replace(tzinfo=zone).astimezone(UTC)
    if instant.astimezone(zone).replace(tzinfo=None) == wall:
        return instant
    # In a gap: fold 1 reads the wall time with the later offset, which lands before the change.
    instant = wall.replace(tzinfo=zone, fold=1).astimezone(UTC).replace(second=0, microsecond=0)
    while instant.astimezone(zone).replace(tzinfo=None) < wall:
        instant += timedelta(minutes=1)
    return instant

"""Restart-safe job runner: run keys in job_runs, local-date catch-up, clock-change days, ordering."""

from __future__ import annotations

import asyncio
import calendar
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from plantnurse.clock import Clock
from plantnurse.config import HOUSEHOLD_DEFAULTS
from plantnurse.container import (
    EveryTick,
    Interval,
    Job,
    JobOutcome,
    JobRegistry,
    Monthly,
    SettingRef,
    Weekly,
)
from plantnurse.db.models.engine import JobRunRow
from plantnurse.domain.services import HouseholdSettings
from plantnurse.engine.constants import (
    JOB_FOREGROUND_BUDGET_S,
    JOB_MAX_ATTEMPTS,
    JOB_ORDER_WAIT,
)
from plantnurse.events import TxSource

logger = logging.getLogger(__name__)

type ZoneGetter = Callable[[], Awaitable[ZoneInfo]]
type SettingsGetter = Callable[[], Awaitable[HouseholdSettings | None]]


@dataclass(frozen=True)
class Slot:
    key: str  # the run key: <name>:<local date> or <name>:<slot start as UTC ISO>
    scheduled: datetime  # the instant the job becomes due (UTC)
    day: date  # the local date it belongs to


def _open(row: JobRunRow) -> bool:
    """A record that may still run: running, or interrupted with an attempt left (a crash between the
    two writes of a retry must not lose it)."""
    return row.outcome is JobOutcome.running or (
        row.outcome is JobOutcome.interrupted and row.attempts < JOB_MAX_ATTEMPTS
    )


def local_instant(zone: ZoneInfo, day: date, at: time) -> datetime:
    """A local wall time as UTC: a time the clock skips runs at the next valid minute, a time that
    occurs twice runs at its first occurrence."""
    naive = datetime.combine(day, at)
    instant = naive.replace(tzinfo=zone, fold=0).astimezone(UTC)
    if instant.astimezone(zone).replace(tzinfo=None) == naive:
        return instant
    probe = instant - timedelta(hours=3)  # inside a gap: scan to the first valid minute
    while probe.astimezone(zone).replace(tzinfo=None) < naive:
        probe += timedelta(minutes=1)
    return probe


def _utc_iso(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class JobRunnerImpl:
    def __init__(
        self,
        *,
        db: TxSource,
        clock: Clock,
        registry: JobRegistry,
        zone: ZoneGetter,
        settings: SettingsGetter,
    ) -> None:
        self._db = db
        self._clock = clock
        self._registry = registry
        self._zone = zone
        self._settings = settings
        self._lock = asyncio.Lock()
        self._active: dict[str, asyncio.Task[None]] = {}  # run keys (or EveryTick names) in flight
        self._tasks: set[asyncio.Task[None]] = set()

    # -- schedule arithmetic ---------------------------------------------------------------------

    @staticmethod
    def _time(at: time | SettingRef, settings: HouseholdSettings | None) -> time:
        if isinstance(at, SettingRef):
            return getattr(settings or HOUSEHOLD_DEFAULTS, at.name)  # type: ignore[no-any-return]
        return at

    def _matches(self, job: Job, day: date) -> bool:
        match job.schedule:
            case Weekly(weekday=weekday):
                return day.isoweekday() == weekday
            case Monthly(day=dom):
                return day.day == min(dom, calendar.monthrange(day.year, day.month)[1])
            case _:
                return True

    def _slot(
        self, job: Job, now: datetime, zone: ZoneInfo, settings: HouseholdSettings | None
    ) -> Slot | None:
        """The slot `now` falls in, or None when the job is not scheduled on this local date."""
        schedule = job.schedule
        day = now.astimezone(zone).date()
        if isinstance(schedule, Interval):
            seconds = schedule.seconds
            start = datetime.fromtimestamp(int(now.timestamp()) // seconds * seconds, UTC)
            return Slot(f"{job.name}:{_utc_iso(start)}", start, day)
        if isinstance(schedule, EveryTick) or not self._matches(job, day):
            return None
        scheduled = local_instant(zone, day, self._time(schedule.at, settings))
        return Slot(f"{job.name}:{day.isoformat()}", scheduled, day)

    def _ordered(self) -> list[Job]:
        """Registration order, with each job after the jobs it runs after (unknown names ignored)."""
        jobs = list(self._registry.list())
        names = {j.name for j in jobs}
        done: list[Job] = []
        placed: set[str] = set()
        pending = jobs
        while pending:
            ready = [j for j in pending if all(a in placed or a not in names for a in j.after)]
            if not ready:  # a cycle: keep registration order for the rest
                ready = pending[:1]
            for job in ready:
                done.append(job)
                placed.add(job.name)
            pending = [j for j in pending if j.name not in placed]
        return done

    # -- records ---------------------------------------------------------------------------------

    async def _record(self, key: str) -> JobRunRow | None:
        async with self._db.session() as session:
            row = (
                await session.execute(select(JobRunRow).where(JobRunRow.run_key == key))
            ).scalar_one_or_none()
            if row is not None:
                session.expunge(row)
            return row

    async def _finished_on(self, name: str, day: date, zone: ZoneInfo) -> bool:
        async with self._db.session() as session:
            rows = (await session.execute(select(JobRunRow).where(JobRunRow.job == name))).scalars()
            return any(
                r.finished_at is not None
                and r.outcome is not JobOutcome.running
                and r.finished_at.astimezone(zone).date() == day
                for r in rows
            )

    async def _missing(
        self,
        job: Job,
        slot: Slot,
        now: datetime,
        zone: ZoneInfo,
        settings: HouseholdSettings | None,
    ) -> list[str]:
        """Registered jobs this one runs after that have no finished run record for its date."""
        missing: list[str] = []
        for name in job.after:
            try:
                pred = self._registry.get(name)
            except LookupError:
                continue  # nobody registered it
            if isinstance(pred.schedule, EveryTick):
                continue  # never recorded
            if isinstance(pred.schedule, Interval):
                if not await self._finished_on(name, slot.day, zone):
                    missing.append(name)
                continue
            pslot = self._slot(pred, now, zone, settings)
            if pslot is None:
                continue  # not scheduled on this date
            rec = await self._record(pslot.key)
            if rec is None or rec.outcome is JobOutcome.running:
                missing.append(name)
        return missing

    # -- running ---------------------------------------------------------------------------------

    async def run_due(self, now: datetime) -> None:
        """Run what is due. Never raises into the tick loop."""
        try:
            async with self._lock:
                zone = await self._zone()
                settings = await self._settings()
                for job in self._ordered():
                    try:
                        await self._consider(job, now, zone, settings)
                    except Exception as exc:
                        logger.error(
                            "job runner error",
                            extra={"job": job.name, "error_type": type(exc).__name__},
                        )
        except Exception as exc:
            logger.error("job runner failed", extra={"error_type": type(exc).__name__})

    async def _consider(
        self, job: Job, now: datetime, zone: ZoneInfo, settings: HouseholdSettings | None
    ) -> None:
        if isinstance(job.schedule, EveryTick):
            if job.name not in self._active:
                await self._launch(job, None, now, wait=False)
            return
        slot = self._slot(job, now, zone, settings)
        if slot is None or now < slot.scheduled or slot.key in self._active:
            return
        existing = await self._record(slot.key)
        if existing is not None and not _open(existing):
            return
        if existing is not None and existing.attempts >= JOB_MAX_ATTEMPTS:
            await self._finish(
                slot.key, JobOutcome.interrupted, now, "interrupted again; not retried"
            )
            return
        missing = await self._missing(job, slot, now, zone, settings)
        if missing and now < slot.scheduled + JOB_ORDER_WAIT:
            return
        if missing:
            logger.warning(
                "job runs without the jobs it runs after",
                extra={"job": job.name, "missing": ",".join(missing)},
            )
        await self._launch(job, slot, now, wait=False, retry=existing is not None)

    async def _begin(self, job: Job, slot: Slot, now: datetime, retry: bool) -> None:
        async with self._db.transaction() as session:
            row = (
                await session.execute(select(JobRunRow).where(JobRunRow.run_key == slot.key))
            ).scalar_one_or_none()
            if row is None:
                session.add(
                    JobRunRow(
                        job=job.name,
                        run_key=slot.key,
                        scheduled_for=slot.scheduled,
                        started_at=now,
                        finished_at=None,
                        outcome=JobOutcome.running,
                        attempts=1,
                        note=None,
                    )
                )
            else:  # a run a restart left running: interrupted, retried once
                row.attempts += 1 if retry else 0
                row.started_at = now
                row.finished_at = None
                row.outcome = JobOutcome.running

    async def _finish(
        self, key: str, outcome: JobOutcome, now: datetime, note: str | None = None
    ) -> None:
        async with self._db.transaction() as session:
            row = (
                await session.execute(select(JobRunRow).where(JobRunRow.run_key == key))
            ).scalar_one_or_none()
            if row is not None:
                row.outcome = outcome
                row.finished_at = max(now, row.started_at, self._clock.now())
                row.note = f"{row.note}; {note}" if row.note and note else (note or row.note)

    async def _launch(
        self, job: Job, slot: Slot | None, now: datetime, *, wait: bool, retry: bool = False
    ) -> JobOutcome:
        """Start the job; wait for it up to the foreground budget (all the way when `wait`)."""
        key = slot.key if slot else job.name
        if slot is not None:
            if retry:  # the death of the earlier attempt is recorded, then the retry starts
                row = await self._record(slot.key)
                if row is not None and row.outcome is JobOutcome.running:
                    note = f"attempt {row.attempts} was interrupted; retried"
                    await self._finish(slot.key, JobOutcome.interrupted, now, note)
            await self._begin(job, slot, now, retry)
        task = asyncio.create_task(self._execute(job, slot, now))
        self._active[key] = task
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        await asyncio.wait({task}, timeout=None if wait else JOB_FOREGROUND_BUDGET_S)
        if slot is None:
            return JobOutcome.ok
        row = await self._record(slot.key)
        return row.outcome if row is not None else JobOutcome.running

    async def _execute(self, job: Job, slot: Slot | None, now: datetime) -> None:
        key = slot.key if slot else job.name
        outcome, note = JobOutcome.ok, None
        try:  # the key stays in flight until the outcome is written, so no tick re-runs the job
            try:
                await job.fn(now)
            except asyncio.CancelledError:
                raise  # a shutdown: the record stays running, the next start retries it
            except Exception as exc:
                outcome, note = JobOutcome.failed, type(exc).__name__
                logger.error("job failed", extra={"job": job.name, "error_type": note})
            if slot is not None:
                try:
                    await self._finish(slot.key, outcome, now, note)
                except Exception as exc:  # the database is going away
                    logger.error(
                        "job record failed",
                        extra={"job": job.name, "error_type": type(exc).__name__},
                    )
        finally:
            self._active.pop(key, None)

    async def run_now(self, name: str, now: datetime) -> JobOutcome:
        """Run the job at once under its current run key if it has none yet; else its outcome."""
        job = self._registry.get(name)
        zone = await self._zone()
        if isinstance(job.schedule, EveryTick):
            running = self._active.get(job.name)
            if running is not None:
                await asyncio.wait({running})
            else:
                await self._launch(job, None, now, wait=True)
            return JobOutcome.ok
        settings = await self._settings()
        slot = self._slot(job, now, zone, settings)
        if slot is None:  # not its day: the run still gets a key for today's local date
            day = now.astimezone(zone).date()
            slot = Slot(f"{job.name}:{day.isoformat()}", now, day)
        existing = await self._record(slot.key)
        if existing is not None and not _open(existing):
            return existing.outcome  # type: ignore[no-any-return]
        running = self._active.get(slot.key)
        if running is None and existing is not None and existing.attempts >= JOB_MAX_ATTEMPTS:
            await self._finish(
                slot.key, JobOutcome.interrupted, now, "interrupted again; not retried"
            )
            return JobOutcome.interrupted  # same limit as a tick
        if running is None:
            async with self._lock:
                running = self._active.get(slot.key)  # a tick may have started it meanwhile
                if running is None:
                    return await self._launch(job, slot, now, wait=True, retry=existing is not None)
        await asyncio.wait({running})  # in flight in this process: never a second body
        row = await self._record(slot.key)
        return row.outcome if row is not None else JobOutcome.ok

    # -- waking ----------------------------------------------------------------------------------

    async def next_due(self, now: datetime) -> datetime | None:
        """The earliest instant after `now` at which a job becomes due."""
        zone = await self._zone()
        settings = await self._settings()
        found: list[datetime] = []
        today = now.astimezone(zone).date()
        for job in self._registry.list():
            schedule = job.schedule
            if isinstance(schedule, Interval):
                found.append(
                    datetime.fromtimestamp(
                        (int(now.timestamp()) // schedule.seconds + 1) * schedule.seconds, UTC
                    )
                )
            elif isinstance(schedule, EveryTick):
                hint = await job.wake(now) if job.wake is not None else None
                if hint is not None and hint > now:
                    found.append(hint)
            else:
                for offset in range(0, 64):
                    day = today + timedelta(days=offset)
                    if self._matches(job, day):
                        at = local_instant(zone, day, self._time(schedule.at, settings))
                        if at > now:
                            found.append(at)
                            break
        return min(found) if found else None

    async def close(self) -> None:
        """Shutdown: stop background jobs; their records stay running and are retried at the next start."""
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

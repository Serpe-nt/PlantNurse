"""The only SQL over `light_tables`, `room_light_tables`, `light_daily`, `light_monthly` and
`heatmaps` (T27). Every function takes the caller's session; writes happen inside the caller's
transaction. Tables are keyed by (geometry hash, T11 model key); daily values, profiles and heatmaps
carry T15's model key (light-weather.md 3.3 and the package list)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.db.models.weather import (
    HeatmapRow,
    LightDailyRow,
    LightMonthlyRow,
    LightTableRow,
    RoomLightTableRow,
)
from plantnurse.domain.enums import HeatmapState
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.light_weather import DailyLight, ExceedanceHours

Key = tuple[str, str]  # (geometry hash, model key)
MonthlyKey = tuple[str, int, int, str]  # (geometry hash, location id, archive revision, model key)

# --- plant and room tables -----------------------------------------------------------------


async def get_plant_table(session: AsyncSession, key: Key) -> bytes | None:
    stmt = select(LightTableRow.data).where(
        LightTableRow.geometry_hash == key[0], LightTableRow.model_key == key[1]
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def put_plant_table(
    session: AsyncSession, key: Key, plant_id: PlantId | None, data: bytes, built_at: datetime
) -> None:
    """Keeps the first copy: two plants at one spot share a table."""
    stmt = insert(LightTableRow).values(
        geometry_hash=key[0],
        model_key=key[1],
        plant_id=None if plant_id is None else int(plant_id),
        data=data,
        built_at=built_at,
    )
    await session.execute(
        stmt.on_conflict_do_nothing(index_elements=["geometry_hash", "model_key"])
    )


async def get_room_table(session: AsyncSession, key: Key) -> bytes | None:
    stmt = select(RoomLightTableRow.data).where(
        RoomLightTableRow.geometry_hash == key[0], RoomLightTableRow.model_key == key[1]
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def put_room_table(
    session: AsyncSession, key: Key, room_id: RoomId | None, data: bytes, built_at: datetime
) -> None:
    stmt = insert(RoomLightTableRow).values(
        geometry_hash=key[0],
        model_key=key[1],
        room_id=None if room_id is None else int(room_id),
        data=data,
        built_at=built_at,
    )
    await session.execute(
        stmt.on_conflict_do_nothing(index_elements=["geometry_hash", "model_key"])
    )


# --- daily values --------------------------------------------------------------------------


def _daily(row: LightDailyRow) -> DailyLight:
    a, b, c = row.exceedance
    return DailyLight(
        plant_id=PlantId(row.plant_id),
        local_date=row.local_date,
        dli_level=row.dli_level,
        dli_tilted=row.dli_tilted,
        beam=row.beam,
        sky=row.sky,
        ground=row.ground,
        reflected=row.reflected,
        direct_sun_hours=row.direct_sun_hours,
        peak_umol=row.peak_umol,
        exceedance=ExceedanceHours(above_300=a, above_500=b, above_800=c),
        geometry_hashes=tuple(row.geometry_hashes),
        model_key=row.model_key,
    )


async def stored_daily_plants(session: AsyncSession, local_date: date) -> set[PlantId]:
    stmt = select(LightDailyRow.plant_id).where(LightDailyRow.local_date == local_date)
    return {PlantId(p) for p in (await session.execute(stmt)).scalars()}


async def put_daily(session: AsyncSession, value: DailyLight, computed_at: datetime) -> bool:
    """Insert unless (plant, date) is stored: a stored day is never replaced. True when written."""
    e = value.exceedance
    stmt = insert(LightDailyRow).values(
        plant_id=int(value.plant_id),
        local_date=value.local_date,
        dli_level=value.dli_level,
        dli_tilted=value.dli_tilted,
        beam=value.beam,
        sky=value.sky,
        ground=value.ground,
        reflected=value.reflected,
        direct_sun_hours=value.direct_sun_hours,
        peak_umol=value.peak_umol,
        exceedance=[e.above_300, e.above_500, e.above_800],
        geometry_hashes=list(value.geometry_hashes),
        model_key=value.model_key,
        computed_at=computed_at,
    )
    result = await session.execute(
        stmt.on_conflict_do_nothing(index_elements=["plant_id", "local_date"])
    )
    return bool(result.rowcount)  # type: ignore[attr-defined]


async def recent_daily(
    session: AsyncSession, plant_id: PlantId, before: date, limit: int
) -> tuple[DailyLight, ...]:
    """The newest stored days with local_date before `before`, ascending."""
    stmt = (
        select(LightDailyRow)
        .where(LightDailyRow.plant_id == int(plant_id), LightDailyRow.local_date < before)
        .order_by(LightDailyRow.local_date.desc())
        .limit(limit)
    )
    rows = (await session.execute(stmt)).scalars().all()
    return tuple(_daily(r) for r in reversed(rows))


# --- monthly profiles ----------------------------------------------------------------------


async def get_monthly(
    session: AsyncSession, key: MonthlyKey
) -> tuple[list[dict[str, Any]], datetime] | None:
    stmt = select(LightMonthlyRow.months, LightMonthlyRow.computed_at).where(
        LightMonthlyRow.geometry_hash == key[0],
        LightMonthlyRow.location_id == key[1],
        LightMonthlyRow.archive_revision == key[2],
        LightMonthlyRow.model_key == key[3],
    )
    found = (await session.execute(stmt)).one_or_none()
    return None if found is None else (found[0], found[1])


async def get_latest_monthly(
    session: AsyncSession, geometry_hash: str, location_id: int, model_key: str
) -> tuple[int, list[dict[str, Any]], datetime] | None:
    """The newest stored profile of the geometry at any archive revision: (revision, months, at)."""
    stmt = (
        select(
            LightMonthlyRow.archive_revision, LightMonthlyRow.months, LightMonthlyRow.computed_at
        )
        .where(
            LightMonthlyRow.geometry_hash == geometry_hash,
            LightMonthlyRow.location_id == location_id,
            LightMonthlyRow.model_key == model_key,
        )
        .order_by(LightMonthlyRow.archive_revision.desc())
        .limit(1)
    )
    found = (await session.execute(stmt)).one_or_none()
    return None if found is None else (found[0], found[1], found[2])


async def put_monthly(
    session: AsyncSession, key: MonthlyKey, months: list[dict[str, Any]], computed_at: datetime
) -> None:
    stmt = insert(LightMonthlyRow).values(
        geometry_hash=key[0],
        location_id=key[1],
        archive_revision=key[2],
        model_key=key[3],
        months=months,
        computed_at=computed_at,
    )
    await session.execute(
        stmt.on_conflict_do_nothing(
            index_elements=["geometry_hash", "location_id", "archive_revision", "model_key"]
        )
    )


# --- heatmaps ------------------------------------------------------------------------------

JOB_STATES = (HeatmapState.queued, HeatmapState.running)


@dataclass(frozen=True)
class Job:
    """A detached copy of a heatmap row, safe to read after its session has closed."""

    id: int
    room_id: int
    key: str
    state: HeatmapState
    rerun_queued: bool
    result: bytes | None
    requested_at: datetime
    finished_at: datetime | None


def _job(r: HeatmapRow) -> Job:
    return Job(
        r.id, r.room_id, r.key, r.state, r.rerun_queued, r.result, r.requested_at, r.finished_at
    )


async def heatmap_rows(session: AsyncSession, room_id: RoomId) -> list[HeatmapRow]:
    """Live rows, for use inside the caller's transaction only."""
    stmt = select(HeatmapRow).where(HeatmapRow.room_id == int(room_id)).order_by(HeatmapRow.id)
    return list((await session.execute(stmt)).scalars())


async def jobs_of(session: AsyncSession, room_id: RoomId) -> list[Job]:
    return [_job(r) for r in await heatmap_rows(session, room_id)]


async def rooms_with_results(session: AsyncSession) -> set[RoomId]:
    stmt = select(HeatmapRow.room_id).where(HeatmapRow.state == HeatmapState.complete).distinct()
    return {RoomId(r) for r in (await session.execute(stmt)).scalars()}


async def queue_job(
    session: AsyncSession, room_id: RoomId, key: str, now: datetime, *, trigger: bool
) -> bool:
    """Queue the room's job for `key`. True when a job was created or its key replaced.

    `trigger=False` (a request): does nothing when a complete result for the key exists or any job of
    the room is queued or running. `trigger=True` (an event): a running job gets `rerun_queued`
    instead (exactly one rerun, however many triggers), and a queued job for an older key is
    replaced by one for the new key, so a room never has more than one queued job."""
    rows = await heatmap_rows(session, room_id)
    if any(r.key == key and r.state is HeatmapState.complete for r in rows):
        if trigger:  # whatever is queued for an older key is obsolete
            await session.execute(
                delete(HeatmapRow).where(
                    HeatmapRow.room_id == int(room_id), HeatmapRow.state == HeatmapState.queued
                )
            )
        return False
    running = next((r for r in rows if r.state is HeatmapState.running), None)
    queued = next((r for r in rows if r.state is HeatmapState.queued), None)
    if not trigger:
        if running is not None or queued is not None:
            return False
    elif running is not None:
        if running.key != key and not running.rerun_queued:
            running.rerun_queued = True
            await session.flush()
        return False
    elif queued is not None:
        if queued.key == key:
            return False
        await session.delete(queued)
        await session.flush()
    same = next((r for r in rows if r.key == key), None)  # a failed row for this key is reused
    if same is not None and same is not queued:
        same.state = HeatmapState.queued
        same.rerun_queued = False
        same.result = None
        same.requested_at = now
        same.started_at = None
        same.finished_at = None
    else:
        session.add(
            HeatmapRow(
                room_id=int(room_id),
                key=key,
                state=HeatmapState.queued,
                rerun_queued=False,
                result=None,
                requested_at=now,
                started_at=None,
                finished_at=None,
            )
        )
    await session.flush()
    return True


async def queued_jobs(session: AsyncSession) -> list[Job]:
    stmt = (
        select(HeatmapRow)
        .where(HeatmapRow.state == HeatmapState.queued)
        .order_by(HeatmapRow.requested_at, HeatmapRow.id)
    )
    return [_job(r) for r in (await session.execute(stmt)).scalars()]


async def requeue_running(session: AsyncSession) -> None:
    """A job still marked running when a process starts died with the old one."""
    await session.execute(
        update(HeatmapRow)
        .where(HeatmapRow.state == HeatmapState.running)
        .values(state=HeatmapState.queued, started_at=None, rerun_queued=False)
    )


async def finish_job(
    session: AsyncSession,
    row_id: int,
    state: HeatmapState,
    now: datetime,
    result: bytes | None = None,
) -> bool:
    """End a running job as complete (with its result) or failed. Returns whether a rerun was
    queued while it ran; the flag is cleared, the caller queues the rerun."""
    row = await session.get(HeatmapRow, row_id)
    if row is None:
        return False
    row.state = state
    row.result = result
    row.finished_at = now
    rerun, row.rerun_queued = row.rerun_queued, False
    if (
        state is HeatmapState.complete
    ):  # keep this result and the newest earlier one (the stale fallback)
        await session.flush()
        done = [
            r
            for r in await heatmap_rows(session, RoomId(row.room_id))
            if r.state is HeatmapState.complete
        ]
        done.sort(key=lambda r: (r.finished_at or r.requested_at, r.id), reverse=True)
        for old in done[2:]:
            await session.delete(old)
    return rerun


async def claim_job(
    session: AsyncSession, row_id: int, room_id: RoomId, key: str, now: datetime
) -> bool:
    """Mark a queued job running for `key` (the room's current one). A job of an older key takes the
    new key, unless a complete result for the new key exists (the job is dropped, False)."""
    row = await session.get(HeatmapRow, row_id)
    if row is None or row.state is not HeatmapState.queued:
        return False
    if row.key != key:
        others = await heatmap_rows(session, room_id)
        if any(r.key == key and r.state is HeatmapState.complete for r in others):
            await session.delete(row)  # the key moved on and a result exists for it
            return False
        for other in others:
            if other.key == key and other.id != row.id:
                await session.delete(other)  # a failed row of the same key
        await session.flush()
        row.key = key
    row.state = HeatmapState.running
    row.started_at = now
    row.rerun_queued = False
    return True


async def job_counts(session: AsyncSession, room_id: RoomId) -> int:
    stmt = select(func.count()).where(
        HeatmapRow.room_id == int(room_id), HeatmapRow.state.in_(JOB_STATES)
    )
    return int((await session.execute(stmt)).scalar_one())


def latest_complete(rows: Sequence[Job], *, not_key: str | None = None) -> Job | None:
    """The most recently finished complete result, optionally of a key other than `not_key`."""
    done = [r for r in rows if r.state is HeatmapState.complete and r.key != not_key]
    return max(done, key=lambda r: (r.finished_at or r.requested_at, r.id), default=None)

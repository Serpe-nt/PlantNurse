"""The only SQL over `weather_hourly`, `weather_archive_hourly` and `sun_positions` (T20).

Readers for the light pipeline (T27) live here too: `hourly_inputs`, `archive_hours`,
`archive_revision`, `get_sun_year`. Every function takes the caller's session; writes are made
inside the caller's transaction. Hours are keyed by `hour_end` (UTC): the value covers
(hour_end - 1 h, hour_end].
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.db.models.weather import SunPositionRow, WeatherArchiveHourlyRow, WeatherHourlyRow
from plantnurse.domain.light_weather import WeatherHour
from plantnurse.light.constants import MODEL_VERSION
from plantnurse.weather import constants as C
from plantnurse.weather import rules, sunpos
from plantnurse.weather.parse import ArchiveHour, ForecastHour

HOURLY_FIELDS = tuple(C.FORECAST_VARIABLES.values())


# --- recent and forecast hours ---------------------------------------------------------------


async def upsert_hourly(
    session: AsyncSession, location_id: int, rows: Sequence[ForecastHour], fetched_at: datetime
) -> int:
    """Insert or replace each hour by (location, hour_end); the row records whether its hour had
    ended when it was fetched (measured) or not (forecast). Returns the number of rows written."""
    if not rows:
        return 0
    values = [
        {
            "location_id": location_id,
            "hour_end": r.hour_end,
            "is_forecast": rules.is_forecast_hour(r.hour_end, fetched_at),
            "fetched_at": fetched_at,
            **{f: getattr(r, f) for f in HOURLY_FIELDS},
        }
        for r in rows
    ]
    stmt = insert(WeatherHourlyRow)
    stmt = stmt.on_conflict_do_update(
        index_elements=["location_id", "hour_end"],
        set_={c: getattr(stmt.excluded, c) for c in ("is_forecast", "fetched_at", *HOURLY_FIELDS)},
    )
    await session.execute(stmt, values)
    return len(values)


def _hour(row: WeatherHourlyRow) -> WeatherHour:
    return WeatherHour(
        hour_end=row.hour_end,
        is_forecast=row.is_forecast,
        fetched_at=row.fetched_at,
        **{f: getattr(row, f) for f in HOURLY_FIELDS},
    )


async def hourly_rows(
    session: AsyncSession,
    location_id: int,
    start: datetime,
    end: datetime,
    *,
    forecast: bool | None = None,
) -> list[WeatherHour]:
    """Stored hours with hour_end in (start, end], ascending; `forecast` filters on the flag."""
    stmt = select(WeatherHourlyRow).where(
        WeatherHourlyRow.location_id == location_id,
        WeatherHourlyRow.hour_end > start,
        WeatherHourlyRow.hour_end <= end,
    )
    if forecast is not None:
        stmt = stmt.where(WeatherHourlyRow.is_forecast == forecast)
    rows = (await session.execute(stmt.order_by(WeatherHourlyRow.hour_end))).scalars()
    return [_hour(r) for r in rows]


async def latest_measured(
    session: AsyncSession, location_id: int, now: datetime, count: int
) -> list[WeatherHour]:
    """The newest `count` measured hours (hour_end up to now) that have a temperature, newest first."""
    stmt = (
        select(WeatherHourlyRow)
        .where(
            WeatherHourlyRow.location_id == location_id,
            ~WeatherHourlyRow.is_forecast,
            WeatherHourlyRow.hour_end <= now,
            WeatherHourlyRow.temperature_c.is_not(None),
        )
        .order_by(WeatherHourlyRow.hour_end.desc())
        .limit(count)
    )
    return [_hour(r) for r in (await session.execute(stmt)).scalars()]


async def newest_measured_hour(
    session: AsyncSession, location_id: int, now: datetime
) -> datetime | None:
    stmt = select(func.max(WeatherHourlyRow.hour_end)).where(
        WeatherHourlyRow.location_id == location_id,
        ~WeatherHourlyRow.is_forecast,
        WeatherHourlyRow.hour_end <= now,
    )
    return (await session.execute(stmt)).scalar_one_or_none()


# --- albedo and light inputs -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class HourlyInput:
    """What the light integration needs per UTC hour (T15's input)."""

    hour_end: datetime
    beam_horizontal: float  # W/m2, mean over the preceding hour
    diffuse_horizontal: float  # W/m2
    albedo: float  # 0.6 under snow, else 0.2
    is_forecast: bool


async def hourly_inputs(
    session: AsyncSession,
    location_id: int,
    start: datetime,
    end: datetime,
    *,
    source: Literal["recent", "archive"] = "recent",
    include_forecast: bool = False,
) -> tuple[HourlyInput, ...]:
    """Beam, diffuse and albedo for hour_end in (start, end], ascending. Hours without beam or
    diffuse are left out, never filled in. `recent` reads the synced hours (measured only unless
    `include_forecast`), `archive` the archive."""
    if source == "archive":
        arch = await archive_hours(session, location_id, start, end)
        return tuple(
            HourlyInput(a.hour_end, a.beam_horizontal, a.dhi, rules.albedo(a.snow_depth_m), False)
            for a in arch
        )
    hours = await hourly_rows(
        session, location_id, start, end, forecast=None if include_forecast else False
    )
    return tuple(
        HourlyInput(
            h.hour_end,
            h.direct_radiation,
            h.diffuse_radiation,
            rules.albedo(h.snow_depth_m),
            h.is_forecast,
        )
        for h in hours
        if h.direct_radiation is not None and h.diffuse_radiation is not None
    )


# --- archive ---------------------------------------------------------------------------------


async def archive_year_counts(session: AsyncSession, location_id: int) -> dict[int, int]:
    """Hours held per UTC year."""
    year = func.substr(WeatherArchiveHourlyRow.hour_end, 1, 4)
    stmt = (
        select(year, func.count())
        .where(WeatherArchiveHourlyRow.location_id == location_id)
        .group_by(year)
    )
    return {int(y): int(n) for y, n in (await session.execute(stmt)).all()}


async def archive_years_held(session: AsyncSession, location_id: int) -> tuple[int, ...]:
    """Complete years only, ascending: every hour present, or gaps (hours without radiation, left
    out) within the allowance of `rules.year_is_complete`. A year is written whole or not at all."""
    counts = await archive_year_counts(session, location_id)
    return tuple(y for y in sorted(counts) if rules.year_is_complete(y, counts[y]))


async def archive_revision(session: AsyncSession, location_id: int) -> int | None:
    """The newest complete UTC year held: the archive revision. None while nothing is held."""
    held = await archive_years_held(session, location_id)
    return held[-1] if held else None


async def put_archive_year(
    session: AsyncSession, location_id: int, rows: Sequence[ArchiveHour]
) -> None:
    """Store a whole year's hours (the caller has checked they are complete)."""
    columns = tuple(C.ARCHIVE_VARIABLES.values())
    values = [
        {"location_id": location_id, "hour_end": r.hour_end, **{c: getattr(r, c) for c in columns}}
        for r in rows
    ]
    stmt = insert(WeatherArchiveHourlyRow)
    stmt = stmt.on_conflict_do_update(
        index_elements=["location_id", "hour_end"],
        set_={c: getattr(stmt.excluded, c) for c in columns},
    )
    await session.execute(stmt, values)


async def drop_archive_years_before(session: AsyncSession, location_id: int, year: int) -> None:
    await session.execute(
        delete(WeatherArchiveHourlyRow).where(
            WeatherArchiveHourlyRow.location_id == location_id,
            WeatherArchiveHourlyRow.hour_end < sunpos.year_start(year),
        )
    )


@dataclass(frozen=True, slots=True)
class ArchiveRow:
    hour_end: datetime
    beam_horizontal: float
    dni: float
    dhi: float
    ghi: float
    temperature_c: float | None
    snow_depth_m: float | None


async def archive_hours(
    session: AsyncSession, location_id: int, start: datetime, end: datetime
) -> list[ArchiveRow]:
    """Archive hours with hour_end in (start, end], ascending, every hour dated."""
    stmt = (
        select(WeatherArchiveHourlyRow)
        .where(
            WeatherArchiveHourlyRow.location_id == location_id,
            WeatherArchiveHourlyRow.hour_end > start,
            WeatherArchiveHourlyRow.hour_end <= end,
        )
        .order_by(WeatherArchiveHourlyRow.hour_end)
    )
    return [
        ArchiveRow(
            r.hour_end, r.beam_horizontal, r.dni, r.dhi, r.ghi, r.temperature_c, r.snow_depth_m
        )
        for r in (await session.execute(stmt)).scalars()
    ]


async def archive_monthly_mean_daily_ghi(
    session: AsyncSession, location_id: int, time_zone: str
) -> tuple[float | None, ...]:
    """Mean daily global radiation (Wh/m2/day) of each household-local calendar month 1-12 over the
    archive. An hour belongs to the local month of its midpoint, as its consumers index it."""
    zone = ZoneInfo(time_zone)
    stmt = select(WeatherArchiveHourlyRow.hour_end, WeatherArchiveHourlyRow.ghi).where(
        WeatherArchiveHourlyRow.location_id == location_id
    )
    sums = [0.0] * 12
    hours = [0] * 12
    for hour_end, ghi in (await session.execute(stmt)).all():
        month = (hour_end - rules.HOUR / 2).astimezone(zone).month - 1
        sums[month] += ghi
        hours[month] += 1
    return rules.monthly_mean_daily(sums, hours)


# --- sun positions ---------------------------------------------------------------------------


async def get_sun_year(session: AsyncSession, location_id: int, year: int) -> sunpos.SunYear | None:
    """The stored positions of a UTC year for the current scheme and model version, or None."""
    stmt = select(SunPositionRow.data).where(
        SunPositionRow.location_id == location_id,
        SunPositionRow.year == year,
        SunPositionRow.scheme == C.SUN_SCHEME,
        SunPositionRow.model_version == MODEL_VERSION,
    )
    blob = (await session.execute(stmt)).scalar_one_or_none()
    return None if blob is None else sunpos.decode(year, blob)


async def sun_year_exists(session: AsyncSession, location_id: int, year: int) -> bool:
    stmt = select(func.count()).where(
        SunPositionRow.location_id == location_id,
        SunPositionRow.year == year,
        SunPositionRow.scheme == C.SUN_SCHEME,
        SunPositionRow.model_version == MODEL_VERSION,
    )
    return bool((await session.execute(stmt)).scalar_one())


async def put_sun_year(
    session: AsyncSession, location_id: int, sun: sunpos.SunYear, created_at: datetime
) -> None:
    stmt = insert(SunPositionRow).values(
        location_id=location_id,
        year=sun.year,
        scheme=C.SUN_SCHEME,
        model_version=MODEL_VERSION,
        data=sunpos.encode(sun),
        created_at=created_at,
    )
    await session.execute(
        stmt.on_conflict_do_nothing(
            index_elements=["location_id", "year", "scheme", "model_version"]
        )
    )


async def drop_sun_years_before(session: AsyncSession, location_id: int, year: int) -> None:
    await session.execute(
        delete(SunPositionRow).where(
            SunPositionRow.location_id == location_id, SunPositionRow.year < year
        )
    )

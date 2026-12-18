"""The Weather implementation (T20): sync, archive, rain inference, alerts and the read queries.

Reads the location through Household, plants and rooms through Inventory, and writes inferred
rain events through Care as the system actor. Light itself is built by the `pipeline` sub-package.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.clock import Clock, local_date
from plantnurse.config import DEFAULTS
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import EnvironmentKind, UnavailableReason
from plantnurse.domain.errors import NotAvailable, NotFound, ValidationFailed
from plantnurse.domain.events import (
    ArchiveRevisedEvent,
    HeatingSeasonChangedEvent,
    LocationChangedEvent,
    PlacementChangedEvent,
    WeatherSyncedEvent,
)
from plantnurse.domain.ids import PlantId
from plantnurse.domain.light_weather import (
    ATTRIBUTION_COPERNICUS,
    ATTRIBUTION_OPEN_METEO,
    GeocodeCandidate,
    HeatingSeason,
    OutdoorAlert,
    SyncResult,
    WeatherHour,
    WeatherSummary,
)
from plantnurse.domain.services import Care, Household, Inventory, Location, Plant
from plantnurse.events import EventBus
from plantnurse.state import JsonValue, StateHandle
from plantnurse.weather import constants as C
from plantnurse.weather import rules, store
from plantnurse.weather.client import OpenMeteoClient
from plantnurse.weather.outdoor import beam_reaches, outdoor_point_of
from plantnurse.weather.parse import (
    ArchiveHour,
    OpenMeteoError,
    parse_archive,
    parse_forecast,
    parse_geocoding,
)
from plantnurse.weather.sun import Db, SunPositions
from plantnurse.weather.sunpos import year_start

logger = logging.getLogger(__name__)

LAST_SYNC = "last_sync"  # package_state: {"location_id", "at"} of the last successful sync
HEATING = "heating_season"  # package_state: {"<location_id>": {"on", "mean"}}
ARCHIVE_RETRY = "archive_retry_after"  # package_state: {"location_id", "until"}


class WeatherService:
    """Implements `plantnurse.domain.light_weather.Weather`."""

    def __init__(
        self,
        *,
        db: Db,
        clock: Clock,
        events: EventBus,
        state: StateHandle,
        household: Callable[[], Household],
        inventory: Callable[[], Inventory],
        care: Callable[[], Care],
        client: OpenMeteoClient,
    ) -> None:
        self._db = db
        self._clock = clock
        self._events = events
        self._state = state
        self._household = household
        self._inventory = inventory
        self._care = care
        self._client = client
        self.sun = SunPositions(db, clock)
        self._sync_lock = asyncio.Lock()
        self._means: dict[tuple[int, int, str], tuple[float | None, ...]] = {}

    async def aclose(self) -> None:
        await self._client.aclose()

    # --- attribution and geocoding -----------------------------------------------------------

    def attributions(self) -> tuple[str, str]:
        return (ATTRIBUTION_OPEN_METEO, ATTRIBUTION_COPERNICUS)

    async def search(self, text: str) -> tuple[GeocodeCandidate, ...]:
        """Up to five candidates; stores and emits nothing. The caller confirms one."""
        text = text.strip()
        if not text:
            raise ValidationFailed("text", "empty")
        if len(text) > C.GEOCODE_TEXT_MAX:
            raise ValidationFailed("text", "too_long")
        try:
            return parse_geocoding(await self._client.geocode(text))
        except OpenMeteoError:
            raise NotAvailable(UnavailableReason.service_unavailable) from None

    # --- sync --------------------------------------------------------------------------------

    async def sync(self, *, force: bool = False) -> SyncResult:
        location = await self._household().location()
        if location is None:
            return SyncResult(location_id=None, requested=False, hours_written=0, synced_at=None)
        async with self._sync_lock:
            if not force:
                async with self._db.session() as session:
                    last = await self._last_sync(session, location.id)
                if last is not None and self._clock.now() - last < C.SYNC_INTERVAL - C.SYNC_SLACK:
                    return SyncResult(
                        location_id=location.id, requested=False, hours_written=0, synced_at=last
                    )
            try:
                rows = parse_forecast(
                    await self._client.forecast(location.latitude, location.longitude)
                )
            except OpenMeteoError:
                raise NotAvailable(UnavailableReason.service_unavailable) from None
            fetched_at = self._clock.now()
            forecast_ends = [r.hour_end for r in rows if r.hour_end > fetched_at]
            until = max(forecast_ends, default=max((r.hour_end for r in rows), default=fetched_at))
            async with self._db.transaction() as session:
                written = await store.upsert_hourly(session, location.id, rows, fetched_at)
                await self._state.set(
                    session, LAST_SYNC, {"location_id": location.id, "at": fetched_at.isoformat()}
                )
                await self._events.emit(
                    session,
                    WeatherSyncedEvent(
                        location_id=location.id,
                        synced_at=fetched_at,
                        forecast_until=until,
                        occurred_at=fetched_at,
                    ),
                )
                await self._update_heating(session, location.id, fetched_at)
        await self._infer_rain(location, fetched_at)
        return SyncResult(
            location_id=location.id, requested=True, hours_written=written, synced_at=fetched_at
        )

    async def sync_now(self) -> SyncResult:
        """For the engine's morning order: bring the weather up to date (a sync under 3 h old
        counts as current), then light for yesterday, then the evaluation."""
        return await self.sync()

    async def _last_sync(self, session: AsyncSession, location_id: int) -> datetime | None:
        value = await self._state.get(session, LAST_SYNC)
        if isinstance(value, dict) and value.get("location_id") == location_id:
            at = value.get("at")
            return datetime.fromisoformat(at) if isinstance(at, str) else None
        return None

    async def _update_heating(self, session: AsyncSession, location_id: int, now: datetime) -> None:
        """Emit `heating_season_changed` when the flag differs from the last stored one."""
        recent = await store.latest_measured(session, location_id, now, C.HEATING_HOURS)
        if len(recent) < C.HEATING_HOURS:
            return
        mean = _mean_temperature(recent)
        on = rules.heating_season_on(mean, DEFAULTS.heating_season_mean_c)
        stored = await self._state.get(session, HEATING)
        book: dict[str, JsonValue] = dict(stored) if isinstance(stored, dict) else {}
        previous = book.get(str(location_id))
        if not isinstance(previous, dict) or previous.get("on") != on:
            await self._events.emit(session, HeatingSeasonChangedEvent(on=on, occurred_at=now))
        book[str(location_id)] = {"on": on, "mean": round(mean, 3)}
        await self._state.set(session, HEATING, book)

    # --- reads -------------------------------------------------------------------------------

    async def _location(self) -> Location:
        location = await self._household().location()
        if location is None:
            raise NotAvailable(UnavailableReason.no_location)
        return location

    async def forecast(self, hours: int = 36) -> tuple[WeatherHour, ...]:
        if not 1 <= hours <= 72:
            raise ValidationFailed("hours", "out_of_range")
        location = await self._location()
        now = self._clock.now()
        async with self._db.session() as session:
            rows = await store.hourly_rows(
                session, location.id, now, now + timedelta(hours=hours), forecast=True
            )
        return tuple(rows)

    async def measured(self, start: datetime, end: datetime) -> tuple[WeatherHour, ...]:
        if start.tzinfo is None or end.tzinfo is None:
            raise ValidationFailed("start", "naive_datetime")
        if start >= end:
            raise ValidationFailed("start", "not_before_end")
        location = await self._location()
        async with self._db.session() as session:
            rows = await store.hourly_rows(session, location.id, start, end, forecast=False)
        return tuple(rows)

    async def summary(self, local_date: date) -> WeatherSummary:
        location = await self._location()
        zone = ZoneInfo(location.time_zone)
        ends = rules.day_hour_ends(local_date, zone)
        async with self._db.session() as session:
            rows = await store.hourly_rows(
                session, location.id, ends[0] - rules.HOUR, ends[-1], forecast=None
            )
            means = await self._archive_means(session, location.id, location.time_zone)
        by_end = {h.hour_end: h for h in rows}
        if any(e not in by_end for e in ends):
            raise NotAvailable(UnavailableReason.not_computed)
        positions = await self.sun.for_hours(
            location.id, location.latitude, location.longitude, location.elevation_m, ends
        )
        daytime = [bool((positions[e][1] > 0.0).any()) for e in ends]
        month_mean = means[local_date.month - 1] if means is not None else None
        result = rules.summarize(local_date, [by_end[e] for e in ends], daytime, month_mean)
        if result is None:
            raise NotAvailable(UnavailableReason.not_computed)
        return result

    async def dark_months(self) -> tuple[int, ...]:
        location = await self._location()
        async with self._db.session() as session:
            means = await self._archive_means(session, location.id, location.time_zone)
        if means is None:
            raise NotAvailable(UnavailableReason.not_computed)
        return rules.dark_months(means, DEFAULTS.dark_month_fraction)

    async def heating_season(self) -> HeatingSeason:
        location = await self._location()
        async with self._db.session() as session:
            recent = await store.latest_measured(
                session, location.id, self._clock.now(), C.HEATING_HOURS
            )
        if len(recent) < C.HEATING_HOURS:
            raise NotAvailable(UnavailableReason.not_computed)
        mean = _mean_temperature(recent)
        return HeatingSeason(
            on=rules.heating_season_on(mean, DEFAULTS.heating_season_mean_c),
            mean_temperature_c=mean,
            until=recent[0].hour_end,
        )

    async def _archive_means(
        self, session: AsyncSession, location_id: int, time_zone: str
    ) -> tuple[float | None, ...] | None:
        """Mean daily global radiation per calendar month, or None until the archive is complete."""
        held = await store.archive_years_held(session, location_id)
        if len(held) < C.ARCHIVE_YEARS:
            return None
        key = (location_id, held[-1], time_zone)
        if key not in self._means:
            self._means[key] = await store.archive_monthly_mean_daily_ghi(
                session, location_id, time_zone
            )
        return self._means[key]

    # --- outdoor alerts ----------------------------------------------------------------------

    async def outdoor_alerts(
        self, plant_id: PlantId, min_temperature_c: float
    ) -> tuple[OutdoorAlert, ...]:
        """Side-effect free: reads stored forecast and geometry; writes and emits nothing."""
        location = await self._location()
        plant = await self._inventory().plant(plant_id)
        if not plant.outdoor or plant.archived_at is not None:
            return ()  # inert until a plant is marked outdoor
        now = self._clock.now()
        th = C.ALERT_THRESHOLDS
        async with self._db.session() as session:
            window = await store.hourly_rows(
                session, location.id, now, now + th.window, forecast=True
            )
        if not window:
            raise NotAvailable(UnavailableReason.not_computed)
        reached = await self._beam_reaches(location, plant, window)
        return rules.outdoor_alerts(
            plant_id,
            window,
            now,
            min_temperature_c,
            ZoneInfo(location.time_zone),
            lambda h: reached.get(h.hour_end, False),
            th,
        )

    async def _beam_reaches(
        self, location: Location, plant: Plant, window: list[WeatherHour]
    ) -> dict[datetime, bool]:
        """For each hot, bright hour of the window: does the beam reach the plant? Sun positions
        are read only for those hours."""
        th = C.ALERT_THRESHOLDS
        hot = [
            h.hour_end
            for h in window
            if h.temperature_c is not None
            and h.direct_normal_irradiance is not None
            and h.temperature_c >= th.heat_temp_c - rules.EPS
            and h.direct_normal_irradiance >= th.heat_dni_wm2 - rules.EPS
        ]
        if not hot:
            return {}
        point = None
        if plant.placement is not None:
            room = await self._inventory().room(plant.placement.room_id)
            point = outdoor_point_of(room, plant.placement)
        positions = await self.sun.for_hours(
            location.id, location.latitude, location.longitude, location.elevation_m, hot
        )
        return {h: beam_reaches(point, positions[h][0], positions[h][1]) for h in hot}

    # --- rain --------------------------------------------------------------------------------

    async def _infer_rain(self, location: Location, now: datetime) -> None:
        """One inferred rain event per exposed outdoor plant per local date, when the measured
        rain of the last 24 hours (ending at the newest measured hour) is at least 2 mm. Only rain
        after the plant's unbroken run of outdoor placements began counts: a plant moved outdoors
        this morning did not see last night's rain, but editing its spot or height starts no new
        run. Inert while no active plant is outdoor. Never a reading, a watering or a care entry;
        a forecast creates nothing."""
        plants = [p for p in await self._inventory().plants() if p.outdoor]
        exposed = [p for p in plants if p.rain_exposed]
        if not exposed:
            return
        async with self._db.session() as session:
            period_end = await store.newest_measured_hour(session, location.id, now)
            if period_end is None:
                return
            window = await store.hourly_rows(
                session, location.id, period_end - C.RAIN_WINDOW, period_end, forecast=False
            )
        day = local_date(period_end, ZoneInfo(location.time_zone))
        for plant in exposed:
            since = await self._outdoor_since(plant, period_end - C.RAIN_WINDOW)
            # the hour the plant arrived in counts in full (accepted: data is hourly)
            total = rules.rain_total(window, period_end, since=since)
            if round(total, 3) < DEFAULTS.rain_event_mm:
                continue
            try:
                await self._care().record_environment_event(
                    SYSTEM,
                    plant.id,
                    EnvironmentKind.rain,
                    amount_mm=round(total, 2),
                    period_start=since,
                    period_end=period_end,
                    dedupe_key=f"rain:{plant.id}:{day.isoformat()}",
                )
            except NotFound:
                continue  # the plant was purged since the list was read

    async def _outdoor_since(self, plant: Plant, window_start: datetime) -> datetime:
        """Start of the plant's unbroken run of outdoor placements, but never before the window:
        walk back from the current placement while the placement's room is outdoor. Spot and height
        edits append rows in the same room, so they do not break the run; an indoor row does."""
        inventory = self._inventory()
        rows = sorted(
            await inventory.placements(plant.id, since=window_start), key=lambda p: p.effective_from
        )
        outdoor: dict[int, bool] = {}
        since = window_start
        for placement in reversed(rows):
            room_id = int(placement.room_id)
            if room_id not in outdoor:
                outdoor[room_id] = (await inventory.room(placement.room_id)).outdoor is not None
            if not outdoor[room_id]:
                break
            since = placement.effective_from
        return max(window_start, since)

    # --- archive -----------------------------------------------------------------------------

    async def archive_job(self) -> None:
        """Fetch the missing archive years, oldest first, one request each; each year is stored in
        one transaction, so a failure leaves finished years in place and the next run resumes. The
        transaction that completes the set drops older years and emits `archive_revised` once."""
        location = await self._household().location()
        if location is None:
            return
        now = self._clock.now()
        latest = rules.latest_complete_year(local_date(now, ZoneInfo(location.time_zone)))
        target = rules.archive_years(latest)
        async with self._db.session() as session:
            held = set(await store.archive_years_held(session, location.id))
            retry_after = await self._retry_after(session, location.id)
        missing = [y for y in target if y not in held]
        if missing and (retry_after is None or now >= retry_after):
            for year in missing:
                if not await self._fetch_year(
                    location, year, last=year == missing[-1], target=target, now=now
                ):
                    return
        for year in (*target, now.year):
            await self.sun.ensure_stored(
                location.id, location.latitude, location.longitude, location.elevation_m, year
            )

    async def _fetch_year(
        self, location: Location, year: int, *, last: bool, target: tuple[int, ...], now: datetime
    ) -> bool:
        try:
            rows = parse_archive(
                await self._client.archive(
                    location.latitude, location.longitude, date(year, 1, 1), date(year, 12, 31)
                )
            )
            rows = _check_year(year, rows)
        except (OpenMeteoError, httpx.HTTPError, OSError) as exc:  # any bad reply backs off
            logger.warning("archive year not fetched", extra={"year": year, "error": str(exc)})
            async with self._db.transaction() as session:
                failures = await self._failures(session, location.id) + 1
                until = self._clock.now() + rules.retry_delay(failures)
                await self._state.set(
                    session,
                    ARCHIVE_RETRY,
                    {"location_id": location.id, "until": until.isoformat(), "failures": failures},
                )
            return False
        async with self._db.transaction() as session:
            await store.put_archive_year(session, location.id, rows)
            await self._state.delete(session, ARCHIVE_RETRY)
            # keep only the newest complete years: an interrupted roll never holds a fourth
            held = await store.archive_years_held(session, location.id)
            keep_from = (
                target[0]
                if last
                else held[-C.ARCHIVE_YEARS]
                if len(held) > C.ARCHIVE_YEARS
                else None
            )
            if keep_from is not None:
                await store.drop_archive_years_before(session, location.id, keep_from)
                await store.drop_sun_years_before(session, location.id, keep_from)
            if last:
                await self._events.emit(
                    session,
                    ArchiveRevisedEvent(
                        location_id=location.id,
                        revision=target[-1],
                        first_year=target[0],
                        last_year=target[-1],
                        occurred_at=self._clock.now(),
                    ),
                )
        self._means.clear()
        return True

    async def _failures(self, session: AsyncSession, location_id: int) -> int:
        """Consecutive failed archive fetches so far (a success deletes the state)."""
        value = await self._state.get(session, ARCHIVE_RETRY)
        if isinstance(value, dict) and value.get("location_id") == location_id:
            failures = value.get("failures", 1)
            return failures if isinstance(failures, int) else 1
        return 0

    async def _retry_after(self, session: AsyncSession, location_id: int) -> datetime | None:
        value = await self._state.get(session, ARCHIVE_RETRY)
        if isinstance(value, dict) and value.get("location_id") == location_id:
            until = value.get("until")
            return datetime.fromisoformat(until) if isinstance(until, str) else None
        return None

    # --- events ------------------------------------------------------------------------------

    async def on_location_changed(self, event: LocationChangedEvent) -> None:
        """A location set, replaced or cleared resets the sync clock; the archive job starts the
        archive for a new location on its next run. Safe to repeat."""
        async with self._db.transaction() as session:
            await self._state.delete(session, LAST_SYNC)
            await self._state.delete(session, ARCHIVE_RETRY)

    async def on_placement_changed(self, event: PlacementChangedEvent) -> None:
        """A plant placed outdoors needs a fresh forecast for its alerts: sync, which makes no
        request when the last sync is under 3 h old. Indoor placements do nothing."""
        if not event.outdoor:
            return
        try:
            await self.sync()
        except NotAvailable as exc:
            logger.warning(
                "sync after outdoor placement failed", extra={"reason": exc.reason.value}
            )


def _mean_temperature(rows: list[WeatherHour]) -> float:
    temps = [h.temperature_c for h in rows if h.temperature_c is not None]
    return sum(temps) / len(temps)


def _check_year(year: int, rows: list[ArchiveHour]) -> list[ArchiveHour]:
    """A year is stored whole or not at all: every hour present and consecutive. Hours without
    radiation are left out as gaps (never filled) while they stay within 1% of the year; more than
    that is a failed fetch. Returns the rows to store."""
    n = rules.year_hour_count(year)
    if len(rows) != n or rows[0].hour_end != year_start(year):
        raise OpenMeteoError("archive year is incomplete")
    if rows[-1].hour_end != year_start(year) + (n - 1) * rules.HOUR:
        raise OpenMeteoError("archive year has gaps")
    known = [r for r in rows if None not in (r.beam_horizontal, r.dni, r.dhi, r.ghi)]
    gaps = n - len(known)
    if gaps > rules.max_gap_hours(year):
        raise OpenMeteoError("archive year has too much missing radiation")
    if gaps:
        logger.warning(
            "archive year has radiation gaps", extra={"year": year, "gap_hours": gaps, "hours": n}
        )
    return known

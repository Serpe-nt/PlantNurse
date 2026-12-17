"""The Light implementation (T27): table caches, stored daily light with dated placement, monthly
profiles, verdicts and the light basis for standing risks, the outlook, and room heatmaps as a
background job. Pure calculations are T11's and T15's; weather and sun positions are T20's; plants,
rooms and placements come through Inventory."""

from __future__ import annotations

import asyncio
import logging
import math
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from plantnurse import light
from plantnurse.clock import Clock, local_date, local_to_utc
from plantnurse.domain.enums import (
    HeatmapState,
    LightClass,
    RoomKind,
    SunTolerance,
    UnavailableReason,
)
from plantnurse.domain.errors import NotAvailable, NotFound, ValidationFailed
from plantnurse.domain.events import (
    ArchiveRevisedEvent,
    LightUpdatedEvent,
    LocationChangedEvent,
    PlacementChangedEvent,
    PlantArchivedEvent,
    PlantPurgedEvent,
    PlantRestoredEvent,
    RoomChangedEvent,
    RoomCreatedEvent,
)
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.light_weather import (
    ClassThresholds,
    DailyLight,
    ExceedanceHours,
    HeatmapComputing,
    HeatmapNotAvailable,
    HeatmapReady,
    HeatmapResult,
    HeatmapView,
    LightOutlook,
    LightRiskBasis,
    LightRun,
    LightVerdict,
    MonthlyProfile,
    RatedSpot,
    RecentLight,
    SpotComparison,
    SpotLight,
    SuitableSpots,
    SunPath,
    SunSample,
    validate_position,
)
from plantnurse.domain.services import (
    Household,
    Inventory,
    Location,
    Placement,
    Plant,
    Room,
)
from plantnurse.events import EventBus
from plantnurse.light import integration as li
from plantnurse.light.integration import constants as integration_constants
from plantnurse.weather.pipeline import constants as K
from plantnurse.weather.pipeline import heatmaps, store, sunpath, verdicts
from plantnurse.weather.pipeline.geometry import (
    PlantGeometry,
    candidate_spots,
    heatmap_key,
    light_room,
    outdoor_spot_point,
    plant_geometry,
    room_frame,
)
from plantnurse.weather.pipeline.profiles import Profiles, StoredProfile, to_dto
from plantnurse.weather.pipeline.radiation import ArchiveState, WeatherInputs
from plantnurse.weather.pipeline.tables import Db, TableCache
from plantnurse.weather.sun import SunPositions as StoredSun

logger = logging.getLogger(__name__)

_POSITION_FIELDS = {"x_m": "x", "y_m": "y", "canopy_height_m": "height_m"}


@dataclass(frozen=True)
class _Ctx:
    """A plant with a position, in its room, at the household location."""

    location: Location
    plant: Plant
    placement: Placement
    room: Room
    geo: PlantGeometry


class LightService:
    """Implements `plantnurse.domain.light_weather.Light`."""

    def __init__(
        self,
        *,
        db: Db,
        clock: Clock,
        events: EventBus,
        household: Callable[[], Household],
        inventory: Callable[[], Inventory],
        sun: StoredSun,
        sync: Callable[[], Awaitable[object]],
    ) -> None:
        self._db = db
        self._clock = clock
        self._events = events
        self._household = household
        self._inventory = inventory
        self._sync = sync
        self.tables = TableCache(db, clock)
        self.inputs = WeatherInputs(db, sun)
        self.profiles = Profiles(db, clock, events, self.tables, self.inputs)
        self._daily_lock = asyncio.Lock()
        self._queue_lock = asyncio.Lock()
        self._scanned = False
        self._decoded: OrderedDict[tuple[int, str], HeatmapResult] = OrderedDict()

    # --- small helpers -----------------------------------------------------------------------

    def thresholds(self, light_class: LightClass) -> ClassThresholds:
        return li.class_thresholds(light_class)

    async def _location(self) -> Location:
        location = await self._household().location()
        if location is None:
            raise NotAvailable(UnavailableReason.no_location)
        return location

    def _today(self, location: Location) -> date:
        return local_date(self._clock.now(), ZoneInfo(location.time_zone))

    async def _ctx(self, plant_id: PlantId) -> _Ctx:
        location = await self._location()
        inventory = self._inventory()
        plant = await inventory.plant(plant_id)
        placement = plant.placement
        if placement is None:
            raise NotAvailable(UnavailableReason.no_placement)
        room = await inventory.room(placement.room_id)
        geo = plant_geometry(room, placement)
        if geo is None:
            raise NotAvailable(UnavailableReason.no_placement)
        return _Ctx(location, plant, placement, room, geo)

    async def _profile(self, ctx: _Ctx) -> tuple[StoredProfile, ArchiveState]:
        """The plant's monthly profile at its current geometry, built on read when its key has none.
        An archived plant is answered from what is stored; nothing new is computed for it."""
        state = await self.inputs.archive_state(ctx.location)
        if state is None:
            raise NotAvailable(UnavailableReason.not_computed)
        if ctx.plant.archived_at is not None:
            found = await self.profiles.stored(ctx.geo, ctx.location, state)
            if found is None:
                raise NotAvailable(UnavailableReason.not_computed)
            return found, state
        profile = await self.profiles.profile(
            ctx.geo,
            ctx.location,
            state,
            plant_id=ctx.plant.id,
            room_id=ctx.room.id,
            announce=self._today(ctx.location),
        )
        return profile, state

    # --- daily light -------------------------------------------------------------------------

    async def compute_light(self, local_date: date) -> LightRun:
        location = await self._household().location()
        if location is None:
            return LightRun(local_date=local_date, written=(), skipped=())
        zone = ZoneInfo(location.time_zone)
        if local_date >= self._today(location):
            raise ValidationFailed("local_date", "not_past")
        async with self._daily_lock:
            return await self._compute_day(location, zone, local_date)

    async def _compute_day(self, location: Location, zone: ZoneInfo, day: date) -> LightRun:
        inventory = self._inventory()
        plants = await inventory.plants()  # archived plants are not computed
        async with self._db.session() as session:
            stored = await store.stored_daily_plants(session, day)
        todo = [p for p in plants if p.id not in stored]
        everyone = tuple(sorted(p.id for p in plants))
        written: list[PlantId] = []
        if todo:
            start = local_to_utc(day, time(0), zone)
            end = local_to_utc(day + timedelta(days=1), time(0), zone)
            # a sub-step belongs to the date of its midpoint, so the hour after the day may hold some
            sub = await self.inputs.hours(location, start, end + timedelta(hours=1))
            if sub is not None:
                jobs: list[tuple[PlantId, list[li.GeometryInterval]]] = []
                rooms: dict[RoomId, Room] = {}
                for plant in todo:
                    intervals = await self._intervals(plant, start, end, rooms)
                    if intervals:
                        jobs.append((plant.id, intervals))
                results = await asyncio.to_thread(
                    self._day_results, sub, jobs, location.time_zone, day
                )
                written = await self._store_days(day, results)
        done = set(written)
        return LightRun(
            local_date=day,
            written=tuple(sorted(done)),
            skipped=tuple(p for p in everyone if p not in done),
        )

    @staticmethod
    def _day_results(
        sub: li.SubstepRadiation,
        jobs: Sequence[tuple[PlantId, list[li.GeometryInterval]]],
        time_zone: str,
        day: date,
    ) -> dict[PlantId, li.DayResult]:
        out: dict[PlantId, li.DayResult] = {}
        for plant_id, intervals in jobs:
            for result in li.daily_light(sub, intervals, time_zone):
                if result.local_date == day and result.complete:
                    out[plant_id] = result
        return out

    async def _intervals(
        self, plant: Plant, start: datetime, end: datetime, rooms: dict[RoomId, Room]
    ) -> list[li.GeometryInterval]:
        """The placements in effect over the day, each with its tables: a move in the middle of the
        day switches geometry at the move. A stretch without a position has no interval, so the day
        is incomplete and is not stored."""
        inventory = self._inventory()
        pad = timedelta(days=K.INTERVAL_PAD_DAYS)
        lo, hi = start - pad, end + pad
        rows = sorted(
            await inventory.placements(plant.id, since=start),
            key=lambda p: (p.effective_from, p.id),
        )
        out: list[li.GeometryInterval] = []
        for i, placement in enumerate(rows):
            until = rows[i + 1].effective_from if i + 1 < len(rows) else hi
            s, e = max(placement.effective_from, lo), min(until, hi)
            if e <= s:
                continue
            room = rooms.get(placement.room_id)
            if room is None:
                try:
                    room = rooms[placement.room_id] = await inventory.room(placement.room_id)
                except NotFound:
                    continue
            try:
                geo = plant_geometry(room, placement)
                if geo is None:
                    continue
                plant_table, room_table = await self.tables.tables_of(geo, plant.id, room.id)
            except ValidationFailed as exc:
                # a placement outside its room (stranded by an old room edit) must not stop the
                # other plants; the stretch has no interval, so this plant's day stays incomplete
                logger.warning(
                    "plant %s has an invalid placement: %s %s", int(plant.id), exc.field, exc.reason
                )
                continue
            out.append(li.GeometryInterval(s, e, plant_table, room_table))
        return out

    async def _store_days(self, day: date, results: dict[PlantId, li.DayResult]) -> list[PlantId]:
        now = self._clock.now()
        written: list[PlantId] = []
        async with self._db.transaction() as session:
            for plant_id, r in sorted(results.items()):
                value = DailyLight(
                    plant_id=plant_id,
                    local_date=day,
                    dli_level=r.dli_level,
                    dli_tilted=r.dli_tilted,
                    beam=r.beam,
                    sky=r.sky,
                    ground=r.ground,
                    reflected=r.reflected,
                    direct_sun_hours=r.direct_sun_hours,
                    peak_umol=r.peak_umol,
                    exceedance=ExceedanceHours(
                        above_300=r.exceedance[0],
                        above_500=r.exceedance[1],
                        above_800=r.exceedance[2],
                    ),
                    geometry_hashes=r.geometry_hashes,
                    model_key=r.model_key,
                )
                if await store.put_daily(session, value, now):
                    written.append(plant_id)
            if written:
                await self._events.emit(
                    session,
                    LightUpdatedEvent(plant_ids=tuple(written), local_date=day, occurred_at=now),
                )
        return written

    async def compute_yesterday(self) -> tuple[LightRun, ...]:
        """Weather sync (not forced), then every date from five days ago through yesterday on which
        some active plant has no stored value, oldest first."""
        location = await self._household().location()
        if location is None:
            return ()
        try:
            await self._sync()
        except NotAvailable:
            logger.warning("weather sync before light for yesterday was not available")
        today = self._today(location)
        plants = await self._inventory().plants()
        runs: list[LightRun] = []
        for back in range(K.YESTERDAY_LOOKBACK_DAYS, 0, -1):
            day = today - timedelta(days=back)
            async with self._db.session() as session:
                stored = await store.stored_daily_plants(session, day)
            if any(p.id not in stored for p in plants):
                runs.append(await self.compute_light(day))
        return tuple(runs)

    async def forecast_light(self, local_date: date) -> dict[PlantId, li.DayResult]:
        """Today's and tomorrow's light from forecast hours; stores nothing (package-internal)."""
        location = await self._location()
        zone = ZoneInfo(location.time_zone)
        if local_date < self._today(location):
            raise ValidationFailed("local_date", "past")
        start = local_to_utc(local_date, time(0), zone)
        end = local_to_utc(local_date + timedelta(days=1), time(0), zone)
        sub = await self.inputs.hours(
            location, start, end + timedelta(hours=1), include_forecast=True
        )
        if sub is None:
            return {}
        rooms: dict[RoomId, Room] = {}
        jobs = []
        for plant in await self._inventory().plants():
            intervals = await self._intervals(plant, start, end, rooms)
            if intervals:
                jobs.append((plant.id, intervals))
        return await asyncio.to_thread(self._day_results, sub, jobs, location.time_zone, local_date)

    async def recent_light(
        self, plant_id: PlantId, light_class: LightClass, days: int = 7
    ) -> RecentLight:
        ctx = await self._ctx(plant_id)
        if not 1 <= days <= K.RECENT_DAYS_MAX:
            raise ValidationFailed("days", "out_of_range")
        async with self._db.session() as session:
            rows = await store.recent_daily(session, plant_id, self._today(ctx.location), days)
        mean = sum(r.dli_level for r in rows) / len(rows) if rows else None
        return RecentLight(
            plant_id=plant_id,
            thresholds=li.class_thresholds(light_class),
            days=rows,
            mean_dli_level=mean,
        )

    # --- profiles, verdicts, risk basis, outlook ---------------------------------------------

    async def monthly_profile(self, plant_id: PlantId) -> MonthlyProfile:
        ctx = await self._ctx(plant_id)
        profile, state = await self._profile(ctx)
        return to_dto(plant_id, profile, state, ctx.placement.height_source)

    async def light_verdict(
        self, plant_id: PlantId, light_class: LightClass, sun_tolerance: SunTolerance
    ) -> LightVerdict:
        ctx = await self._ctx(plant_id)
        profile, state = await self._profile(ctx)
        by_month = profile.by_month
        month = self._today(ctx.location).month
        this = by_month[month].exceedance
        days, previous = await self._move_inputs(ctx, state, sun_tolerance, month, this)
        scorch = li.scorch(
            sun_tolerance,
            this,
            last_month=by_month[verdicts.previous_month(month)].exceedance,
            days_since_move=days,
            previous_spot_this_month=previous,
        )
        return verdicts.verdict_dto(
            plant_id,
            light_class,
            sun_tolerance,
            by_month,
            month,
            scorch,
            ctx.placement.height_source,
        )

    async def _move_inputs(
        self,
        ctx: _Ctx,
        state: ArchiveState,
        tolerance: SunTolerance,
        month: int,
        this: tuple[float, float, float],
    ) -> tuple[int | None, tuple[float, float, float] | None]:
        """Days since the placement last changed, and this month's exceedance at the previous spot,
        which is read (and its profile built) only when the move can matter: within 21 days and with
        the intensity condition already met."""
        rows = sorted(
            await self._inventory().placements(ctx.plant.id),
            key=lambda p: (p.effective_from, p.id),
        )
        if len(rows) < 2:
            return None, None
        current, before = rows[-1], rows[-2]
        age = max(self._clock.now() - current.effective_from, timedelta(0))
        days = math.ceil(age.total_seconds() / 86400)
        if days > integration_constants.SCORCH_MOVE_WINDOW_DAYS:
            return days, None
        hours = li.exceedance_at(this, tolerance)
        if hours is None or hours < integration_constants.SCORCH_MIN_EXCEEDANCE_H:
            return days, None
        try:
            room = await self._inventory().room(before.room_id)
        except NotFound:
            return days, None
        geo = plant_geometry(room, before)
        if geo is None:
            return days, None
        if ctx.plant.archived_at is not None:  # rule 22: archived plants compute nothing new
            found = await self.profiles.stored(geo, ctx.location, state)
            return days, None if found is None else found.by_month[month].exceedance
        profile = await self.profiles.profile(
            geo, ctx.location, state, plant_id=ctx.plant.id, room_id=room.id
        )
        return days, profile.by_month[month].exceedance

    async def light_risk_basis(
        self, plant_id: PlantId, light_class: LightClass, sun_tolerance: SunTolerance
    ) -> LightRiskBasis:
        return verdicts.risk_basis(await self.light_verdict(plant_id, light_class, sun_tolerance))

    async def outlook(
        self, plant_id: PlantId, light_class: LightClass, sun_tolerance: SunTolerance
    ) -> LightOutlook:
        ctx = await self._ctx(plant_id)
        profile, _ = await self._profile(ctx)
        return verdicts.outlook_dto(
            plant_id, light_class, sun_tolerance, profile.by_month, self._today(ctx.location)
        )

    # --- heatmaps ----------------------------------------------------------------------------

    async def _indoor_room(self, room_id: RoomId) -> Room:
        room = await self._inventory().room(room_id)
        if room.kind is RoomKind.outdoor:
            raise ValidationFailed("room_id", "outdoor_room")
        return room

    async def _room_plants(self, room: Room) -> list[tuple[PlantId, float, float]]:
        """Active plants whose current placement is in the room and has a position."""
        out = []
        for p in await self._inventory().plants(room_id=room.id):
            pl = p.placement
            if (
                pl is not None
                and pl.room_id == room.id
                and pl.x_m is not None
                and pl.y_m is not None
            ):
                out.append((p.id, pl.x_m, pl.y_m))
        return out

    async def _key(
        self,
        room: Room,
        location: Location,
        plants: Sequence[tuple[PlantId, float, float]] | None = None,
    ) -> str:
        state = await self.inputs.archive_state(location)
        if plants is None:
            plants = await self._room_plants(room)
        return heatmap_key(
            room,
            light.room_hash(light_room(room)),
            plants,
            location,
            None if state is None else state.revision,
            li.model_key(),
        )

    async def request_heatmap(self, room_id: RoomId) -> bool:
        room = await self._indoor_room(room_id)
        location = await self._location()
        return await self._queue(room, location, trigger=False)

    async def _queue(self, room: Room, location: Location, *, trigger: bool) -> bool:
        key = await self._key(room, location)
        async with self._db.transaction() as session:
            return await store.queue_job(session, room.id, key, self._clock.now(), trigger=trigger)

    async def _trigger_rooms(self, room_ids: Sequence[RoomId] | None = None) -> None:
        """Queue (or mark for rerun) the heatmap of each indoor room for its current key. With no
        list: every room. Does nothing without a location."""
        location = await self._household().location()
        if location is None:
            return
        inventory = self._inventory()
        rooms: list[Room]
        if room_ids is None:
            rooms = list(await inventory.rooms())
        else:
            rooms = []
            for rid in dict.fromkeys(room_ids):
                try:
                    rooms.append(await inventory.room(rid))
                except NotFound:
                    continue
        for room in rooms:
            if room.kind is RoomKind.indoor:
                await self._queue(room, location, trigger=True)

    def _decode(self, room_id: RoomId, key: str, blob: bytes) -> HeatmapResult:
        found = self._decoded.get((int(room_id), key))
        if found is None:
            found = heatmaps.decode(blob)
            self._decoded[(int(room_id), key)] = found
            while len(self._decoded) > K.HEATMAP_CACHE_SIZE:
                self._decoded.popitem(last=False)
        return found

    async def heatmap(self, room_id: RoomId) -> HeatmapView:
        """No side effects."""
        room = await self._indoor_room(room_id)
        location = await self._household().location()
        if location is None:
            return HeatmapNotAvailable(reason=UnavailableReason.no_location)
        key = await self._key(room, location)
        async with self._db.session() as session:
            rows = await store.jobs_of(session, room_id)
        current = next((r for r in rows if r.key == key and r.state is HeatmapState.complete), None)
        if current is not None and current.result is not None:
            return HeatmapReady(result=self._decode(room_id, key, current.result))
        if any(r.state in store.JOB_STATES for r in rows):
            older = store.latest_complete(rows, not_key=key)
            previous = (
                None
                if older is None or older.result is None
                else self._decode(room_id, older.key, older.result)
            )
            return HeatmapComputing(previous=previous)
        return HeatmapNotAvailable(reason=UnavailableReason.not_computed)

    async def _latest_result(
        self, room: Room, location: Location
    ) -> tuple[HeatmapResult, bool] | None:
        """The room's result for the current key, else the latest older one (stale)."""
        key = await self._key(room, location)
        async with self._db.session() as session:
            rows = await store.jobs_of(session, room.id)
        current = next((r for r in rows if r.key == key and r.state is HeatmapState.complete), None)
        row = current or store.latest_complete(rows)
        if row is None or row.result is None:
            return None
        return self._decode(room.id, row.key, row.result), current is None

    async def process_heatmap_queue(self) -> RoomId | None:
        """Compute the oldest queued room whose archive is complete; at most one room per run."""
        location = await self._household().location()
        if location is None:
            return None
        async with self._queue_lock:
            if not self._scanned:
                await self._scan_stale()
                self._scanned = True
            state = await self.inputs.archive_state(location)
            if state is None:
                return None
            claimed = await self._claim(location)
            if claimed is None:
                return None
            room, plants, key, row_id = claimed
            try:
                result = await self._compute_heatmap(room, plants, key, location, state)
            except Exception as exc:  # a failed job is marked and logged; the queue goes on
                logger.error(
                    "heatmap job failed",
                    extra={"room_id": int(room.id), "error": type(exc).__name__},
                )
                rerun = await self._finish_job(row_id, HeatmapState.failed)
                if rerun:  # a trigger that arrived during the run is kept despite the failure
                    await self._trigger_rooms([room.id])
                return None
            rerun = await self._finish_job(row_id, HeatmapState.complete, heatmaps.encode(result))
            if rerun:
                await self._trigger_rooms([room.id])
            return room.id

    async def _finish_job(
        self, row_id: int, state: HeatmapState, result: bytes | None = None
    ) -> bool:
        try:
            async with self._db.transaction() as session:
                return await store.finish_job(session, row_id, state, self._clock.now(), result)
        except Exception:
            self._scanned = False  # the row stays running: the next run requeues it
            raise

    async def _scan_stale(self) -> None:
        """First run after a start: a job left running died with the old process, and a room whose
        latest result is of an older key (a version change) is queued again."""
        async with self._db.transaction() as session:
            await store.requeue_running(session)
        async with self._db.session() as session:
            with_results = await store.rooms_with_results(session)
        if with_results:
            await self._trigger_rooms(sorted(with_results))

    async def _claim(
        self, location: Location
    ) -> tuple[Room, list[tuple[PlantId, float, float]], str, int] | None:
        """Mark the oldest runnable queued job running, after bringing its key up to date."""
        inventory = self._inventory()
        async with self._db.session() as session:
            queued = await store.queued_jobs(session)
        for queued_row in queued:
            try:
                room = await inventory.room(RoomId(queued_row.room_id))
            except NotFound:
                continue  # the room is gone; the row goes with it by cascade
            if room.kind is not RoomKind.indoor:
                continue
            plants = await self._room_plants(room)
            key = await self._key(room, location, plants)
            async with self._db.transaction() as session:
                if await store.claim_job(session, queued_row.id, room.id, key, self._clock.now()):
                    return room, plants, key, queued_row.id
        return None

    async def _compute_heatmap(
        self,
        room: Room,
        plants: Sequence[tuple[PlantId, float, float]],
        key: str,
        location: Location,
        state: ArchiveState,
    ) -> HeatmapResult:
        lr = light_room(room)
        room_table = await self.tables.room_table(lr, light.room_hash(lr), room.id)
        archive = await self.inputs.archive(location, state)
        bins = await self.inputs.month_bins(archive, location.time_zone)
        candidates = candidate_spots(room, plants)
        return await asyncio.to_thread(
            heatmaps.compute_result,
            room.id,
            lr,
            room_table,
            candidates,
            bins,
            key=key,
            archive_revision=state.revision,
            now=self._clock.now(),
        )

    async def _rated(
        self, room: Room, location: Location, light_class: LightClass, tol: SunTolerance | None
    ) -> tuple[list[RatedSpot], bool] | None:
        found = await self._latest_result(room, location)
        if found is None:
            return None
        result, stale = found
        t = li.class_thresholds(light_class)
        month = self._today(location).month
        rated = [verdicts.rate_spot(room.id, s, t, tol, month) for s in result.spots]
        rated.sort(key=lambda r: -r.growing_season_dli)  # stable: ties keep the result's order
        return rated, stale

    async def suitable_spots(
        self, room_id: RoomId, light_class: LightClass, *, sun_tolerance: SunTolerance | None = None
    ) -> SuitableSpots:
        room = await self._indoor_room(room_id)
        location = await self._location()
        found = await self._rated(room, location, light_class, sun_tolerance)
        if found is None:
            async with self._db.session() as session:
                busy = await store.job_counts(session, room_id)
            raise NotAvailable(
                UnavailableReason.computing if busy else UnavailableReason.not_computed
            )
        return SuitableSpots(
            room_id=room_id,
            thresholds=li.class_thresholds(light_class),
            spots=tuple(found[0]),
            stale=found[1],
        )

    async def compare_spots(
        self,
        plant_id: PlantId,
        light_class: LightClass,
        *,
        sun_tolerance: SunTolerance | None = None,
    ) -> SpotComparison:
        ctx = await self._ctx(plant_id)
        if ctx.room.kind is RoomKind.outdoor:
            raise NotAvailable(UnavailableReason.outdoor)
        profile, _ = await self._profile(ctx)
        current = li.growing_season(profile.by_month).dli_level
        candidates: list[RatedSpot] = []
        without: list[RoomId] = []
        for room in await self._inventory().rooms():
            if room.kind is not RoomKind.indoor:
                continue
            found = await self._rated(room, ctx.location, light_class, sun_tolerance)
            if found is None:
                without.append(room.id)
                await self._queue(room, ctx.location, trigger=False)  # the only side effect
            else:
                candidates.extend(found[0])
        ranking = li.compare_spots(
            [
                *(li.SpotCandidate(str(i), r.growing_season_dli) for i, r in enumerate(candidates)),
                li.SpotCandidate("current", current),
            ],
            light_class,
        )
        ranked = sorted(candidates, key=lambda r: -r.growing_season_dli)
        return SpotComparison(
            plant_id=plant_id,
            thresholds=li.class_thresholds(light_class),
            current_dli=current,
            ranked=tuple(ranked),
            current_is_brightest=not any(
                r.growing_season_dli > current * K.BRIGHTEST_MARGIN for r in ranked
            ),
            any_reaches_survival=ranking.any_reaches_survival,
            any_reaches_good_growth=ranking.any_reaches_good_growth,
            rooms_without_heatmap=tuple(without),
        )

    # --- spots and the sun -------------------------------------------------------------------

    async def evaluate_spot(
        self,
        room_id: RoomId,
        x: float,
        y: float,
        height_m: float,
        month: int,
        *,
        on: date | None = None,
    ) -> SpotLight:
        location = await self._location()
        room = await self._inventory().room(room_id)
        if not 1 <= month <= 12:
            raise ValidationFailed("month", "out_of_range")
        try:
            validate_position(room_frame(room), x, y, height_m)
        except ValidationFailed as exc:
            raise ValidationFailed(_POSITION_FIELDS.get(exc.field, exc.field), exc.reason) from exc
        if on is not None and on.month != month:
            raise ValidationFailed("on", "month_mismatch")
        today = self._today(location)
        day = on or date(today.year, month, K.EVALUATE_SPOT_DAY)
        sun = sunpath.day_sun(location, day)
        if room.kind is RoomKind.outdoor:
            point = outdoor_spot_point(room, y, height_m)
            assert point is not None
            lit = sunpath.beam_reaches_outdoor(point, sun)
        else:
            lit = sunpath.beam_reaches_indoor(light_room(room), x, y, height_m, sun)
        times = [t for t, hit in zip(sun.times, lit, strict=True) if hit]
        noon = sunpath.sun_times(location, day).solar_noon
        dli: float | None = None
        sun_hours: float | None = None
        state = await self.inputs.archive_state(location)
        if state is not None:
            dli, sun_hours = await self._spot_month(location, state, room, x, y, height_m, month)
        return SpotLight(
            room_id=room_id,
            x=x,
            y=y,
            height_m=height_m,
            month=month,
            local_date=day,
            solar_noon_utc=noon,
            first_sun_utc=times[0] if times else None,
            last_sun_utc=times[-1] if times else None,
            beam_substeps=len(times),
            dli_level=dli,
            sun_hours=sun_hours,
        )

    async def _spot_month(
        self,
        location: Location,
        state: ArchiveState,
        room: Room,
        x: float,
        y: float,
        z: float,
        month: int,
    ) -> tuple[float, float]:
        """Month mean daily light and direct-sun hours of one point from the archive."""
        archive = await self.inputs.archive(location, state)
        if room.kind is RoomKind.indoor:
            lr = light_room(room)
            room_table = await self.tables.room_table(lr, light.room_hash(lr), room.id)
            bins = await self.inputs.month_bins(archive, location.time_zone)
            pm = await asyncio.to_thread(
                li.evaluate_points, lr, [(x, y, z)], bins, room_table=room_table
            )
            return float(pm.dli_level[0, month - 1]), float(pm.sun_hours[0, month - 1])
        point = outdoor_spot_point(room, y, z)
        assert point is not None
        geo = PlantGeometry(light.outdoor_hash(point), None, None, None, point)
        table = await self.tables.plant_table(geo)
        start, end = archive.interval
        means = await asyncio.to_thread(
            li.monthly_light,
            archive.sub,
            [li.GeometryInterval(start, end, table, None)],
            location.time_zone,
        )
        if month not in means:
            raise NotAvailable(UnavailableReason.not_computed)
        return means[month].dli_level, means[month].sun_hours

    async def sun_path(self, local_date: date) -> SunPath:
        location = await self._location()
        sun = sunpath.day_sun(location, local_date)
        times = sunpath.sun_times(location, local_date)
        samples = tuple(
            SunSample(at_utc=t, azimuth_deg=float(az), elevation_deg=float(el))
            for t, az, el in zip(sun.times, sun.azimuth_deg, sun.elevation_deg, strict=True)
            if el > 0.0
        )
        return SunPath(
            local_date=local_date,
            sunrise_utc=times.sunrise,
            sunset_utc=times.sunset,
            solar_noon_utc=times.solar_noon,
            max_elevation_deg=float(sun.elevation_deg.max()),
            samples=samples,
        )

    # --- events ------------------------------------------------------------------------------

    async def _ensure_plant_tables(self, plant: Plant) -> None:
        placement = plant.placement
        if placement is None:
            return
        try:
            room = await self._inventory().room(placement.room_id)
        except NotFound:
            return
        geo = plant_geometry(room, placement)
        if geo is not None:
            await self.tables.tables_of(geo, plant.id, room.id)

    async def on_room_changed(self, event: RoomCreatedEvent | RoomChangedEvent) -> None:
        """A room or window change: the room table, every plant table in the room, its heatmap.
        A change that leaves the geometry as it was (a rename) builds nothing."""
        inventory = self._inventory()
        try:
            room = await inventory.room(event.room_id)
        except NotFound:
            return
        for plant in await inventory.plants(room_id=room.id):
            await self._ensure_plant_tables(plant)
        await self._trigger_rooms([room.id])

    async def on_placement_changed(self, event: PlacementChangedEvent) -> None:
        """A move or a canopy change rebuilds that plant's table; the heatmaps of both rooms queue."""
        try:
            plant = await self._inventory().plant(event.plant_id)
        except NotFound:
            return
        await self._ensure_plant_tables(plant)
        await self._trigger_rooms([event.room_id, event.previous_room_id])

    async def on_plant_archived_or_restored(
        self, event: PlantArchivedEvent | PlantRestoredEvent
    ) -> None:
        try:
            plant = await self._inventory().plant(event.plant_id)
        except NotFound:
            return
        if plant.placement is not None:
            await self._trigger_rooms([plant.placement.room_id])

    async def on_plant_purged(self, event: PlantPurgedEvent) -> None:
        """Its placements are gone: every indoor room whose current key changed queues again."""
        await self._trigger_rooms()

    async def on_location_changed(self, event: LocationChangedEvent) -> None:
        await self._trigger_rooms()

    async def on_archive_revised(self, event: ArchiveRevisedEvent) -> None:
        await self._trigger_rooms()

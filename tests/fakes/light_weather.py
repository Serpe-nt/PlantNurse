"""FakeWeather and FakeLight (light-weather.md): in-memory, scripted, deterministic.

FakeWeather(clock)
    Test controls: `arrange` (a `FakeWeatherArrange`: set_location, clear_location, geocoder, hours,
    archive_ready, outdoor_plant, indoor_plant), `set_dark_months`, `script_rain`, `inject(exc)` (the next
    protocol call raises it), `service_down` (sync and search raise NotAvailable(service_unavailable)),
    `calls` (method name and arguments, in order), `rain_events` (what a sync recorded, by dedupe key).
    With no location every query raises NotAvailable(no_location).

FakeLight(clock, weather=None)
    The room frame is the contract's (rotation is the compass azimuth of the room's +y axis; walls by
    outward normal), the sun comes from pvlib, a beam reaches a point when the ray toward the sun passes
    the inner and the outer face of a window (open sky, no overhang), so the shared east/west fixture
    docs/contracts/fixtures/room_frame_east_west.json passes. Light values are a small deterministic model
    of window area, facing and distance, unless a plant is given `monthly_dli` (12 scripted values).
    Test controls: `arrange` (a `FakeLightArrange`: set_location, clear_location, room, plant, move,
    change_room, weather_ready), `inject(exc)`, `calls`. Heatmap jobs run only through
    `process_heatmap_queue`, and only once the archive is ready.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
from pvlib import solarposition

from plantnurse.clock import Clock, local_to_utc
from plantnurse.domain.canonical import content_hash
from plantnurse.domain.enums import (
    HeatmapSpotKind,
    HeightSource,
    LightBand,
    LightClass,
    RoomKind,
    ScorchTrigger,
    StandingRiskKind,
    SunTolerance,
    UnavailableReason,
    UrgentAlertKind,
    WeatherCondition,
)
from plantnurse.domain.errors import NotAvailable, NotFound, ValidationFailed
from plantnurse.domain.ids import LocationId, PlantId, RoomId, WindowId
from plantnurse.domain.light_weather import (
    ATTRIBUTION_COPERNICUS,
    ATTRIBUTION_OPEN_METEO,
    ClassThresholds,
    DailyLight,
    ExceedanceHours,
    GeocodeCandidate,
    HeatingSeason,
    HeatmapComputing,
    HeatmapNotAvailable,
    HeatmapReady,
    HeatmapResult,
    HeatmapSpot,
    HeatmapView,
    LightOutlook,
    LightRiskBasis,
    LightRun,
    LightVerdict,
    MonthLight,
    MonthlyProfile,
    OutdoorAlert,
    OutlookMonth,
    RatedSpot,
    RecentLight,
    RoomFrame,
    SpotComparison,
    SpotLight,
    SpotMonth,
    SuitableSpots,
    SunPath,
    SunSample,
    SyncResult,
    WeatherHour,
    WeatherSummary,
    WindowFrame,
    compass8,
    fallback_dark_months,
    light_band,
    sun_vector_room,
    validate_position,
    validate_room_geometry,
    wall_azimuth,
    window_span,
)

# survival / good growth, mol/m2/day (light-weather.md 3.4)
CLASS_THRESHOLDS: dict[LightClass, tuple[float, float]] = {
    LightClass.low_light: (0.5, 1.5),
    LightClass.medium: (1.0, 3.0),
    LightClass.bright_indirect: (2.0, 5.0),
    LightClass.some_direct_sun: (4.0, 8.0),
    LightClass.full_sun: (8.0, 15.0),
}
VERY_BRIGHT_FACTOR = 3.0
SCORCH_THRESHOLD_UMOL: dict[SunTolerance, float | None] = {
    SunTolerance.none: 300.0,
    SunTolerance.low: 500.0,
    SunTolerance.medium: 800.0,
    SunTolerance.high: None,
}
SYNC_MIN_AGE = timedelta(hours=3)
HEATING_HOURS = 120
HEATING_MEAN_C = 12.0
FROST_MARGIN_C = 2.0
HEAT_TEMP_C = 30.0
HEAT_DNI_WM2 = 600.0
GUST_MS = 16.67
ALERT_WINDOW = timedelta(hours=36)
URGENT_WITHIN = timedelta(hours=12)
ARCHIVE_REVISION = 2025
ARCHIVE_YEARS = (2023, 2025)
MODEL_KEY = "fake-light-model-1"
_SEASON = (
    0.35,
    0.5,
    0.8,
    1.1,
    1.4,
    1.6,
    1.55,
    1.3,
    0.95,
    0.6,
    0.38,
    0.3,
)  # relative light by month


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


# =================================================================================================
# Weather
# =================================================================================================
DEFAULT_LOCATION_ID = LocationId(1)


@dataclass
class Location:
    latitude: float
    longitude: float
    elevation_m: float
    time_zone: str
    location_id: LocationId = DEFAULT_LOCATION_ID

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.time_zone)


class FakeWeather:
    """In-memory Weather (see the module docstring)."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self.location: Location | None = None
        self.archive_is_ready = False
        self.service_down = False
        self.calls: list[tuple[str, tuple[object, ...]]] = []
        self.rain_events: dict[str, tuple[PlantId, float]] = {}
        self._hours: dict[datetime, WeatherHour] = {}
        self._geocoder: Sequence[GeocodeCandidate] | None = ()
        self._last_sync: datetime | None = None
        self._plants: dict[PlantId, tuple[bool, bool]] = {}  # outdoor, rain_exposed
        self._dark: tuple[int, ...] | None = None
        self._rain: list[tuple[PlantId, float, datetime]] = []
        self._inject: list[Exception] = []
        self.archive_mean_daily_shortwave = 2400.0  # W h/m2, the archive's mean day for any month
        self.arrange = FakeWeatherArrange(self)

    # -- controls
    def inject(self, exc: Exception) -> None:
        self._inject.append(exc)

    def set_dark_months(self, months: Sequence[int] | None) -> None:
        self._dark = None if months is None else tuple(months)

    def script_rain(self, plant_id: PlantId, amount_mm: float, period_end: datetime) -> None:
        self._rain.append((plant_id, amount_mm, period_end))

    def add_plant(self, plant_id: PlantId, *, outdoor: bool, rain_exposed: bool = False) -> None:
        self._plants[plant_id] = (outdoor, rain_exposed)

    def store(self, hours: Sequence[WeatherHour]) -> None:
        for h in hours:
            self._hours[_utc(h.hour_end)] = h

    # -- internals
    def _enter(self, name: str, *args: object) -> None:
        self.calls.append((name, args))
        if self._inject:
            raise self._inject.pop(0)

    def _need_location(self) -> Location:
        if self.location is None:
            raise NotAvailable(UnavailableReason.no_location)
        return self.location

    def _now(self) -> datetime:
        return self._clock.now()

    # -- protocol
    def attributions(self) -> tuple[str, str]:
        return (ATTRIBUTION_OPEN_METEO, ATTRIBUTION_COPERNICUS)

    async def search(self, text: str) -> tuple[GeocodeCandidate, ...]:
        self._enter("search", text)
        stripped = text.strip()
        if not stripped:
            raise ValidationFailed("text", "empty")
        if len(stripped) > 100:
            raise ValidationFailed("text", "too_long")
        if self._geocoder is None or self.service_down:
            raise NotAvailable(UnavailableReason.service_unavailable)
        return tuple(
            c.model_copy(
                update={"latitude": round(c.latitude, 2), "longitude": round(c.longitude, 2)}
            )
            for c in list(self._geocoder)[:5]
        )

    async def sync(self, *, force: bool = False) -> SyncResult:
        self._enter("sync", force)
        loc = self.location
        if loc is None:
            return SyncResult(location_id=None, requested=False, hours_written=0, synced_at=None)
        now = self._now()
        if not force and self._last_sync is not None and now - self._last_sync < SYNC_MIN_AGE:
            return SyncResult(
                location_id=loc.location_id,
                requested=False,
                hours_written=0,
                synced_at=self._last_sync,
            )
        if self.service_down:
            raise NotAvailable(UnavailableReason.service_unavailable)
        self._last_sync = now
        for plant_id, mm, period_end in self._rain:
            outdoor, exposed = self._plants.get(plant_id, (False, False))
            if outdoor and exposed and mm >= 2.0:
                key = f"rain:{plant_id}:{period_end.astimezone(loc.zone).date().isoformat()}"
                self.rain_events.setdefault(key, (plant_id, mm))  # a repeated key writes nothing
        return SyncResult(
            location_id=loc.location_id,
            requested=True,
            hours_written=len(self._hours),
            synced_at=now,
        )

    async def forecast(self, hours: int = 36) -> tuple[WeatherHour, ...]:
        self._enter("forecast", hours)
        self._need_location()
        if not 1 <= hours <= 72:
            raise ValidationFailed("hours", "out_of_range")
        now = self._now()
        end = now + timedelta(hours=hours)
        rows = [h for k, h in self._hours.items() if h.is_forecast and now < k <= end]
        return tuple(sorted(rows, key=lambda h: h.hour_end))

    async def measured(self, start: datetime, end: datetime) -> tuple[WeatherHour, ...]:
        self._enter("measured", start, end)
        self._need_location()
        if not start < end:
            raise ValidationFailed("start", "not_before_end")
        rows = [
            h for k, h in self._hours.items() if not h.is_forecast and _utc(start) < k <= _utc(end)
        ]
        return tuple(sorted(rows, key=lambda h: h.hour_end))

    async def summary(self, local_date: date) -> WeatherSummary:
        self._enter("summary", local_date)
        loc = self._need_location()
        start = local_to_utc(local_date, time(0), loc.zone)
        end = local_to_utc(local_date + timedelta(days=1), time(0), loc.zone)
        expected = int((end - start).total_seconds() // 3600)
        rows = [self._hours.get(start + timedelta(hours=i + 1)) for i in range(expected)]
        if any(r is None for r in rows):
            raise NotAvailable(UnavailableReason.not_computed)
        day = [r for r in rows if r is not None]
        daytime = [
            r
            for r in day
            if 6 <= (r.hour_end - timedelta(minutes=30)).astimezone(loc.zone).hour <= 18
        ] or day
        clouds = [r.cloud_cover for r in daytime if r.cloud_cover is not None]
        mean_cloud = sum(clouds) / len(clouds) if clouds else 0.0
        condition = (
            WeatherCondition.clear
            if mean_cloud < 25
            else WeatherCondition.partly_cloudy
            if mean_cloud < 70
            else WeatherCondition.overcast
        )
        temps = [r.temperature_c for r in day if r.temperature_c is not None]
        ratio: float | None = None
        low: bool | None = None
        if self.archive_is_ready:
            total = sum(r.shortwave_radiation or 0.0 for r in day)
            ratio = total / self.archive_mean_daily_shortwave
            low = ratio < 0.5
        return WeatherSummary(
            local_date=local_date,
            condition=condition,
            mean_daytime_cloud_cover=mean_cloud,
            max_temperature_c=max(temps) if temps else 0.0,
            min_temperature_c=min(temps) if temps else 0.0,
            precipitation_mm=sum(r.precipitation_mm or 0.0 for r in day),
            low_light_day=low,
            global_light_ratio=ratio,
            is_forecast=any(r.is_forecast for r in day),
        )

    async def dark_months(self) -> tuple[int, ...]:
        self._enter("dark_months")
        loc = self._need_location()
        if not self.archive_is_ready:
            raise NotAvailable(UnavailableReason.not_computed)
        return (
            self._dark
            if self._dark is not None
            else tuple(sorted(fallback_dark_months(loc.latitude)))
        )

    async def heating_season(self) -> HeatingSeason:
        self._enter("heating_season")
        self._need_location()
        now = self._now()
        rows = sorted(
            (
                h
                for k, h in self._hours.items()
                if not h.is_forecast and k <= now and h.temperature_c is not None
            ),
            key=lambda h: h.hour_end,
        )[-HEATING_HOURS:]
        if len(rows) < HEATING_HOURS:
            raise NotAvailable(UnavailableReason.not_computed)
        mean = sum(r.temperature_c or 0.0 for r in rows) / len(rows)
        return HeatingSeason(
            on=mean < HEATING_MEAN_C, mean_temperature_c=mean, until=rows[-1].hour_end
        )

    async def outdoor_alerts(
        self, plant_id: PlantId, min_temperature_c: float
    ) -> tuple[OutdoorAlert, ...]:
        self._enter("outdoor_alerts", plant_id, min_temperature_c)
        loc = self._need_location()
        if plant_id not in self._plants:
            raise NotFound("plant", plant_id)
        if not self._plants[plant_id][0]:
            return ()
        now = self._now()
        window = sorted(
            (h for k, h in self._hours.items() if h.is_forecast and now < k <= now + ALERT_WINDOW),
            key=lambda h: h.hour_end,
        )
        if not window:
            raise NotAvailable(UnavailableReason.not_computed)
        frost_limit = min_temperature_c + FROST_MARGIN_C
        found: list[tuple[UrgentAlertKind, WeatherHour, float, float]] = []
        temps = [h.temperature_c for h in window if h.temperature_c is not None]
        cold = [h for h in window if h.temperature_c is not None and h.temperature_c <= frost_limit]
        if cold:
            found.append((UrgentAlertKind.frost, cold[0], min(temps), frost_limit))
        hot = [
            h
            for h in window
            if (h.temperature_c or -99.0) >= HEAT_TEMP_C
            and (h.direct_normal_irradiance or 0.0) >= HEAT_DNI_WM2
        ]  # the beam is assumed to reach the plant (no position is modelled here)
        if hot:
            found.append(
                (
                    UrgentAlertKind.heat,
                    hot[0],
                    max(h.temperature_c or 0.0 for h in window),
                    HEAT_TEMP_C,
                )
            )
        gusty = [h for h in window if (h.wind_gusts_ms or 0.0) >= GUST_MS]
        if gusty:
            found.append(
                (
                    UrgentAlertKind.gust,
                    gusty[0],
                    max(h.wind_gusts_ms or 0.0 for h in window),
                    GUST_MS,
                )
            )
        alerts = []
        for kind, hour, value, threshold in found:
            local = (hour.hour_end - timedelta(minutes=30)).astimezone(loc.zone).date()
            alerts.append(
                OutdoorAlert(
                    plant_id=plant_id,
                    kind=kind,
                    urgent=hour.hour_end <= now + URGENT_WITHIN,
                    first_hour_end=hour.hour_end,
                    local_date=local,
                    value=value,
                    threshold=threshold,
                    key=f"{kind.value}:{plant_id}:{local.isoformat()}",
                )
            )
        return tuple(alerts)


class FakeWeatherArrange:
    """The WeatherArrange hooks of light-weather.md for the fake (scripts, no requests)."""

    def __init__(self, weather: FakeWeather) -> None:
        self._w = weather
        self._next_plant = 500

    async def set_location(
        self, latitude: float, longitude: float, elevation_m: float, time_zone: str
    ) -> None:
        self._w.location = Location(latitude, longitude, elevation_m, time_zone)
        self._w._last_sync = None  # a location change resets the sync clock

    async def clear_location(self) -> None:
        self._w.location = None
        self._w._last_sync = None

    def geocoder(self, candidates: Sequence[GeocodeCandidate] | None) -> None:
        self._w._geocoder = candidates

    async def hours(self, hours: Sequence[WeatherHour]) -> None:
        self._w.store(hours)

    async def archive_ready(self) -> None:
        self._w.archive_is_ready = True

    async def outdoor_plant(self, *, rain_exposed: bool = False) -> PlantId:
        self._next_plant += 1
        pid = PlantId(self._next_plant)
        self._w.add_plant(pid, outdoor=True, rain_exposed=rain_exposed)
        return pid

    async def indoor_plant(self) -> PlantId:
        self._next_plant += 1
        pid = PlantId(self._next_plant)
        self._w.add_plant(pid, outdoor=False)
        return pid


# =================================================================================================
# Light
# =================================================================================================
@dataclass
class _Room:
    frame: RoomFrame
    kind: RoomKind
    windows: list[tuple[WindowId, WindowFrame]]


@dataclass
class _Plant:
    room_id: RoomId
    x: float | None
    y: float | None
    canopy: float
    width: float
    monthly: tuple[float, ...] | None
    archived: bool = False
    moved_at: datetime | None = None
    previous_months: tuple[float, ...] | None = None
    height_source: HeightSource = HeightSource.default


def _facing_weight(azimuth: float) -> float:
    return 0.55 + 0.45 * math.cos(math.radians(azimuth - 180.0))  # south 1.0, north 0.1


def _distance_in(room: RoomFrame, window: WindowFrame, x: float, y: float) -> float:
    span = window_span(room, window)
    nx, ny = span.outward_normal
    return max(0.0, -((x - span.start[0]) * nx + (y - span.start[1]) * ny))


def _model_dli(room: _Room, x: float, y: float, z: float) -> tuple[float, ...]:
    """Deterministic monthly daily light at a point: window area, facing and distance."""
    if room.kind is RoomKind.outdoor:
        base = 6.0
    else:
        base = 0.15
        for _, w in room.windows:
            az = wall_azimuth(room.frame.rotation_deg, w.wall)
            base += (
                5.0
                * (w.width_m * w.height_m / 2.0)
                * _facing_weight(az)
                / (1.0 + 2.0 * _distance_in(room.frame, w, x, y))
            )
    return tuple(round(base * s * (0.9 + 0.1 * min(1.0, z / 1.2)), 6) for s in _SEASON)


def _month_light(month: int, dli: float) -> MonthLight:
    a300 = round(dli * 0.25, 6)
    return MonthLight(
        month=month,
        dli_level=dli,
        dli_tilted=round(dli * 1.15, 6),
        sun_hours=min(24.0, round(dli * 0.8, 6)),
        exceedance=ExceedanceHours(
            above_300=a300, above_500=round(a300 * 0.5, 6), above_800=round(a300 * 0.2, 6)
        ),
        max_peak_umol=round(dli * 60.0, 6),
    )


def _exceed(m: MonthLight, tolerance: SunTolerance) -> float | None:
    threshold = SCORCH_THRESHOLD_UMOL[tolerance]
    if threshold is None:
        return None
    return {
        300.0: m.exceedance.above_300,
        500.0: m.exceedance.above_500,
        800.0: m.exceedance.above_800,
    }[threshold]


def _brightest(months: Sequence[MonthLight]) -> tuple[int, ...]:
    ranked = sorted(months, key=lambda m: (-m.dli_level, m.month))[:6]
    return tuple(sorted(m.month for m in ranked))


def _growing_mean(values: Sequence[float]) -> float:
    ranked = sorted(enumerate(values, start=1), key=lambda p: (-p[1], p[0]))[:6]
    return sum(v for _, v in ranked) / 6.0


def _thresholds(light_class: LightClass) -> ClassThresholds:
    survival, good = CLASS_THRESHOLDS[light_class]
    return ClassThresholds(
        light_class=light_class,
        survival_min=survival,
        good_growth_min=good,
        very_bright_from=VERY_BRIGHT_FACTOR * good,
    )


def sun_positions(
    location: Location, instants: Sequence[datetime]
) -> tuple[list[float], list[float]]:
    """(azimuth, apparent elevation) per instant, from pvlib."""
    if not instants:
        return [], []
    idx = pd.DatetimeIndex(list(instants)).tz_convert("UTC")
    sp = solarposition.get_solarposition(
        idx, location.latitude, location.longitude, location.elevation_m
    )
    return [float(v) for v in sp["azimuth"]], [float(v) for v in sp["apparent_elevation"]]


def substep_midpoints(zone: ZoneInfo, day: date) -> list[datetime]:
    """Sub-step midpoints (5 min) of a household-local date, UTC, ascending (a DST day has 23 or 25 hours)."""
    start = local_to_utc(day, time(0), zone)
    end = local_to_utc(day + timedelta(days=1), time(0), zone)
    out: list[datetime] = []
    t = start + timedelta(seconds=150)
    while t < end:
        out.append(t)
        t += timedelta(minutes=5)
    return out


def _ray_through(
    room: RoomFrame,
    window: WindowFrame,
    p: tuple[float, float, float],
    s: tuple[float, float, float],
) -> bool:
    span = window_span(room, window)
    nx, ny = span.outward_normal
    ndot = nx * s[0] + ny * s[1]
    if ndot <= 1e-9:
        return False
    length = math.hypot(span.end[0] - span.start[0], span.end[1] - span.start[1])
    ux, uy = (span.end[0] - span.start[0]) / length, (span.end[1] - span.start[1]) / length
    for sx, sy in (span.start, span.outer_start):
        t = ((sx - p[0]) * nx + (sy - p[1]) * ny) / ndot
        if t <= 0:
            return False
        hx, hy, hz = p[0] + t * s[0], p[1] + t * s[1], p[2] + t * s[2]
        along = (hx - sx) * ux + (hy - sy) * uy
        if not (
            -1e-9 <= along <= length + 1e-9 and span.z_bottom - 1e-9 <= hz <= span.z_top + 1e-9
        ):
            return False
    return True


class FakeLight:
    """In-memory Light (see the module docstring)."""

    def __init__(self, clock: Clock, weather: FakeWeather | None = None) -> None:
        self._clock = clock
        self._weather = weather
        self._location: Location | None = None
        self.archive_is_ready = False
        self.measured_ready = False
        self.calls: list[tuple[str, tuple[object, ...]]] = []
        self._rooms: dict[RoomId, _Room] = {}
        self._plants: dict[PlantId, _Plant] = {}
        self._daily: dict[tuple[PlantId, date], DailyLight] = {}
        self._results: dict[RoomId, list[HeatmapResult]] = {}
        self._jobs: dict[RoomId, str] = {}
        self._inject: list[Exception] = []
        self._next_id = 100
        self.arrange = FakeLightArrange(self)

    # -- controls
    def inject(self, exc: Exception) -> None:
        self._inject.append(exc)

    @property
    def location(self) -> Location | None:
        return self._weather.location if self._weather is not None else self._location

    def _enter(self, name: str, *args: object) -> None:
        self.calls.append((name, args))
        if self._inject:
            raise self._inject.pop(0)

    def _need_location(self) -> Location:
        loc = self.location
        if loc is None:
            raise NotAvailable(UnavailableReason.no_location)
        return loc

    def _room(self, room_id: RoomId) -> _Room:
        room = self._rooms.get(room_id)
        if room is None:
            raise NotFound("room", room_id)
        return room

    def _local_now(self, loc: Location) -> datetime:
        return self._clock.now().astimezone(loc.zone)

    def _plant_ready(
        self, plant_id: PlantId, *, need_archive: bool
    ) -> tuple[Location, _Plant, _Room, tuple[float, float]]:
        loc = self._need_location()
        plant = self._plants.get(plant_id)
        if plant is None:
            raise NotFound("plant", plant_id)
        if plant.x is None or plant.y is None:
            raise NotAvailable(UnavailableReason.no_placement)
        room = self._room(plant.room_id)
        if need_archive and not self.archive_is_ready:
            raise NotAvailable(UnavailableReason.not_computed)
        return loc, plant, room, (plant.x, plant.y)

    def _plant_months(self, plant: _Plant, room: _Room) -> tuple[float, ...]:
        if plant.monthly is not None:
            return plant.monthly
        assert plant.x is not None and plant.y is not None
        return _model_dli(room, plant.x, plant.y, plant.canopy)

    def _geometry_hash(self, plant: _Plant, room: _Room) -> str:
        return content_hash(
            {
                "room": room.frame,
                "kind": room.kind,
                "windows": [w for _, w in room.windows],
                "x": plant.x,
                "y": plant.y,
                "canopy": plant.canopy,
            }
        )

    def _profile(
        self, plant_id: PlantId, loc: Location, plant: _Plant, room: _Room
    ) -> MonthlyProfile:
        dli = self._plant_months(plant, room)
        months = tuple(_month_light(m, v) for m, v in enumerate(dli, start=1))
        brightest = _brightest(months)
        chosen = [months[m - 1] for m in brightest]
        return MonthlyProfile(
            plant_id=plant_id,
            months=months,
            brightest_months=brightest,
            growing_season_dli=sum(m.dli_level for m in chosen) / 6.0,
            growing_season_tilted_dli=sum(m.dli_tilted for m in chosen) / 6.0,
            geometry_hash=self._geometry_hash(plant, room),
            location_id=loc.location_id,
            archive_revision=ARCHIVE_REVISION,
            archive_years=ARCHIVE_YEARS,
            model_key=MODEL_KEY,
            height_source=plant.height_source,
            computed_at=self._clock.now(),
        )

    # -- protocol: thresholds and daily light
    def thresholds(self, light_class: LightClass) -> ClassThresholds:
        return _thresholds(light_class)

    async def compute_light(self, local_date: date) -> LightRun:
        self._enter("compute_light", local_date)
        loc = self.location
        zone = loc.zone if loc is not None else ZoneInfo("UTC")
        if local_date >= self._clock.now().astimezone(zone).date():
            raise ValidationFailed("local_date", "not_in_the_past")
        if loc is None:
            return LightRun(local_date=local_date, written=(), skipped=())
        written: list[PlantId] = []
        skipped: list[PlantId] = []
        for pid, plant in sorted(self._plants.items()):
            if plant.archived or plant.x is None or plant.y is None:
                continue
            if (pid, local_date) in self._daily or not self.measured_ready:
                skipped.append(pid)
                continue
            room = self._room(plant.room_id)
            m = _month_light(
                local_date.month, self._plant_months(plant, room)[local_date.month - 1]
            )
            d = m.dli_level
            self._daily[(pid, local_date)] = DailyLight(
                plant_id=pid,
                local_date=local_date,
                dli_level=d,
                dli_tilted=m.dli_tilted,
                beam=round(d * 0.5, 6),
                sky=round(d * 0.3, 6),
                ground=round(d * 0.05, 6),
                reflected=round(d * 0.15, 6),
                direct_sun_hours=m.sun_hours,
                peak_umol=m.max_peak_umol,
                exceedance=m.exceedance,
                geometry_hashes=(self._geometry_hash(plant, room),),
                model_key=MODEL_KEY,
            )
            written.append(pid)
        return LightRun(local_date=local_date, written=tuple(written), skipped=tuple(skipped))

    async def compute_yesterday(self) -> tuple[LightRun, ...]:
        self._enter("compute_yesterday")
        if self._weather is not None:
            await self._weather.sync()
        loc = self.location
        zone = loc.zone if loc is not None else ZoneInfo("UTC")
        today = self._clock.now().astimezone(zone).date()
        runs = []
        for back in range(5, 0, -1):
            day = today - timedelta(days=back)
            missing = any(
                (pid, day) not in self._daily
                for pid, p in self._plants.items()
                if not p.archived and p.x is not None and p.y is not None
            )
            if missing:
                runs.append(await self.compute_light(day))
        return tuple(runs)

    # -- protocol: verdicts
    async def light_verdict(
        self, plant_id: PlantId, light_class: LightClass, sun_tolerance: SunTolerance
    ) -> LightVerdict:
        self._enter("light_verdict", plant_id, light_class, sun_tolerance)
        loc, plant, room, _ = self._plant_ready(plant_id, need_archive=True)
        profile = self._profile(plant_id, loc, plant, room)
        thresholds = _thresholds(light_class)
        cur = self._local_now(loc).month
        cur_m = profile.months[cur - 1]
        chosen = [profile.months[m - 1] for m in profile.brightest_months]
        trigger = self._scorch_trigger(plant, profile, cur, sun_tolerance)
        return LightVerdict(
            plant_id=plant_id,
            light_class=light_class,
            sun_tolerance=sun_tolerance,
            band=light_band(profile.growing_season_dli, thresholds),
            thresholds=thresholds,
            growing_season_dli=profile.growing_season_dli,
            growing_season_tilted_dli=profile.growing_season_tilted_dli,
            growing_season_sun_hours=sum(m.sun_hours for m in chosen) / 6.0,
            brightest_months=profile.brightest_months,
            current_month=cur,
            current_month_dli=cur_m.dli_level,
            current_month_tilted_dli=cur_m.dli_tilted,
            current_month_sun_hours=cur_m.sun_hours,
            scorch_risk=trigger is not None,
            scorch_trigger=trigger,
            scorch_threshold_umol=SCORCH_THRESHOLD_UMOL[sun_tolerance],
            current_exceedance_hours=_exceed(cur_m, sun_tolerance),
            height_source=profile.height_source,
        )

    def _scorch_trigger(
        self, plant: _Plant, profile: MonthlyProfile, cur: int, tolerance: SunTolerance
    ) -> ScorchTrigger | None:
        this = _exceed(profile.months[cur - 1], tolerance)
        if this is None or this < 1.0:
            return None
        loc = self.location
        assert loc is not None
        recently_moved = (
            plant.moved_at is not None
            and plant.previous_months is not None
            and self._clock.now() - plant.moved_at <= timedelta(days=21)
        )
        if recently_moved:
            assert plant.previous_months is not None
            before = _exceed(_month_light(cur, plant.previous_months[cur - 1]), tolerance)
            if before is not None and this > before:
                return ScorchTrigger.move
        last = _exceed(profile.months[(cur - 2) % 12], tolerance)
        if last is not None and last < 0.5:
            return ScorchTrigger.spring_rise
        return None

    async def light_risk_basis(
        self, plant_id: PlantId, light_class: LightClass, sun_tolerance: SunTolerance
    ) -> LightRiskBasis:
        self._enter("light_risk_basis", plant_id, light_class, sun_tolerance)
        verdict = await self.light_verdict(plant_id, light_class, sun_tolerance)
        risks: list[StandingRiskKind] = []
        if verdict.band is LightBand.too_dark:
            risks.append(StandingRiskKind.too_dark)
        if verdict.scorch_risk:
            risks.append(StandingRiskKind.scorch_risk)
        return LightRiskBasis(
            plant_id=plant_id,
            risks=tuple(risks),
            growing_season_dli=verdict.growing_season_dli,
            survival_min=verdict.thresholds.survival_min,
            scorch_trigger=verdict.scorch_trigger,
            current_exceedance_hours=verdict.current_exceedance_hours,
        )

    async def monthly_profile(self, plant_id: PlantId) -> MonthlyProfile:
        self._enter("monthly_profile", plant_id)
        loc, plant, room, _ = self._plant_ready(plant_id, need_archive=True)
        return self._profile(plant_id, loc, plant, room)

    async def recent_light(
        self, plant_id: PlantId, light_class: LightClass, days: int = 7
    ) -> RecentLight:
        self._enter("recent_light", plant_id, light_class, days)
        loc, _, _, _ = self._plant_ready(plant_id, need_archive=False)
        if not 1 <= days <= 31:
            raise ValidationFailed("days", "out_of_range")
        today = self._local_now(loc).date()
        stored = sorted(
            (d for (pid, day), d in self._daily.items() if pid == plant_id and day < today),
            key=lambda d: d.local_date,
        )[-days:]
        mean = sum(d.dli_level for d in stored) / len(stored) if stored else None
        return RecentLight(
            plant_id=plant_id,
            thresholds=_thresholds(light_class),
            days=tuple(stored),
            mean_dli_level=mean,
        )

    async def outlook(
        self, plant_id: PlantId, light_class: LightClass, sun_tolerance: SunTolerance
    ) -> LightOutlook:
        self._enter("outlook", plant_id, light_class, sun_tolerance)
        loc, plant, room, _ = self._plant_ready(plant_id, need_archive=True)
        profile = self._profile(plant_id, loc, plant, room)
        thresholds = _thresholds(light_class)
        now = self._local_now(loc)
        months = []
        for i in range(12):
            index = (now.month - 1 + i) % 12
            year = now.year + (now.month - 1 + i) // 12
            m = profile.months[index]
            before = profile.months[(index - 1) % 12]
            this_ex, before_ex = _exceed(m, sun_tolerance), _exceed(before, sun_tolerance)
            spring = (
                this_ex is not None and before_ex is not None and this_ex >= 1.0 and before_ex < 0.5
            )
            months.append(
                OutlookMonth(
                    year=year,
                    month=m.month,
                    dli_level=m.dli_level,
                    month_band=light_band(m.dli_level, thresholds),
                    sun_hours=m.sun_hours,
                    spring_rise_scorch=spring,
                )
            )
        return LightOutlook(
            plant_id=plant_id,
            light_class=light_class,
            sun_tolerance=sun_tolerance,
            months=tuple(months),
        )

    # -- protocol: heatmaps
    def _room_for_heatmap(self, room_id: RoomId) -> _Room:
        room = self._room(room_id)
        if room.kind is RoomKind.outdoor:
            raise ValidationFailed("room_id", "outdoor_room")
        return room

    def _current_key(self, room_id: RoomId, loc: Location) -> str:
        room = self._rooms[room_id]
        positions = sorted(
            (pid, p.x, p.y, p.canopy)
            for pid, p in self._plants.items()
            if p.room_id == room_id and not p.archived and p.x is not None and p.y is not None
        )
        return content_hash(
            {
                "room": room.frame,
                "windows": [w for _, w in room.windows],
                "plants": [list(t) for t in positions],
                "location": [loc.latitude, loc.longitude, loc.time_zone],
                "archive_revision": ARCHIVE_REVISION,
                "model_key": MODEL_KEY,
            }
        )

    def _queue(self, room_id: RoomId) -> None:
        room = self._rooms.get(room_id)
        if room is not None and room.kind is RoomKind.indoor:
            self._jobs.setdefault(room_id, "queued")

    def _complete_for(self, room_id: RoomId, key: str) -> HeatmapResult | None:
        return next((r for r in self._results.get(room_id, []) if r.key == key), None)

    async def request_heatmap(self, room_id: RoomId) -> bool:
        self._enter("request_heatmap", room_id)
        self._room_for_heatmap(room_id)
        loc = self._need_location()
        if (
            self._complete_for(room_id, self._current_key(room_id, loc)) is not None
            or room_id in self._jobs
        ):
            return False
        self._jobs[room_id] = "queued"
        return True

    async def heatmap(self, room_id: RoomId) -> HeatmapView:
        self._enter("heatmap", room_id)
        self._room_for_heatmap(room_id)
        loc = self.location
        if loc is None:
            return HeatmapNotAvailable(reason=UnavailableReason.no_location)
        current = self._complete_for(room_id, self._current_key(room_id, loc))
        if current is not None:
            return HeatmapReady(result=current)
        if room_id in self._jobs:
            older = self._results.get(room_id, [])
            return HeatmapComputing(previous=older[-1] if older else None)
        return HeatmapNotAvailable(reason=UnavailableReason.not_computed)

    def _spots(self, room_id: RoomId) -> tuple[HeatmapSpot, ...]:
        room = self._rooms[room_id]
        frame = room.frame
        spots: list[HeatmapSpot] = []

        def nearest(x: float, y: float) -> tuple[WindowId | None, float | None, float | None]:
            best: tuple[float, WindowId, WindowFrame] | None = None
            for wid, w in room.windows:
                sp = window_span(frame, w)
                cx, cy = (sp.start[0] + sp.end[0]) / 2, (sp.start[1] + sp.end[1]) / 2
                dist = math.hypot(x - cx, y - cy)
                if best is None or (dist, wid) < (best[0], best[1]):
                    best = (dist, wid, w)
            if best is None:
                return None, None, None
            return (
                best[1],
                wall_azimuth(frame.rotation_deg, best[2].wall),
                _distance_in(frame, best[2], x, y),
            )

        def make(
            kind: HeatmapSpotKind, x: float, y: float, z: float, plant_id: PlantId | None
        ) -> HeatmapSpot:
            wid, az, dist = nearest(x, y)
            months = tuple(
                SpotMonth(
                    month=m,
                    dli_level=ml.dli_level,
                    sun_hours=ml.sun_hours,
                    exceedance=ml.exceedance,
                )
                for m, ml in enumerate(
                    (_month_light(i, v) for i, v in enumerate(_model_dli(room, x, y, z), 1)), 1
                )
            )
            return HeatmapSpot(
                kind=kind,
                x_m=round(x, 4),
                y_m=round(y, 4),
                height_m=z,
                window_id=wid,
                window_facing=compass8(az) if az is not None else None,
                window_distance_m=dist,
                plant_id=plant_id,
                months=months,
            )

        for _wid, w in sorted(room.windows, key=lambda p: p[0]):
            sp = window_span(frame, w)
            n = max(1, int(w.width_m // 0.25))
            length = math.hypot(sp.end[0] - sp.start[0], sp.end[1] - sp.start[1])
            ux, uy = (sp.end[0] - sp.start[0]) / length, (sp.end[1] - sp.start[1]) / length
            inx, iny = -sp.outward_normal[0], -sp.outward_normal[1]
            for k in range(n):
                a = (k + 0.5) * w.width_m / n
                spots.append(
                    make(
                        HeatmapSpotKind.sill,
                        sp.start[0] + ux * a + inx * 0.15,
                        sp.start[1] + uy * a + iny * 0.15,
                        w.sill_m + 0.2,
                        None,
                    )
                )
        i = 0
        while 0.125 + 0.25 * i < frame.width_m:
            j = 0
            while 0.125 + 0.25 * j < frame.depth_m:
                x, y = 0.125 + 0.25 * i, 0.125 + 0.25 * j
                if min(x, frame.width_m - x, y, frame.depth_m - y) <= 0.75:
                    spots.extend(
                        make(HeatmapSpotKind.wall_band, x, y, z, None) for z in (0.3, 0.8, 1.2)
                    )
                j += 1
            i += 1
        for pid, p in sorted(self._plants.items()):
            if p.room_id == room_id and not p.archived and p.x is not None and p.y is not None:
                spots.extend(make(HeatmapSpotKind.plant, p.x, p.y, z, pid) for z in (0.3, 0.8, 1.2))
        return tuple(spots)

    async def process_heatmap_queue(self) -> RoomId | None:
        self._enter("process_heatmap_queue")
        loc = self.location
        if loc is None or not self.archive_is_ready or not self._jobs:
            return None
        room_id = next(iter(self._jobs))
        result = HeatmapResult(
            room_id=room_id,
            key=self._current_key(room_id, loc),
            archive_revision=ARCHIVE_REVISION,
            model_key=MODEL_KEY,
            computed_at=self._clock.now(),
            grid_m=0.25,
            heights_m=(0.3, 0.8, 1.2),
            spots=self._spots(room_id),
        )
        self._results.setdefault(room_id, []).append(result)
        del self._jobs[room_id]
        return room_id

    def _rate(
        self,
        room_id: RoomId,
        spot: HeatmapSpot,
        thresholds: ClassThresholds,
        tolerance: SunTolerance | None,
        month: int,
    ) -> RatedSpot:
        values = [m.dli_level for m in spot.months]
        gsd = _growing_mean(values)
        band = light_band(gsd, thresholds)
        scorch: bool | None = None
        if tolerance is not None:
            ex = _exceed(
                MonthLight(
                    month=month,
                    dli_level=spot.months[month - 1].dli_level,
                    dli_tilted=0.0,
                    sun_hours=spot.months[month - 1].sun_hours,
                    exceedance=spot.months[month - 1].exceedance,
                    max_peak_umol=0.0,
                ),
                tolerance,
            )
            scorch = ex is not None and ex >= 1.0
        return RatedSpot(
            room_id=room_id,
            spot=spot,
            growing_season_dli=gsd,
            band=band,
            month_bands=tuple(light_band(v, thresholds) for v in values),
            current_month_dli=values[month - 1],
            suits=band in (LightBand.good, LightBand.very_bright),
            scorch_risk=scorch,
        )

    def _rated_for(
        self,
        room_id: RoomId,
        loc: Location,
        thresholds: ClassThresholds,
        tolerance: SunTolerance | None,
    ) -> tuple[tuple[RatedSpot, ...], bool] | None:
        results = self._results.get(room_id, [])
        current = self._complete_for(room_id, self._current_key(room_id, loc))
        chosen = current or (results[-1] if results else None)
        if chosen is None:
            return None
        month = self._local_now(loc).month
        rated = [self._rate(room_id, s, thresholds, tolerance, month) for s in chosen.spots]
        rated.sort(key=lambda r: -r.growing_season_dli)  # stable: ties keep the result's spot order
        return tuple(rated), current is None

    async def suitable_spots(
        self, room_id: RoomId, light_class: LightClass, *, sun_tolerance: SunTolerance | None = None
    ) -> SuitableSpots:
        self._enter("suitable_spots", room_id, light_class, sun_tolerance)
        self._room_for_heatmap(room_id)
        loc = self._need_location()
        thresholds = _thresholds(light_class)
        found = self._rated_for(room_id, loc, thresholds, sun_tolerance)
        if found is None:
            raise NotAvailable(
                UnavailableReason.computing
                if room_id in self._jobs
                else UnavailableReason.not_computed
            )
        return SuitableSpots(room_id=room_id, thresholds=thresholds, spots=found[0], stale=found[1])

    async def compare_spots(
        self,
        plant_id: PlantId,
        light_class: LightClass,
        *,
        sun_tolerance: SunTolerance | None = None,
    ) -> SpotComparison:
        self._enter("compare_spots", plant_id, light_class, sun_tolerance)
        loc = self._need_location()
        plant = self._plants.get(plant_id)
        if plant is None:
            raise NotFound("plant", plant_id)
        if plant.x is None or plant.y is None:
            raise NotAvailable(UnavailableReason.no_placement)
        if self._room(plant.room_id).kind is RoomKind.outdoor:
            raise NotAvailable(UnavailableReason.outdoor)
        if not self.archive_is_ready:
            raise NotAvailable(UnavailableReason.not_computed)
        thresholds = _thresholds(light_class)
        current = _growing_mean(self._plant_months(plant, self._rooms[plant.room_id]))
        ranked: list[RatedSpot] = []
        without: list[RoomId] = []
        for rid, room in sorted(self._rooms.items()):
            if room.kind is not RoomKind.indoor:
                continue
            found = self._rated_for(rid, loc, thresholds, sun_tolerance)
            if found is None:
                without.append(rid)
                self._queue(rid)  # the only side effect of a query
            else:
                ranked.extend(found[0])
        ranked.sort(key=lambda r: -r.growing_season_dli)
        best = max((r.growing_season_dli for r in ranked), default=0.0)
        return SpotComparison(
            plant_id=plant_id,
            thresholds=thresholds,
            current_dli=current,
            ranked=tuple(ranked),
            current_is_brightest=not any(r.growing_season_dli > current * 1.10 for r in ranked),
            any_reaches_survival=current >= thresholds.survival_min
            or best >= thresholds.survival_min,
            any_reaches_good_growth=current >= thresholds.good_growth_min
            or best >= thresholds.good_growth_min,
            rooms_without_heatmap=tuple(without),
        )

    # -- protocol: spots and the sun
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
        self._enter("evaluate_spot", room_id, x, y, height_m, month, on)
        loc = self._need_location()
        room = self._room(room_id)
        if not 1 <= month <= 12:
            raise ValidationFailed("month", "out_of_range")
        try:
            validate_position(room.frame, x, y, height_m)
        except ValidationFailed as exc:
            raise ValidationFailed(
                {"x_m": "x", "y_m": "y", "canopy_height_m": "height_m"}[exc.field], exc.reason
            ) from exc
        if on is not None and on.month != month:
            raise ValidationFailed("on", "month_mismatch")
        day = on or date(self._local_now(loc).year, month, 21)
        times = substep_midpoints(loc.zone, day)
        azimuths, elevations = sun_positions(loc, times)
        lit: list[datetime] = []
        for t, az, el in zip(times, azimuths, elevations, strict=True):
            if el <= 0:
                continue
            if room.kind is RoomKind.outdoor:
                diff = abs((az - room.frame.rotation_deg + 180.0) % 360.0 - 180.0)
                if diff < 90.0:
                    lit.append(t)
                continue
            s = sun_vector_room(az, el, room.frame.rotation_deg)
            if any(_ray_through(room.frame, w, (x, y, height_m), s) for _, w in room.windows):
                lit.append(t)
        noon = self._solar_noon(loc, day)
        dli: float | None = None
        sun_hours: float | None = None
        if self.archive_is_ready:
            m = _month_light(month, _model_dli(room, x, y, height_m)[month - 1])
            dli, sun_hours = m.dli_level, m.sun_hours
        return SpotLight(
            room_id=room_id,
            x=x,
            y=y,
            height_m=height_m,
            month=month,
            local_date=day,
            solar_noon_utc=noon,
            first_sun_utc=lit[0] if lit else None,
            last_sun_utc=lit[-1] if lit else None,
            beam_substeps=len(lit),
            dli_level=dli,
            sun_hours=sun_hours,
        )

    def _solar_noon(self, loc: Location, day: date) -> datetime:
        idx = pd.DatetimeIndex([pd.Timestamp(day)]).tz_localize(loc.time_zone)
        table = solarposition.sun_rise_set_transit_spa(idx, loc.latitude, loc.longitude)
        stamp: pd.Timestamp = pd.Timestamp(table["transit"].iloc[0])  # stubs type this as Any
        return stamp.floor("us").tz_convert("UTC").to_pydatetime()

    async def sun_path(self, local_date: date) -> SunPath:
        self._enter("sun_path", local_date)
        loc = self._need_location()
        times = substep_midpoints(loc.zone, local_date)
        azimuths, elevations = sun_positions(loc, times)
        samples = tuple(
            SunSample(at_utc=t, azimuth_deg=az, elevation_deg=el)
            for t, az, el in zip(times, azimuths, elevations, strict=True)
            if el > 0
        )
        idx = pd.DatetimeIndex([pd.Timestamp(local_date)]).tz_localize(loc.time_zone)
        table = solarposition.sun_rise_set_transit_spa(idx, loc.latitude, loc.longitude)

        def instant(name: str) -> datetime | None:
            value = table[name].iloc[0]
            return (
                None
                if pd.isna(value)
                else pd.Timestamp(value).floor("us").tz_convert("UTC").to_pydatetime()
            )

        noon = instant("transit")
        assert noon is not None
        return SunPath(
            local_date=local_date,
            sunrise_utc=instant("sunrise"),
            sunset_utc=instant("sunset"),
            solar_noon_utc=noon,
            max_elevation_deg=max(elevations) if elevations else 0.0,
            samples=samples,
        )


class FakeLightArrange:
    """The LightArrange hooks of light-weather.md for the fake."""

    def __init__(self, light: FakeLight) -> None:
        self._l = light

    async def set_location(
        self, latitude: float, longitude: float, elevation_m: float, time_zone: str
    ) -> None:
        self._l._location = Location(latitude, longitude, elevation_m, time_zone)
        if self._l._weather is not None:
            self._l._weather.location = self._l._location

    async def clear_location(self) -> None:
        self._l._location = None
        if self._l._weather is not None:
            self._l._weather.location = None

    async def room(
        self,
        room: RoomFrame,
        windows: Sequence[WindowFrame],
        *,
        kind: RoomKind = RoomKind.indoor,
        room_id: RoomId | None = None,
    ) -> RoomId:
        if room_id is not None and room_id in self._l._rooms:
            raise ValueError(f"room id {room_id} is taken")
        validate_room_geometry(room, kind, windows)
        if room_id is not None:
            rid = room_id
        else:
            self._l._next_id += 1
            while RoomId(self._l._next_id) in self._l._rooms:  # skip ids given by room_id=
                self._l._next_id += 1
            rid = RoomId(self._l._next_id)
        self._l._rooms[rid] = _Room(room, kind, self._numbered(windows))
        return rid

    def _numbered(self, windows: Sequence[WindowFrame]) -> list[tuple[WindowId, WindowFrame]]:
        out = []
        for w in windows:
            self._l._next_id += 1
            out.append((WindowId(self._l._next_id), w))
        return out

    async def plant(
        self,
        room_id: RoomId,
        x_m: float | None,
        y_m: float | None,
        canopy_height_m: float,
        canopy_width_m: float = 0.3,
        *,
        monthly_dli: Sequence[float] | None = None,
        plant_id: PlantId | None = None,
        height_source: HeightSource | None = None,
    ) -> PlantId:
        room = self._l._room(room_id)
        if plant_id is not None and plant_id in self._l._plants:
            raise ValueError(f"plant id {plant_id} is taken")
        if x_m is not None and y_m is not None:
            validate_position(room.frame, x_m, y_m, canopy_height_m)
        if monthly_dli is not None and len(monthly_dli) != 12:
            raise ValueError("monthly_dli needs 12 values")
        if plant_id is not None:
            pid = plant_id
        else:
            self._l._next_id += 1
            while PlantId(self._l._next_id) in self._l._plants:  # skip ids given by plant_id=
                self._l._next_id += 1
            pid = PlantId(self._l._next_id)
        self._l._plants[pid] = _Plant(
            room_id,
            x_m,
            y_m,
            canopy_height_m,
            canopy_width_m,
            tuple(monthly_dli) if monthly_dli else None,
            height_source=height_source or HeightSource.default,
        )
        return pid

    async def move(self, plant_id: PlantId, x_m: float, y_m: float, canopy_height_m: float) -> None:
        plant = self._l._plants[plant_id]
        room = self._l._room(plant.room_id)
        validate_position(room.frame, x_m, y_m, canopy_height_m)
        if plant.x is not None and plant.y is not None:
            plant.previous_months = self._l._plant_months(plant, room)
            plant.moved_at = self._l._clock.now()
        plant.x, plant.y, plant.canopy = x_m, y_m, canopy_height_m
        if plant.monthly is not None:
            plant.monthly = None  # a moved plant is modelled again
        self._l._queue(plant.room_id)

    async def change_room(
        self, room_id: RoomId, room: RoomFrame, windows: Sequence[WindowFrame]
    ) -> None:
        current = self._l._room(room_id)
        validate_room_geometry(room, current.kind, windows)
        current.frame = room
        current.windows = self._numbered(windows)
        self._l._queue(room_id)

    async def weather_ready(self) -> None:
        self._l.archive_is_ready = True
        self._l.measured_ready = True
        if self._l._weather is not None:
            self._l._weather.archive_is_ready = True

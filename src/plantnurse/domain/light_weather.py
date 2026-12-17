"""Light and weather: room frame, Weather, Light (docs/contracts/light-weather.md).

The frame helpers of section 2.12 are pure, deterministic and side-effect free. No I/O, no clock.
Imports nothing from a feature package.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from types import MappingProxyType
from typing import Annotated, Final, Literal, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from plantnurse.domain.enums import (
    Compass8,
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
    Wall,
    WeatherCondition,
)
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import LocationId, PlantId, RoomId, WindowId

# --- 2.12 room frame DTOs -----------------------------------------------------------------------


class RoomFrame(BaseModel):
    model_config = ConfigDict(frozen=True)

    width_m: float  # W, along +x
    depth_m: float  # D, along +y
    height_m: float  # H
    rotation_deg: float  # compass azimuth of +y, 0 <= r < 360


class WindowFrame(BaseModel):
    model_config = ConfigDict(frozen=True)

    wall: Wall
    offset_m: float
    width_m: float
    height_m: float
    sill_m: float
    reveal_depth_m: float = 0.2


class WindowSpan(BaseModel):
    model_config = ConfigDict(frozen=True)

    start: tuple[float, float]  # inner face at offset, room (x, y)
    end: tuple[float, float]  # inner face at offset + width
    outer_start: tuple[float, float]  # outer face, same order
    outer_end: tuple[float, float]
    z_bottom: float  # sill
    z_top: float  # sill + height
    outward_normal: tuple[float, float]  # room frame
    outward_azimuth_deg: float
    facing: Compass8


POINTS: tuple[Compass8, ...] = (
    Compass8.n,
    Compass8.ne,
    Compass8.e,
    Compass8.se,
    Compass8.s,
    Compass8.sw,
    Compass8.w,
    Compass8.nw,
)
WALL_OFFSET_DEG: Mapping[Wall, float] = MappingProxyType(
    {Wall.A: 0.0, Wall.B: 90.0, Wall.C: 180.0, Wall.D: 270.0}
)
SCREEN_SIDE: Mapping[Wall, Literal["top", "right", "bottom", "left"]] = MappingProxyType(
    {Wall.A: "top", Wall.B: "right", Wall.C: "bottom", Wall.D: "left"}
)
_NORMALS: Mapping[Wall, tuple[float, float]] = MappingProxyType(
    {Wall.A: (0.0, 1.0), Wall.B: (1.0, 0.0), Wall.C: (0.0, -1.0), Wall.D: (-1.0, 0.0)}
)

ATTRIBUTION_OPEN_METEO: Final = "Weather data by Open-Meteo.com"
ATTRIBUTION_COPERNICUS: Final = "Generated using Copernicus Climate Change Service information"
FALLBACK_DARK_MONTHS: Final = (1, 2, 3, 10, 11, 12)  # northern hemisphere, or no location
FALLBACK_DARK_MONTHS_SOUTH: Final = (4, 5, 6, 7, 8, 9)


# --- 2.12 frame helpers --------------------------------------------------------------------------


def _sincos(deg: float) -> tuple[float, float]:
    """Sine and cosine of an angle in degrees, exact at multiples of 90 (no 6e-17 noise)."""
    quarter, rest = divmod(deg, 90.0)
    if rest == 0.0:
        return ((0.0, 1.0), (1.0, 0.0), (0.0, -1.0), (-1.0, 0.0))[int(quarter) % 4]
    rad = math.radians(deg)
    return math.sin(rad), math.cos(rad)


def _mod360(deg: float) -> float:
    out = deg % 360.0
    return 0.0 if out >= 360.0 else out  # a tiny negative input can round up to 360.0


def wall_azimuth(rotation_deg: float, wall: Wall) -> float:
    """Outward azimuth of a wall in [0, 360) (section 2.2)."""
    return _mod360(rotation_deg + WALL_OFFSET_DEG[wall])


def compass8(azimuth_deg: float) -> Compass8:
    """45 degree binning, each label covering [c - 22.5, c + 22.5) (section 2.6)."""
    return POINTS[math.floor((_mod360(azimuth_deg) + 22.5) / 45.0) % 8]


def wall_length(room: RoomFrame, wall: Wall) -> float:
    """Length of a wall: W for A and C, D for B and D (section 2.2)."""
    return room.width_m if wall in (Wall.A, Wall.C) else room.depth_m


def outward_normal(wall: Wall) -> tuple[float, float]:
    """Outward normal of a wall in the room frame (section 2.2)."""
    return _NORMALS[wall]


def right_when_facing(wall: Wall) -> tuple[float, float]:
    """Right-hand direction of a person inside facing the window: (ny, -nx) (section 2.3)."""
    nx, ny = _NORMALS[wall]
    return ny + 0.0, 0.0 - nx


def room_to_enu(rotation_deg: float, x: float, y: float) -> tuple[float, float]:
    """Room (x, y) to (east, north) (section 2.4)."""
    s, c = _sincos(rotation_deg)
    return x * c + y * s, -x * s + y * c


def enu_to_room(rotation_deg: float, east: float, north: float) -> tuple[float, float]:
    """(east, north) to room (x, y); the inverse of room_to_enu (section 2.4)."""
    s, c = _sincos(rotation_deg)
    return east * c - north * s, east * s + north * c


def vector_azimuth(rotation_deg: float, vx: float, vy: float) -> float:
    """Compass azimuth of a room-frame horizontal vector, in [0, 360) (section 2.4)."""
    return _mod360(rotation_deg + math.degrees(math.atan2(vx, vy)))


def sun_vector_room(
    azimuth_deg: float, elevation_deg: float, rotation_deg: float
) -> tuple[float, float, float]:
    """Unit sun vector in the room frame (section 2.5)."""
    sa, ca = _sincos(azimuth_deg - rotation_deg)
    se, ce = _sincos(elevation_deg)
    return sa * ce, ca * ce, se


def window_span(room: RoomFrame, window: WindowFrame) -> WindowSpan:
    """Inner and outer faces of a window, no validation (section 2.3 table)."""
    o, w = window.offset_m, window.width_m
    wall = window.wall
    if wall is Wall.A:
        start, end = (o, room.depth_m), (o + w, room.depth_m)
    elif wall is Wall.B:
        start, end = (room.width_m, o), (room.width_m, o + w)
    elif wall is Wall.C:
        start, end = (o, 0.0), (o + w, 0.0)
    else:
        start, end = (0.0, o), (0.0, o + w)
    nx, ny = _NORMALS[wall]
    r = window.reveal_depth_m
    azimuth = wall_azimuth(room.rotation_deg, wall)
    return WindowSpan(
        start=start,
        end=end,
        outer_start=(start[0] + nx * r, start[1] + ny * r),
        outer_end=(end[0] + nx * r, end[1] + ny * r),
        z_bottom=window.sill_m,
        z_top=window.sill_m + window.height_m,
        outward_normal=(nx, ny),
        outward_azimuth_deg=azimuth,
        facing=compass8(azimuth),
    )


def room_to_screen(
    room: RoomFrame, x: float, y: float, scale: float, pad: float = 0.0
) -> tuple[float, float]:
    """Room (x, y) to pixels, wall A on top, B on the right; screen y runs down (section 2.7)."""
    return pad + x * scale, pad + (room.depth_m - y) * scale


def screen_to_room(
    room: RoomFrame, px: float, py: float, scale: float, pad: float = 0.0
) -> tuple[float, float]:
    """Pixels to room (x, y); the inverse of room_to_screen (section 2.7)."""
    return (px - pad) / scale, room.depth_m - (py - pad) / scale


# --- 2.11 validation -----------------------------------------------------------------------------


def _mm(value: float) -> int:
    """Length in whole millimetres; a non-finite value, or one too large to count in millimetres,
    counts as far below every range."""
    scaled = value * 1000.0
    return round(scaled) if math.isfinite(scaled) else -(10**12)


def validate_room_geometry(room: RoomFrame, kind: RoomKind, windows: Sequence[WindowFrame]) -> None:
    """The fit rule of section 2.11: first failure raises ValidationFailed(field, reason)."""
    sizes = (
        ("width_m", room.width_m),
        ("depth_m", room.depth_m),
        ("height_m", room.height_m),
    )
    for name, value in sizes:
        if _mm(value) <= 0:
            raise ValidationFailed(name, "not_positive")
    rotation = round(room.rotation_deg * 100.0) if math.isfinite(room.rotation_deg) else -1
    if not 0 <= rotation < 36000:
        raise ValidationFailed("rotation_deg", "out_of_range")
    if kind is RoomKind.outdoor and windows:
        raise ValidationFailed("windows", "windows_outdoor")
    height = _mm(room.height_m)
    for i, win in enumerate(windows):
        if _mm(win.width_m) <= 0:
            raise ValidationFailed(f"windows[{i}].width_m", "not_positive")
        if _mm(win.height_m) <= 0:
            raise ValidationFailed(f"windows[{i}].height_m", "not_positive")
        if _mm(win.offset_m) < 0:
            raise ValidationFailed(f"windows[{i}].offset_m", "negative")
        if _mm(win.offset_m) + _mm(win.width_m) > _mm(wall_length(room, win.wall)):
            raise ValidationFailed(f"windows[{i}].offset_m", "exceeds_wall")
        if _mm(win.sill_m) < 0:
            raise ValidationFailed(f"windows[{i}].sill_m", "negative")
        if _mm(win.sill_m) + _mm(win.height_m) > height:
            raise ValidationFailed(f"windows[{i}].height_m", "exceeds_ceiling")
        if not 0 <= _mm(win.reveal_depth_m) <= 1000:
            raise ValidationFailed(f"windows[{i}].reveal_depth_m", "out_of_range")
    for j, later in enumerate(windows):
        o2, w2 = _mm(later.offset_m), _mm(later.width_m)
        for earlier in windows[:j]:
            o1, w1 = _mm(earlier.offset_m), _mm(earlier.width_m)
            if earlier.wall is later.wall and o1 < o2 + w2 and o2 < o1 + w1:
                raise ValidationFailed(f"windows[{j}].offset_m", "overlaps_window")


def validate_position(room: RoomFrame, x_m: float, y_m: float, canopy_height_m: float) -> None:
    """A point must lie on the floor and below the ceiling (section 2.11 rule 3)."""
    if not 0 <= _mm(x_m) <= _mm(room.width_m):
        raise ValidationFailed("x_m", "outside_floor")
    if not 0 <= _mm(y_m) <= _mm(room.depth_m):
        raise ValidationFailed("y_m", "outside_floor")
    if not math.isfinite(canopy_height_m):
        raise ValidationFailed("canopy_height_m", "out_of_range")
    canopy = _mm(canopy_height_m)
    if canopy < 0:
        raise ValidationFailed("canopy_height_m", "negative")
    if canopy > _mm(room.height_m):
        raise ValidationFailed("canopy_height_m", "exceeds_ceiling")


def fallback_dark_months(latitude: float | None) -> tuple[int, ...]:
    """Dark months when the archive is not ready (section 2.12): April to September south of the equator."""
    return (
        FALLBACK_DARK_MONTHS_SOUTH
        if latitude is not None and latitude < 0
        else FALLBACK_DARK_MONTHS
    )


# Intervals stretch this many days before the dark months (owner decision 2026-12-13).
REST_LEAD_DAYS: Final = 14


def growing_start(today: date, dark_months: tuple[int, ...]) -> date:
    """Today outside the dark months, else the first day of the first later month that is not dark (section 2.12)."""
    dark = set(dark_months)
    if today.month not in dark or len(dark) >= 12:
        return today
    year, month = today.year, today.month
    while month in dark:
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return date(year, month, 1)


def is_rest_day(day: date, dark_months: tuple[int, ...], lead_days: int = REST_LEAD_DAYS) -> bool:
    """A rest-month day: its month is dark, or the day lead_days later falls in a dark month (section 2.12)."""
    return day.month in dark_months or (day + timedelta(days=lead_days)).month in dark_months


# --- Light DTOs needed by light_band ---------------------------------------------------------------


class ClassThresholds(BaseModel):
    model_config = ConfigDict(frozen=True)

    light_class: LightClass
    survival_min: float  # mol/m²/day, level plane
    good_growth_min: float
    very_bright_from: float  # 3 x good_growth_min


def light_band(dli: float, thresholds: ClassThresholds) -> LightBand:
    """Band of a daily light value (section 3.5): survival is low, good growth is good, 3x is very bright."""
    if dli < thresholds.survival_min:
        return LightBand.too_dark
    if dli < thresholds.good_growth_min:
        return LightBand.low
    if dli < 3 * thresholds.good_growth_min:
        return LightBand.good
    return LightBand.very_bright


# --- Weather ---------------------------------------------------------------------------------------


class GeocodeCandidate(BaseModel):
    model_config = ConfigDict(frozen=True)

    city: str
    region: str | None
    country: str | None
    country_code: str | None  # ISO 3166-1 alpha-2 when the service gives one
    latitude: float  # rounded to 0.01
    longitude: float  # rounded to 0.01
    elevation_m: float
    time_zone: str  # IANA name


class SyncResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    location_id: LocationId | None  # None: no location set
    requested: bool  # False: no request was made (no location, or the last sync is < 3 h old)
    hours_written: int
    synced_at: AwareDatetime | None


class WeatherHour(BaseModel):
    model_config = ConfigDict(frozen=True)

    hour_end: AwareDatetime  # UTC; the value covers (hour_end - 1 h, hour_end]
    is_forecast: bool
    fetched_at: AwareDatetime
    temperature_c: float | None
    relative_humidity: float | None
    precipitation_mm: float | None
    cloud_cover: float | None
    wind_speed_ms: float | None
    wind_gusts_ms: float | None
    snow_depth_m: float | None
    direct_radiation: float | None  # horizontal beam, W/m²
    direct_normal_irradiance: float | None  # W/m²
    diffuse_radiation: float | None  # W/m²
    shortwave_radiation: float | None  # global horizontal, W/m²


class WeatherSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    local_date: date
    condition: WeatherCondition
    mean_daytime_cloud_cover: float  # %
    max_temperature_c: float
    min_temperature_c: float
    precipitation_mm: float
    low_light_day: bool | None  # None: archive not complete
    global_light_ratio: (
        float | None
    )  # the day's global light / the archive's mean day for that month
    is_forecast: bool  # any hour of the day is a forecast


class HeatingSeason(BaseModel):
    model_config = ConfigDict(frozen=True)

    on: bool
    mean_temperature_c: float  # mean of the last 120 measured hours
    until: AwareDatetime  # hour_end of the newest hour used


class OutdoorAlert(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    kind: UrgentAlertKind  # frost, heat or gust only
    urgent: bool
    first_hour_end: AwareDatetime  # first qualifying forecast hour
    local_date: date  # household date of that hour's midpoint
    value: float  # forecast minimum °C, maximum °C, or maximum gust m/s
    threshold: float  # min_temperature_c + 2, 30.0, or 16.67
    key: str  # "<kind>:<plant_id>:<local_date ISO>"


class Weather(Protocol):
    def attributions(self) -> tuple[str, str]: ...
    async def search(self, text: str) -> tuple[GeocodeCandidate, ...]: ...
    async def sync(self, *, force: bool = False) -> SyncResult: ...
    async def forecast(self, hours: int = 36) -> tuple[WeatherHour, ...]: ...
    async def measured(
        self, start: AwareDatetime, end: AwareDatetime
    ) -> tuple[WeatherHour, ...]: ...
    async def summary(self, local_date: date) -> WeatherSummary: ...
    async def dark_months(self) -> tuple[int, ...]: ...
    async def heating_season(self) -> HeatingSeason: ...
    async def outdoor_alerts(
        self, plant_id: PlantId, min_temperature_c: float
    ) -> tuple[OutdoorAlert, ...]: ...


# --- Light -----------------------------------------------------------------------------------------


class ExceedanceHours(BaseModel):
    model_config = ConfigDict(frozen=True)

    above_300: float  # h/day, level-plane beam at the brightest canopy sample
    above_500: float
    above_800: float


class MonthLight(BaseModel):
    model_config = ConfigDict(frozen=True)

    month: int  # 1..12
    dli_level: float
    dli_tilted: float
    sun_hours: float
    exceedance: ExceedanceHours
    max_peak_umol: float


class MonthlyProfile(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    months: tuple[MonthLight, ...]  # 12, months 1..12 in order
    brightest_months: tuple[int, ...]  # 6, ascending month numbers
    growing_season_dli: float  # mean dli_level of brightest_months
    growing_season_tilted_dli: float  # mean dli_tilted of the same months
    geometry_hash: str
    location_id: LocationId
    archive_revision: int
    archive_years: tuple[int, int]  # first, last
    model_key: str
    height_source: HeightSource  # default: label the canopy height an estimate
    computed_at: AwareDatetime


class DailyLight(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    local_date: date
    dli_level: float
    dli_tilted: float
    beam: float  # level-plane components, mol/m²/day
    sky: float
    ground: float
    reflected: float
    direct_sun_hours: float
    peak_umol: float
    exceedance: ExceedanceHours
    geometry_hashes: tuple[str, ...]  # every geometry used that day, in time order
    model_key: str


class RecentLight(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    thresholds: ClassThresholds
    days: tuple[DailyLight, ...]  # ascending local_date
    mean_dli_level: float | None  # None when days is empty


class LightVerdict(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    light_class: LightClass
    sun_tolerance: SunTolerance
    band: LightBand  # on growing_season_dli
    thresholds: ClassThresholds
    growing_season_dli: float
    growing_season_tilted_dli: float  # extra information only
    growing_season_sun_hours: float  # mean sun_hours of the brightest months
    brightest_months: tuple[int, ...]
    current_month: int  # household-local month now
    current_month_dli: float
    current_month_tilted_dli: float
    current_month_sun_hours: float
    scorch_risk: bool
    scorch_trigger: ScorchTrigger | None  # move or spring_rise; None when scorch_risk is False
    scorch_threshold_umol: float | None  # None for SunTolerance.high
    current_exceedance_hours: float | None  # this month at that threshold; None for high
    height_source: HeightSource


class LightRiskBasis(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    risks: tuple[StandingRiskKind, ...]  # a subset of (too_dark, scorch_risk), in that order
    growing_season_dli: float
    survival_min: float
    scorch_trigger: ScorchTrigger | None
    current_exceedance_hours: float | None


class OutlookMonth(BaseModel):
    model_config = ConfigDict(frozen=True)

    year: int
    month: int
    dli_level: float
    month_band: LightBand  # light_band of this month's dli_level, not the verdict
    sun_hours: float
    spring_rise_scorch: bool  # section 3.6; False for SunTolerance.high


class LightOutlook(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    light_class: LightClass
    sun_tolerance: SunTolerance
    months: tuple[OutlookMonth, ...]  # 12, starting with the current local month


class LightRun(BaseModel):
    model_config = ConfigDict(frozen=True)

    local_date: date
    written: tuple[PlantId, ...]  # values stored by this call
    skipped: tuple[PlantId, ...]  # already stored, no position that day, or hours missing


class SunSample(BaseModel):
    model_config = ConfigDict(frozen=True)

    at_utc: AwareDatetime  # sub-step midpoint
    azimuth_deg: float
    elevation_deg: float  # apparent


class SunPath(BaseModel):
    model_config = ConfigDict(frozen=True)

    local_date: date
    sunrise_utc: AwareDatetime | None  # None in polar night or midnight sun
    sunset_utc: AwareDatetime | None
    solar_noon_utc: AwareDatetime  # pvlib transit
    max_elevation_deg: float
    samples: tuple[
        SunSample, ...
    ]  # every sub-step midpoint of the local date with the sun up, ascending


class SpotLight(BaseModel):
    model_config = ConfigDict(frozen=True)

    room_id: RoomId
    x: float
    y: float
    height_m: float
    month: int
    local_date: date  # the day the timing fields describe
    solar_noon_utc: AwareDatetime
    first_sun_utc: (
        AwareDatetime | None
    )  # first sub-step midpoint that day at which the beam reaches the point (3.2), weather ignored
    last_sun_utc: AwareDatetime | None
    beam_substeps: int  # number of such midpoints
    dli_level: float | None  # month mean from the archive; None until the archive is complete
    sun_hours: float | None  # month mean direct-sun hours (3.3); None until the archive is complete


class SpotMonth(BaseModel):
    model_config = ConfigDict(frozen=True)

    month: int
    dli_level: float
    sun_hours: float
    exceedance: ExceedanceHours


class HeatmapSpot(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: HeatmapSpotKind  # sill, wall_band or plant (3.7)
    x_m: float
    y_m: float
    height_m: float  # canopy height above the floor
    window_id: WindowId | None
    window_facing: Compass8 | None
    window_distance_m: float | None
    plant_id: PlantId | None  # plant spots only
    months: tuple[SpotMonth, ...]  # 12, months 1..12


class HeatmapResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    room_id: RoomId
    key: str
    archive_revision: int
    model_key: str
    computed_at: AwareDatetime
    grid_m: float  # 0.25
    heights_m: tuple[float, ...]  # (0.3, 0.8, 1.2)
    spots: tuple[
        HeatmapSpot, ...
    ]  # sill spots by window id and position, then band spots, then plant spots


class HeatmapReady(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: Literal["ready"] = "ready"
    result: HeatmapResult


class HeatmapComputing(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: Literal["computing"] = "computing"
    previous: HeatmapResult | None  # latest complete result for an older key


class HeatmapNotAvailable(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: Literal["not_available"] = "not_available"
    reason: UnavailableReason  # no_location or not_computed


HeatmapView = Annotated[
    HeatmapReady | HeatmapComputing | HeatmapNotAvailable, Field(discriminator="state")
]


class RatedSpot(BaseModel):
    model_config = ConfigDict(frozen=True)

    room_id: RoomId
    spot: HeatmapSpot
    growing_season_dli: float  # mean of the spot's six brightest months
    band: LightBand  # light_band(growing_season_dli)
    month_bands: tuple[LightBand, ...]  # 12, light_band of each month's dli_level
    current_month_dli: float
    suits: bool  # band is good or very_bright
    scorch_risk: bool | None  # 3.6 candidate rule; None when no sun_tolerance was given


class SuitableSpots(BaseModel):
    model_config = ConfigDict(frozen=True)

    room_id: RoomId
    thresholds: ClassThresholds
    spots: tuple[RatedSpot, ...]  # every candidate, growing_season_dli descending
    stale: bool  # rated from an older key's result while a newer one is computed


class SpotComparison(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    thresholds: ClassThresholds
    current_dli: float  # the plant's growing-season measure at its own position
    ranked: tuple[
        RatedSpot, ...
    ]  # candidates of every indoor room with a result, growing_season_dli descending
    current_is_brightest: bool
    any_reaches_survival: bool
    any_reaches_good_growth: bool
    rooms_without_heatmap: tuple[RoomId, ...]


class Light(Protocol):
    def thresholds(self, light_class: LightClass) -> ClassThresholds: ...
    async def compute_light(self, local_date: date) -> LightRun: ...
    async def compute_yesterday(self) -> tuple[LightRun, ...]: ...
    async def light_verdict(
        self, plant_id: PlantId, light_class: LightClass, sun_tolerance: SunTolerance
    ) -> LightVerdict: ...
    async def light_risk_basis(
        self, plant_id: PlantId, light_class: LightClass, sun_tolerance: SunTolerance
    ) -> LightRiskBasis: ...
    async def monthly_profile(self, plant_id: PlantId) -> MonthlyProfile: ...
    async def recent_light(
        self, plant_id: PlantId, light_class: LightClass, days: int = 7
    ) -> RecentLight: ...
    async def outlook(
        self, plant_id: PlantId, light_class: LightClass, sun_tolerance: SunTolerance
    ) -> LightOutlook: ...
    async def compare_spots(
        self,
        plant_id: PlantId,
        light_class: LightClass,
        *,
        sun_tolerance: SunTolerance | None = None,
    ) -> SpotComparison: ...
    async def request_heatmap(self, room_id: RoomId) -> bool: ...
    async def heatmap(self, room_id: RoomId) -> HeatmapView: ...
    async def process_heatmap_queue(self) -> RoomId | None: ...
    async def suitable_spots(
        self,
        room_id: RoomId,
        light_class: LightClass,
        *,
        sun_tolerance: SunTolerance | None = None,
    ) -> SuitableSpots: ...
    async def evaluate_spot(
        self,
        room_id: RoomId,
        x: float,
        y: float,
        height_m: float,
        month: int,
        *,
        on: date | None = None,
    ) -> SpotLight: ...
    async def sun_path(self, local_date: date) -> SunPath: ...

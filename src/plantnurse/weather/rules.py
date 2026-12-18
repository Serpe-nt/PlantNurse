"""The weather rules as pure functions over plain data: no database, no network, no clock.

Hours are stamped with the END of the hour they cover: (hour_end - 1 h, hour_end].
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from plantnurse.clock import local_date, local_to_utc
from plantnurse.domain.enums import UrgentAlertKind, WeatherCondition
from plantnurse.domain.ids import PlantId
from plantnurse.domain.light_weather import OutdoorAlert, WeatherHour, WeatherSummary
from plantnurse.weather import constants as C

HOUR = timedelta(hours=1)
EPS = 1e-9  # float slack on thresholds: 7.0 against 5.0 + 2.0 must compare equal


# --- hours and local dates -------------------------------------------------------------------


def is_forecast_hour(hour_end: datetime, fetched_at: datetime) -> bool:
    """A value is a forecast when its hour had not ended at fetch time."""
    return hour_end > fetched_at


def hour_date(hour_end: datetime, zone: ZoneInfo) -> date:
    """Household date of an hour: the date of its midpoint, so a DST day has 23 or 25 hours."""
    return local_date(hour_end - HOUR / 2, zone)


def day_hour_ends(day: date, zone: ZoneInfo) -> list[datetime]:
    """Every hour_end whose midpoint falls on the household date `day` (23, 24 or 25 of them)."""
    start = local_to_utc(day, time(0), zone) + HOUR / 2
    end = local_to_utc(day + timedelta(days=1), time(0), zone) + HOUR / 2
    first = start.replace(minute=0, second=0, microsecond=0)
    if first < start:
        first += HOUR
    out = []
    while first < end:
        out.append(first)
        first += HOUR
    return out


# --- snow, heating season, condition ---------------------------------------------------------


def albedo(snow_depth_m: float | None) -> float:
    """Ground albedo: 0.6 under snow 0.02 m deep or more, else 0.2 (also when depth is unknown)."""
    if snow_depth_m is not None and snow_depth_m >= C.SNOW_DEPTH_M:
        return C.ALBEDO_SNOW
    return C.ALBEDO_BARE


def heating_season_on(mean_temperature_c: float, threshold_c: float) -> bool:
    """On when the mean is below the threshold; exactly the threshold is off (a mean within float
    noise of it counts as exactly it)."""
    return mean_temperature_c < threshold_c - EPS


def weather_condition(mean_cloud_cover: float) -> WeatherCondition:
    if mean_cloud_cover < C.CLOUD_CLEAR_BELOW:
        return WeatherCondition.clear
    if mean_cloud_cover < C.CLOUD_PARTLY_BELOW:
        return WeatherCondition.partly_cloudy
    return WeatherCondition.overcast


def is_low_light_day(global_light_ratio: float) -> bool:
    return global_light_ratio < C.LOW_LIGHT_RATIO


# --- archive ---------------------------------------------------------------------------------


def latest_complete_year(today: date) -> int:
    """Newest UTC year the archive should hold on household date `today`: last year from 15
    January on (ERA5 runs about five days behind), the year before until then."""
    return today.year - 1 if (today.month, today.day) >= C.ARCHIVE_ROLL_FROM else today.year - 2


def archive_years(latest: int) -> tuple[int, ...]:
    return tuple(range(latest - C.ARCHIVE_YEARS + 1, latest + 1))


def year_hour_count(year: int) -> int:
    """Hours stamped inside a UTC year: 8760, or 8784 in a leap year."""
    return int((datetime(year + 1, 1, 1, tzinfo=UTC) - datetime(year, 1, 1, tzinfo=UTC)) / HOUR)


def max_gap_hours(year: int) -> int:
    """Radiation-less hours an archive year may hold and still count as complete (1%)."""
    return int(C.ARCHIVE_MAX_GAP_FRACTION * year_hour_count(year))


def year_is_complete(year: int, hours_held: int) -> bool:
    """A year is complete with every hour, or with gaps (hours left out) within the 1% allowance."""
    return hours_held >= year_hour_count(year) - max_gap_hours(year)


def retry_delay(failures: int) -> timedelta:
    """Wait after the `failures`-th consecutive failed archive fetch: 15 min, doubling, capped."""
    doublings = min(max(failures - 1, 0), 16)  # far past the cap; keeps the product small
    delay: timedelta = C.ARCHIVE_RETRY_DELAY * 2**doublings
    return min(delay, C.ARCHIVE_RETRY_CAP)


def monthly_mean_daily(sums_wh: Sequence[float], hours: Sequence[int]) -> tuple[float | None, ...]:
    """Mean daily global radiation (Wh/m2/day) per calendar month, None for a month without hours."""
    return tuple(s / (n / 24.0) if n else None for s, n in zip(sums_wh, hours, strict=True))


def dark_months(means: Sequence[float | None], fraction: float) -> tuple[int, ...]:
    """Months (1-12) whose mean daily light is under `fraction` of the brightest month's."""
    present = [m for m in means if m is not None]
    if not present or max(present) <= 0:
        return ()
    brightest = max(present)
    # compare the ratio, not fraction * brightest: exactly 40% must not tip over on float rounding
    return tuple(i + 1 for i, m in enumerate(means) if m is not None and m / brightest < fraction)


# --- summary ---------------------------------------------------------------------------------


def summarize(
    day: date,
    hours: Sequence[WeatherHour],
    daytime: Sequence[bool],
    month_mean_daily_wh: float | None,
) -> WeatherSummary | None:
    """One-line facts of a household date from every one of its hours; None when the hours lack
    cloud cover or temperature altogether. `daytime[i]` says hour i has the sun up at some sub-step
    (all hours count when none does)."""
    chosen = [h for h, d in zip(hours, daytime, strict=True) if d] or list(hours)
    clouds = [h.cloud_cover for h in chosen if h.cloud_cover is not None]
    temps = [h.temperature_c for h in hours if h.temperature_c is not None]
    if not clouds or not temps:
        return None
    mean_cloud = sum(clouds) / len(clouds)
    shortwave = [h.shortwave_radiation for h in hours]
    ratio: float | None = None
    if month_mean_daily_wh and month_mean_daily_wh > 0 and None not in shortwave:
        ratio = sum(s for s in shortwave if s is not None) / month_mean_daily_wh
    return WeatherSummary(
        local_date=day,
        condition=weather_condition(mean_cloud),
        mean_daytime_cloud_cover=mean_cloud,
        max_temperature_c=max(temps),
        min_temperature_c=min(temps),
        precipitation_mm=sum(h.precipitation_mm or 0.0 for h in hours),
        low_light_day=None if ratio is None else is_low_light_day(ratio),
        global_light_ratio=ratio,
        is_forecast=any(h.is_forecast for h in hours),
    )


# --- rain ------------------------------------------------------------------------------------


def rain_total(
    measured: Sequence[WeatherHour], period_end: datetime, since: datetime | None = None
) -> float:
    """Precipitation (mm) over the 24 hours ending at `period_end`, measured hours only. `since`
    clips the window: only hours that end after it count (a plant saw no rain before it was there)."""
    start = period_end - C.RAIN_WINDOW
    if since is not None:
        start = max(start, since)
    return sum(
        h.precipitation_mm
        for h in measured
        if not h.is_forecast and h.precipitation_mm is not None and start < h.hour_end <= period_end
    )


# --- outdoor alerts --------------------------------------------------------------------------


def window_hours(
    forecast: Sequence[WeatherHour], now: datetime, th: C.AlertThresholds = C.ALERT_THRESHOLDS
) -> list[WeatherHour]:
    """Forecast hours ending in (now, now + 36 h], ascending."""
    return sorted(
        (h for h in forecast if h.is_forecast and now < h.hour_end <= now + th.window),
        key=lambda h: h.hour_end,
    )


def outdoor_alerts(
    plant_id: PlantId,
    hours: Sequence[WeatherHour],
    now: datetime,
    min_temperature_c: float,
    zone: ZoneInfo,
    beam_reaches: Callable[[WeatherHour], bool],
    th: C.AlertThresholds = C.ALERT_THRESHOLDS,
) -> tuple[OutdoorAlert, ...]:
    """Frost, heat and gust alerts (at most one each, for the first qualifying hour) over `hours`,
    the forecast window. `beam_reaches` says whether the beam reaches the plant in that hour."""
    frost_limit = min_temperature_c + th.frost_margin_c
    temps = [h.temperature_c for h in hours if h.temperature_c is not None]
    gusts = [h.wind_gusts_ms for h in hours if h.wind_gusts_ms is not None]
    found: list[tuple[UrgentAlertKind, WeatherHour, float, float]] = []
    first = next(
        (h for h in hours if h.temperature_c is not None and h.temperature_c <= frost_limit + EPS),
        None,
    )
    if first is not None:
        found.append((UrgentAlertKind.frost, first, min(temps), frost_limit))
    hot = [
        h
        for h in hours
        if h.temperature_c is not None
        and h.direct_normal_irradiance is not None
        and h.temperature_c >= th.heat_temp_c - EPS
        and h.direct_normal_irradiance >= th.heat_dni_wm2 - EPS
        and beam_reaches(h)
    ]
    if hot:
        peak = max(h.temperature_c for h in hot if h.temperature_c is not None)
        found.append((UrgentAlertKind.heat, hot[0], peak, th.heat_temp_c))
    first = next(
        (h for h in hours if h.wind_gusts_ms is not None and h.wind_gusts_ms >= th.gust_ms - EPS),
        None,
    )
    if first is not None:
        found.append((UrgentAlertKind.gust, first, max(gusts), th.gust_ms))
    alerts = []
    for kind, hour, value, threshold in found:
        day = hour_date(hour.hour_end, zone)
        alerts.append(
            OutdoorAlert(
                plant_id=plant_id,
                kind=kind,
                urgent=hour.hour_end <= now + th.urgent_within,
                first_hour_end=hour.hour_end,
                local_date=day,
                value=value,
                threshold=threshold,
                key=f"{kind.value}:{plant_id}:{day.isoformat()}",
            )
        )
    return tuple(alerts)

"""Constants of the weather package (T20). One module, one note per value.

Shared numbers (frost margin, heat and gust limits, heating season, rain event size, dark-month
fraction) come from `plantnurse.config.DEFAULTS` and are only collected here, never repeated.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Final

from plantnurse.config import DEFAULTS
from plantnurse.light import constants as light_constants

# --- Open-Meteo ------------------------------------------------------------------------------
FORECAST_URL: Final = "https://api.open-meteo.com/v1/forecast"  # also serves the recent past
ARCHIVE_URL: Final = "https://archive-api.open-meteo.com/v1/archive"  # ERA5, five days behind
GEOCODING_URL: Final = "https://geocoding-api.open-meteo.com/v1/search"
CLIENT_NAME: Final = "weather-client/1.0"  # generic User-Agent: no project name, no contact details
CONNECT_TIMEOUT_S: Final = 10.0  # starting value
READ_TIMEOUT_S: Final = 30.0  # starting value
MAX_RETRIES: Final = 3  # retries after the first try, on timeouts, transport errors and 5xx
BACKOFF_BASE_S: Final = 1.0  # waits 1 s, 2 s, 4 s between tries
TIME_ZONE_PARAM: Final = (
    "GMT"  # the only zone ever requested: Open-Meteo ignores DST inside a request
)
TIME_FORMAT_PARAM: Final = "unixtime"  # seconds since the epoch; no zone to misread
WIND_UNIT_PARAM: Final = "ms"  # wind and gusts in m/s

# Open-Meteo variable name -> WeatherHour field. Radiation is the mean over the PRECEDING hour.
FORECAST_VARIABLES: Final = {
    "direct_radiation": "direct_radiation",  # horizontal beam
    "direct_normal_irradiance": "direct_normal_irradiance",
    "diffuse_radiation": "diffuse_radiation",
    "shortwave_radiation": "shortwave_radiation",  # global horizontal
    "cloud_cover": "cloud_cover",
    "temperature_2m": "temperature_c",
    "relative_humidity_2m": "relative_humidity",
    "precipitation": "precipitation_mm",
    "wind_speed_10m": "wind_speed_ms",
    "wind_gusts_10m": "wind_gusts_ms",
    "snow_depth": "snow_depth_m",
}
# Open-Meteo variable name -> weather_archive_hourly column.
ARCHIVE_VARIABLES: Final = {
    "direct_radiation": "beam_horizontal",
    "direct_normal_irradiance": "dni",
    "diffuse_radiation": "dhi",
    "shortwave_radiation": "ghi",
    "temperature_2m": "temperature_c",
    "snow_depth": "snow_depth_m",
}

# --- Geocoding -------------------------------------------------------------------------------
GEOCODE_COUNT: Final = 5  # candidates asked for and returned at most
GEOCODE_LANGUAGE: Final = "en"  # starting value
GEOCODE_LANGUAGE_CYRILLIC: Final = "uk"  # asked again when "en" finds nothing for Cyrillic text
GEOCODE_TEXT_MAX: Final = 100  # characters
COORDINATE_DECIMALS: Final = 2  # city level only: 0.01 degrees

# --- Sync ------------------------------------------------------------------------------------
SYNC_INTERVAL: Final = timedelta(hours=3)  # no request within this of the last good sync
SYNC_SLACK: Final = timedelta(seconds=30)  # job slot lands slightly early: do not skip it
PAST_DAYS: Final = 5  # recent past asked for: enough for the 120-hour heating-season mean
FORECAST_DAYS: Final = 3

# --- Snow and ground albedo ------------------------------------------------------------------
SNOW_DEPTH_M: Final = 0.02  # snow at least this deep covers the ground
ALBEDO_SNOW: Final = 0.6  # starting value
ALBEDO_BARE: Final = 0.2  # starting value

# --- Archive ---------------------------------------------------------------------------------
ARCHIVE_YEARS: Final = 3  # complete UTC calendar years held
ARCHIVE_ROLL_FROM: Final = (1, 15)  # (month, day): from here a newer complete year may be fetched
ARCHIVE_RETRY_DELAY: Final = timedelta(
    minutes=15
)  # starting value: wait after the first failed fetch
ARCHIVE_RETRY_CAP: Final = timedelta(
    hours=24
)  # starting value: the wait doubles per failure up to this
ARCHIVE_MAX_GAP_FRACTION: Final = (
    0.01  # starting value: share of a year's hours that may lack radiation
)

# --- Sun positions ---------------------------------------------------------------------------
SUN_SCHEME: Final = (
    f"{light_constants.SUBSTEP_MINUTES}min"  # the sub-step scheme of the stored data
)

# --- Rules -----------------------------------------------------------------------------------
CLOUD_CLEAR_BELOW: Final = 25.0  # percent; clear under this
CLOUD_PARTLY_BELOW: Final = 70.0  # percent; partly cloudy under this, overcast from it
LOW_LIGHT_RATIO: Final = 0.5  # a day under this share of the month's mean day is a low-light day
RAIN_WINDOW: Final = timedelta(hours=24)  # period ending at the newest measured hour
HEATING_HOURS: Final = DEFAULTS.heating_season_days * 24  # measured hours in the heating mean


@dataclass(frozen=True)
class AlertThresholds:
    """The outdoor alert limits (light-weather.md Weather rule 10)."""

    frost_margin_c: float
    window: timedelta
    urgent_within: timedelta
    heat_temp_c: float
    heat_dni_wm2: float
    gust_ms: float


ALERT_THRESHOLDS: Final = AlertThresholds(
    frost_margin_c=DEFAULTS.frost_margin_c,
    window=DEFAULTS.frost_warn_within,
    urgent_within=DEFAULTS.frost_urgent_within,
    heat_temp_c=DEFAULTS.heat_temp_c,
    heat_dni_wm2=float(DEFAULTS.heat_dni_wm2),
    gust_ms=round(DEFAULTS.gust_kmh / 3.6, 2),  # 60 km/h = 16.67 m/s
)

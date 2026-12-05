"""Writes the recorded Open-Meteo fixtures in tests/e2e/fixtures/weather/ (run it to regenerate them).

    uv run python tests/e2e/fixtures/weather/generate.py

The numbers are synthetic but follow Open-Meteo's response format exactly: UTC (utc_offset_seconds 0),
Unix timestamps, hourly series of equal length, radiation in W/m2. Berlin lies at 52.52 N, 13.41 E.
No randomness: every value is a function of the hour, so the files never change between runs.
"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).parent
LAT, LON, ELEVATION = 52.52, 13.41, 38.0
FORECAST_FIRST = datetime(2026, 11, 20, tzinfo=UTC)
FORECAST_LAST = datetime(2027, 1, 31, 23, tzinfo=UTC)
ARCHIVE_YEARS = (2023, 2024, 2025)
# Cloud cover of each day in turn: clear days and overcast days alternate, with partly cloudy between.
CLOUD_PATTERN = (5, 10, 95, 60, 100, 15, 90, 40, 0, 100)
FORECAST_UNITS = {
    "time": "unixtime",
    "direct_radiation": "W/m2",
    "direct_normal_irradiance": "W/m2",
    "diffuse_radiation": "W/m2",
    "shortwave_radiation": "W/m2",
    "cloud_cover": "%",
    "temperature_2m": "C",
    "relative_humidity_2m": "%",
    "precipitation": "mm",
    "wind_speed_10m": "m/s",
    "wind_gusts_10m": "m/s",
    "snow_depth": "m",
}


def sun(at: datetime) -> float:
    """The sine of the sun's elevation (0 when it is below the horizon)."""
    day = at.timetuple().tm_yday
    decl = math.radians(-23.44) * math.cos(math.radians(360 / 365 * (day + 10)))
    solar_hour = at.hour + at.minute / 60 + LON / 15
    hour_angle = math.radians(15 * (solar_hour - 12))
    lat = math.radians(LAT)
    s = math.sin(lat) * math.sin(decl) + math.cos(lat) * math.cos(decl) * math.cos(hour_angle)
    return max(s, 0.0)


def radiation(at: datetime, cloud: float) -> tuple[int, int, int, int]:
    """(beam on the horizontal, direct normal, diffuse, global horizontal) in W/m2."""
    s = sun(at)
    if s <= 0.0:
        return 0, 0, 0, 0
    clear_ghi = 1000.0 * s**1.15
    clear_dni = 950.0 * (1 - math.exp(-8 * s)) * 0.9
    c = cloud / 100
    ghi = clear_ghi * (1 - 0.75 * c**3)
    dni = clear_dni * (1 - c) ** 1.5
    beam = dni * s
    diffuse = max(ghi - beam, 0.0)
    return round(beam), round(dni), round(diffuse), round(beam + diffuse)


def cloud_of(at: datetime) -> float:
    index = (at.date() - FORECAST_FIRST.date()).days % len(CLOUD_PATTERN)
    return float(CLOUD_PATTERN[index])


def temperature(at: datetime) -> float:
    day = at.timetuple().tm_yday
    seasonal = 9.5 - 10.5 * math.cos(math.radians(360 / 365 * (day + 10)))
    swing = 2.5 * math.cos(math.radians(15 * (at.hour - 14)))
    return round(seasonal + swing, 1)


def hours(first: datetime, last: datetime) -> list[datetime]:
    count = int((last - first) / timedelta(hours=1)) + 1
    return [first + timedelta(hours=i) for i in range(count)]


def forecast() -> dict[str, object]:
    stamps = hours(FORECAST_FIRST, FORECAST_LAST)
    cols: dict[str, list[float | int]] = {name: [] for name in FORECAST_UNITS if name != "time"}
    for at in stamps:
        cloud = cloud_of(at)
        beam, dni, diffuse, ghi = radiation(at, cloud)
        cols["direct_radiation"].append(beam)
        cols["direct_normal_irradiance"].append(dni)
        cols["diffuse_radiation"].append(diffuse)
        cols["shortwave_radiation"].append(ghi)
        cols["cloud_cover"].append(int(cloud))
        cols["temperature_2m"].append(temperature(at))
        cols["relative_humidity_2m"].append(int(95 - 25 * sun(at) - (10 if cloud < 30 else 0)))
        cols["precipitation"].append(0.2 if cloud >= 90 and at.hour % 5 == 0 else 0.0)
        cols["wind_speed_10m"].append(round(3.0 + 1.5 * math.sin(at.hour / 3.8), 1))
        cols["wind_gusts_10m"].append(round(7.0 + 3.0 * math.sin(at.hour / 3.8), 1))
        cols["snow_depth"].append(0.0)
    return {
        "latitude": LAT,
        "longitude": LON,
        "generationtime_ms": 0.5,
        "utc_offset_seconds": 0,
        "timezone": "GMT",
        "timezone_abbreviation": "GMT",
        "elevation": ELEVATION,
        "hourly_units": FORECAST_UNITS,
        "hourly": {"time": [int(a.timestamp()) for a in stamps], **cols},
    }


def archive(year: int) -> dict[str, object]:
    stamps = hours(datetime(year, 1, 1, tzinfo=UTC), datetime(year, 12, 31, 23, tzinfo=UTC))
    cols: dict[str, list[float | int]] = {
        "direct_radiation": [],
        "direct_normal_irradiance": [],
        "diffuse_radiation": [],
        "shortwave_radiation": [],
        "temperature_2m": [],
        "snow_depth": [],
    }
    for at in stamps:
        day_index = at.timetuple().tm_yday + year  # a different weather pattern every year
        cloud = float(CLOUD_PATTERN[day_index % len(CLOUD_PATTERN)])
        beam, dni, diffuse, ghi = radiation(at, cloud)
        cols["direct_radiation"].append(beam)
        cols["direct_normal_irradiance"].append(dni)
        cols["diffuse_radiation"].append(diffuse)
        cols["shortwave_radiation"].append(ghi)
        cols["temperature_2m"].append(temperature(at))
        cols["snow_depth"].append(0.0)
    return {
        "latitude": LAT,
        "longitude": LON,
        "generationtime_ms": 0.5,
        "utc_offset_seconds": 0,
        "timezone": "GMT",
        "timezone_abbreviation": "GMT",
        "elevation": ELEVATION,
        "hourly_units": {"time": "unixtime", "direct_radiation": "W/m2", "temperature_2m": "C"},
        "hourly": {"time": [int(a.timestamp()) for a in stamps], **cols},
    }


GEOCODING = {
    "results": [
        {
            "id": 2950159,
            "name": "Berlin",
            "latitude": 52.52437,
            "longitude": 13.41053,
            "elevation": 74.0,
            "feature_code": "PPLC",
            "country_code": "DE",
            "admin1_id": 2950157,
            "timezone": "Europe/Berlin",
            "population": 3426354,
            "country_id": 2921044,
            "country": "Germany",
            "admin1": "Berlin",
        }
    ],
    "generationtime_ms": 0.7,
}


def write(name: str, payload: object) -> None:
    (HERE / name).write_text(json.dumps(payload, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    write("geocoding_berlin.json", GEOCODING)
    write("forecast.json", forecast())
    for y in ARCHIVE_YEARS:
        write(f"archive_{y}.json", archive(y))

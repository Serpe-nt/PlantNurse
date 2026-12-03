"""A stand-in for the three Open-Meteo services, served through httpx.MockTransport.

Replies are recorded fixtures (tests/weather/fixtures, hand-built in the documented response shapes)
or built from `WeatherHour` lists. Nothing here touches the network. Every request is kept so a test
can check what was asked.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Collection, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from plantnurse.domain.light_weather import GeocodeCandidate, WeatherHour
from plantnurse.weather import constants as C

FIXTURES = Path(__file__).parent / "fixtures"
HOUR = timedelta(hours=1)
FORECAST_HOST = "api.open-meteo.com"
ARCHIVE_HOST = "archive-api.open-meteo.com"
GEOCODING_HOST = "geocoding-api.open-meteo.com"


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return data


def forecast_payload(hours: Sequence[WeatherHour]) -> dict[str, Any]:
    """A forecast reply for these hours (hour_end becomes the Unix timestamp)."""
    ordered = sorted(hours, key=lambda h: h.hour_end)
    hourly: dict[str, Any] = {"time": [int(h.hour_end.timestamp()) for h in ordered]}
    for name, field in C.FORECAST_VARIABLES.items():
        hourly[name] = [getattr(h, field) for h in ordered]
    return {
        "latitude": 52.52,
        "longitude": 13.41,
        "utc_offset_seconds": 0,
        "timezone": "GMT",
        "timezone_abbreviation": "GMT",
        "hourly": hourly,
    }


def default_ghi(hour_end: datetime) -> float:
    """A smooth, seasonal, daylight-shaped global radiation (W/m2) for the archive."""
    mid = hour_end - HOUR / 2
    season = 0.55 + 0.45 * math.cos(2 * math.pi * (mid.timetuple().tm_yday - 172) / 365.0)
    shape = max(0.0, math.sin(math.pi * (mid.hour + mid.minute / 60 - 6.5) / 12.0))
    return round(800.0 * season * shape, 1)


def archive_payload(
    start: date,
    end: date,
    ghi_of: Callable[[datetime], float] = default_ghi,
    null_hours: Collection[datetime] = (),
) -> dict[str, Any]:
    """An archive reply for whole days start..end (hour_end from start 00:00 to end 23:00 UTC)."""
    first = datetime(start.year, start.month, start.day, tzinfo=UTC)
    n = ((end - start).days + 1) * 24
    ends = [first + i * HOUR for i in range(n)]
    ghi = [ghi_of(h) for h in ends]
    hourly: dict[str, Any] = {
        "time": [int(h.timestamp()) for h in ends],
        "direct_radiation": [round(g * 0.6, 1) for g in ghi],
        "direct_normal_irradiance": [round(g * 0.9, 1) for g in ghi],
        "diffuse_radiation": [round(g * 0.4, 1) for g in ghi],
        "shortwave_radiation": ghi,
        "temperature_2m": [10.0] * n,
        "snow_depth": [0.0] * n,
    }
    for i, h in enumerate(ends):
        if h in null_hours:  # a hole in the reanalysis: no radiation known for this hour
            for name in (
                "direct_radiation",
                "direct_normal_irradiance",
                "diffuse_radiation",
                "shortwave_radiation",
            ):
                hourly[name][i] = None
    return {
        "latitude": 52.52,
        "longitude": 13.41,
        "utc_offset_seconds": 0,
        "timezone": "GMT",
        "timezone_abbreviation": "GMT",
        "hourly": hourly,
    }


def geocoding_payload(candidates: Sequence[GeocodeCandidate]) -> dict[str, Any]:
    if not candidates:
        return {"generationtime_ms": 0.3}
    return {
        "results": [
            {
                "id": 1000 + i,
                "name": c.city,
                "latitude": c.latitude,
                "longitude": c.longitude,
                "elevation": c.elevation_m,
                "country_code": c.country_code,
                "timezone": c.time_zone,
                "country": c.country,
                "admin1": c.region,
            }
            for i, c in enumerate(candidates)
        ],
        "generationtime_ms": 0.4,
    }


class FakeOpenMeteo:
    """Serves the three endpoints and records every request."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.forecast_hours: list[WeatherHour] = []
        self.forecast_raw: dict[str, Any] | None = None  # a recorded reply, served as it is
        self.forecast_status = 200
        self.timeouts_before_reply = 0  # raise a timeout this many times first
        self.archive_fail_years: set[int] = set()  # these years answer 503
        self.archive_ghi: Callable[[datetime], float] = default_ghi
        self.archive_truncate_years: set[int] = set()  # these years lose their last day
        self.archive_null_hours: set[datetime] = set()  # hours whose radiation is null
        self.geocode: Sequence[GeocodeCandidate] | dict[str, Any] | None = ()  # None: 503
        self.transport = httpx.MockTransport(self._handle)

    def to(self, host: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.host == host]

    def archive_years_asked(self) -> list[int]:
        return [int(r.url.params["start_date"][:4]) for r in self.to(ARCHIVE_HOST)]

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host = request.url.host
        if host in (
            FORECAST_HOST,
            ARCHIVE_HOST,
        ):  # the UTC rule, checked on every request of every test
            params = request.url.params
            assert params.get("timezone") == "GMT", "weather requests must ask for UTC"
            assert params.get("timeformat") == "unixtime", "weather requests must ask for Unix time"
        if host == FORECAST_HOST:
            if self.timeouts_before_reply > 0:
                self.timeouts_before_reply -= 1
                raise httpx.ReadTimeout("simulated", request=request)
            if self.forecast_status != 200:
                return httpx.Response(self.forecast_status, json={"error": True, "reason": "x"})
            payload = self.forecast_raw or forecast_payload(self.forecast_hours)
            return httpx.Response(200, json=payload)
        if host == ARCHIVE_HOST:
            start = date.fromisoformat(request.url.params["start_date"])
            end = date.fromisoformat(request.url.params["end_date"])
            if start.year in self.archive_fail_years:
                return httpx.Response(503, json={"error": True, "reason": "x"})
            if start.year in self.archive_truncate_years:
                end -= timedelta(days=1)
            return httpx.Response(
                200, json=archive_payload(start, end, self.archive_ghi, self.archive_null_hours)
            )
        if host == GEOCODING_HOST:
            if self.geocode is None:
                return httpx.Response(503, json={"error": True, "reason": "x"})
            if isinstance(self.geocode, dict):
                return httpx.Response(200, json=self.geocode)
            return httpx.Response(200, json=geocoding_payload(self.geocode))
        raise AssertionError(f"request to an unexpected host: {host}")

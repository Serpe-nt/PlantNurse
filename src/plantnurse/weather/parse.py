"""Open-Meteo responses to plain values (pure). A reply that is not UTC, not in Unix time or not
rectangular is refused: nothing from it is stored."""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from plantnurse.domain.light_weather import GeocodeCandidate
from plantnurse.weather import constants as C


class OpenMeteoError(Exception):
    """The service gave no usable answer: network, status or shape. Carries no request detail."""


@dataclass(frozen=True, slots=True)
class ForecastHour:
    hour_end: datetime
    direct_radiation: float | None
    direct_normal_irradiance: float | None
    diffuse_radiation: float | None
    shortwave_radiation: float | None
    cloud_cover: float | None
    temperature_c: float | None
    relative_humidity: float | None
    precipitation_mm: float | None
    wind_speed_ms: float | None
    wind_gusts_ms: float | None
    snow_depth_m: float | None


@dataclass(frozen=True, slots=True)
class ArchiveHour:
    hour_end: datetime
    beam_horizontal: float | None
    dni: float | None
    dhi: float | None
    ghi: float | None
    temperature_c: float | None
    snow_depth_m: float | None


def _number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise OpenMeteoError("non-numeric value")
    try:
        number = float(value)
    except OverflowError:  # an integer too large for a float
        raise OpenMeteoError("non-numeric value") from None
    return None if math.isnan(number) else number


def _hourly(
    payload: Any, variables: Mapping[str, str]
) -> tuple[list[datetime], dict[str, list[Any]]]:
    if not isinstance(payload, Mapping):
        raise OpenMeteoError("response is not an object")
    if payload.get("utc_offset_seconds", 0) != 0:
        raise OpenMeteoError("response is not in UTC")  # the UTC rule: never trust a local series
    hourly = payload.get("hourly")
    if not isinstance(hourly, Mapping) or not isinstance(hourly.get("time"), list):
        raise OpenMeteoError("no hourly series")
    stamps = hourly["time"]
    if any(isinstance(t, bool) or not isinstance(t, int) for t in stamps):
        raise OpenMeteoError("timestamps are not Unix seconds")
    try:
        times = [datetime.fromtimestamp(t, UTC) for t in stamps]
    except (ValueError, OverflowError, OSError):  # seconds outside what a datetime holds
        raise OpenMeteoError("timestamps are not Unix seconds") from None
    series: dict[str, list[Any]] = {}
    for name in variables:
        values = hourly.get(name)
        if not isinstance(values, list) or len(values) != len(times):
            raise OpenMeteoError("series length differs from time")
        series[name] = values
    return times, series


def parse_forecast(payload: Any) -> list[ForecastHour]:
    """Hourly rows, ascending, each stamped with the END of its hour."""
    times, series = _hourly(payload, C.FORECAST_VARIABLES)
    rows = []
    for i, hour_end in enumerate(times):
        fields = {attr: _number(series[name][i]) for name, attr in C.FORECAST_VARIABLES.items()}
        rows.append(ForecastHour(hour_end=hour_end, **fields))
    _check_order(times)
    return rows


def parse_archive(payload: Any) -> list[ArchiveHour]:
    times, series = _hourly(payload, C.ARCHIVE_VARIABLES)
    rows = []
    for i, hour_end in enumerate(times):
        fields = {col: _number(series[name][i]) for name, col in C.ARCHIVE_VARIABLES.items()}
        rows.append(ArchiveHour(hour_end=hour_end, **fields))
    _check_order(times)
    return rows


def _check_order(times: Sequence[datetime]) -> None:
    if any(b <= a for a, b in itertools.pairwise(times)):
        raise OpenMeteoError("timestamps are not strictly ascending")


def parse_geocoding(payload: Any, limit: int = C.GEOCODE_COUNT) -> tuple[GeocodeCandidate, ...]:
    """Up to `limit` candidates in the service's order, coordinates rounded to 0.01 degrees."""
    if not isinstance(payload, Mapping):
        raise OpenMeteoError("response is not an object")
    results = payload.get("results", [])
    if not isinstance(results, list):
        raise OpenMeteoError("results is not a list")
    out: list[GeocodeCandidate] = []
    for item in results:
        if not isinstance(item, Mapping):
            raise OpenMeteoError("result is not an object")
        name, zone = item.get("name"), item.get("timezone")
        lat, lon = _number(item.get("latitude")), _number(item.get("longitude"))
        if (
            not isinstance(name, str)
            or not name.strip()
            or not isinstance(zone, str)
            or lat is None
            or lon is None
        ):
            continue  # a place without a name, zone or coordinates cannot be a household location
        out.append(
            GeocodeCandidate(
                city=name,
                region=_text(item.get("admin1")),
                country=_text(item.get("country")),
                country_code=_text(item.get("country_code")),
                latitude=round(lat, C.COORDINATE_DECIMALS),
                longitude=round(lon, C.COORDINATE_DECIMALS),
                elevation_m=_number(item.get("elevation")) or 0.0,
                time_zone=zone,
            )
        )
        if len(out) == limit:
            break
    return tuple(out)


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None

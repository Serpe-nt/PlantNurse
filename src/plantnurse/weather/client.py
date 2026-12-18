"""The Open-Meteo client: httpx, UTC and Unix time always, bounded retries, no key, no identity."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from datetime import date
from typing import Any

import httpx

from plantnurse.weather import constants as C
from plantnurse.weather.parse import OpenMeteoError

logger = logging.getLogger(__name__)

type Sleep = Callable[[float], Awaitable[None]]


class OpenMeteoClient:
    """Three calls: forecast (with the recent past), archive year and geocoding.

    Requests carry coordinates, dates, variable names and a place name only. Retries (at most
    `MAX_RETRIES`, doubling waits) happen on timeouts, transport errors and 5xx; any other failure
    ends at once. Every failure surfaces as `OpenMeteoError`.
    """

    def __init__(
        self, *, transport: httpx.AsyncBaseTransport | None = None, sleep: Sleep = asyncio.sleep
    ) -> None:
        self._http = httpx.AsyncClient(
            transport=transport,
            headers={"User-Agent": C.CLIENT_NAME},
            timeout=httpx.Timeout(
                connect=C.CONNECT_TIMEOUT_S,
                read=C.READ_TIMEOUT_S,
                write=C.READ_TIMEOUT_S,
                pool=C.CONNECT_TIMEOUT_S,
            ),
        )
        self._sleep = sleep

    async def aclose(self) -> None:
        await self._http.aclose()

    async def forecast(self, latitude: float, longitude: float) -> Any:
        """Hourly series for the past `PAST_DAYS` days and the next `FORECAST_DAYS`, in UTC."""
        return await self._get(
            C.FORECAST_URL,
            {
                **_utc_params(latitude, longitude),
                "hourly": ",".join(C.FORECAST_VARIABLES),
                "wind_speed_unit": C.WIND_UNIT_PARAM,
                "past_days": C.PAST_DAYS,
                "forecast_days": C.FORECAST_DAYS,
            },
        )

    async def archive(self, latitude: float, longitude: float, start: date, end: date) -> Any:
        """Hourly archive from `start` to `end` (both included), in UTC."""
        return await self._get(
            C.ARCHIVE_URL,
            {
                **_utc_params(latitude, longitude),
                "hourly": ",".join(C.ARCHIVE_VARIABLES),
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
            },
        )

    async def geocode(self, name: str) -> Any:
        """Search in English; a Cyrillic name that finds nothing is asked again in Ukrainian."""
        payload = await self._geocode(name, C.GEOCODE_LANGUAGE)
        if _has_cyrillic(name) and not _has_results(payload):
            return await self._geocode(name, C.GEOCODE_LANGUAGE_CYRILLIC)
        return payload

    async def _geocode(self, name: str, language: str) -> Any:
        return await self._get(
            C.GEOCODING_URL, {"name": name, "count": C.GEOCODE_COUNT, "language": language}
        )

    async def _get(self, url: str, params: Mapping[str, Any]) -> Any:
        failure = "no attempt"
        for attempt in range(C.MAX_RETRIES + 1):
            if attempt:
                await self._sleep(C.BACKOFF_BASE_S * 2 ** (attempt - 1))
            try:
                response = await self._http.get(url, params=dict(params))
            except httpx.RequestError as exc:  # network or body
                failure = type(exc).__name__
                continue
            if response.status_code >= 500:
                failure = f"status {response.status_code}"
                continue
            if response.status_code != 200:
                raise OpenMeteoError(f"status {response.status_code}")
            try:
                return response.json()
            except ValueError:
                raise OpenMeteoError("response is not JSON") from None
        logger.warning("open-meteo request failed", extra={"failure": failure})
        raise OpenMeteoError(failure)


def _utc_params(latitude: float, longitude: float) -> dict[str, Any]:
    """The UTC rule in one place: GMT and Unix time, never `auto` and never a household zone."""
    return {
        "latitude": latitude,
        "longitude": longitude,
        "timezone": C.TIME_ZONE_PARAM,
        "timeformat": C.TIME_FORMAT_PARAM,
    }


def _has_cyrillic(text: str) -> bool:
    return any("\u0400" <= ch <= "\u052f" for ch in text)


def _has_results(payload: Any) -> bool:
    return isinstance(payload, Mapping) and bool(payload.get("results"))

"""QA8: a corrupt Content-Encoding body surfaces as OpenMeteoError, never a raw httpx error."""

from __future__ import annotations

import httpx
import pytest

from plantnurse.weather.client import OpenMeteoClient
from plantnurse.weather.parse import OpenMeteoError


async def _no_sleep(_: float) -> None:
    return None


def _gzip_lie(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200, headers={"content-encoding": "gzip"}, stream=httpx.ByteStream(b"not-gzip-bytes")
    )


async def test_broken_gzip_body_surfaces_as_open_meteo_error() -> None:
    client = OpenMeteoClient(transport=httpx.MockTransport(_gzip_lie), sleep=_no_sleep)
    try:
        with pytest.raises(OpenMeteoError):
            await client.forecast(50.45, 30.52)
    finally:
        await client.aclose()

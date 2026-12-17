"""QA8 batch 2: weather client and pipeline failure paths."""

from __future__ import annotations

import httpx
import pytest

from plantnurse.weather import constants as C
from plantnurse.weather.client import OpenMeteoClient
from plantnurse.weather.parse import OpenMeteoError, parse_forecast


def _payload(stamp: int, value: object) -> dict[str, object]:
    hourly: dict[str, object] = {"time": [stamp]}
    for name in C.FORECAST_VARIABLES:
        hourly[name] = [value]
    return {"utc_offset_seconds": 0, "hourly": hourly}


async def test_bad_gzip_body_is_openmeteo_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, headers={"Content-Encoding": "gzip"}, stream=httpx.ByteStream(b"not gzip")
        )

    async def no_sleep(_: float) -> None:
        return None

    client = OpenMeteoClient(transport=httpx.MockTransport(handler), sleep=no_sleep)
    try:
        with pytest.raises(OpenMeteoError):
            await client.geocode("Kyiv")
    finally:
        await client.aclose()


@pytest.mark.parametrize("stamp", [10**15, -(10**13), 10**400])
def test_out_of_range_timestamp_is_openmeteo_error(stamp: int) -> None:
    with pytest.raises(OpenMeteoError):
        parse_forecast(_payload(stamp, 1.0))


def test_huge_integer_value_is_openmeteo_error() -> None:
    with pytest.raises(OpenMeteoError):
        parse_forecast(_payload(1767225600, 10**400))

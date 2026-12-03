"""Acceptance 1 and the client rules: UTC and Unix time on every request, generic identity, retries."""

from __future__ import annotations

import httpx
import pytest

from plantnurse.domain.enums import UnavailableReason
from plantnurse.domain.errors import NotAvailable
from plantnurse.domain.events import WeatherSyncedEvent
from plantnurse.weather import constants as C
from plantnurse.weather import store
from plantnurse.weather.client import OpenMeteoClient
from plantnurse.weather.parse import OpenMeteoError
from tests.contracts.light_weather import forecast_hours
from tests.weather.conftest import World
from tests.weather.openmeteo import ARCHIVE_HOST, FORECAST_HOST, GEOCODING_HOST, FakeOpenMeteo


def assert_utc_unix(request: httpx.Request) -> None:
    params = request.url.params
    assert params["timezone"] == "GMT", request.url
    assert params["timeformat"] == "unixtime", request.url
    assert "auto" not in str(request.url)
    assert "/" not in params["timezone"]  # not an IANA zone name


async def test_every_request_asks_for_utc_and_unix_time(world: World) -> None:
    await world.set_location()
    world.om.geocode = []
    await world.service.search("Berlin")
    await world.service.sync(force=True)
    await world.service.archive_job()
    forecast = world.om.to(FORECAST_HOST)
    archive = world.om.to(ARCHIVE_HOST)
    assert len(forecast) == 1
    assert len(archive) == 3
    for request in [*forecast, *archive]:
        assert_utc_unix(request)
    assert {r.url.host for r in world.om.requests} == {FORECAST_HOST, ARCHIVE_HOST, GEOCODING_HOST}


async def test_the_client_alone_also_sends_utc_params() -> None:
    om = FakeOpenMeteo()
    om.forecast_hours = []
    client = OpenMeteoClient(transport=om.transport)
    await client.forecast(52.52, 13.41)
    assert_utc_unix(om.requests[0])
    await client.aclose()


async def test_requests_carry_no_identity_and_no_key(world: World) -> None:
    await world.set_location()
    await world.service.sync(force=True)
    world.om.geocode = []
    await world.service.search("Berlin")
    forecast, geocode = world.om.requests
    assert set(forecast.url.params) == {
        "latitude",
        "longitude",
        "timezone",
        "timeformat",
        "hourly",
        "wind_speed_unit",
        "past_days",
        "forecast_days",
    }
    assert set(geocode.url.params) == {"name", "count", "language"}
    for request in (forecast, geocode):
        assert request.headers["user-agent"] == C.CLIENT_NAME
        assert "authorization" not in request.headers
        assert "apikey" not in request.url.params
    assert "@" not in C.CLIENT_NAME


async def test_timeouts_and_retry_budget_are_the_documented_ones() -> None:
    client = OpenMeteoClient(transport=FakeOpenMeteo().transport)
    timeout = client._http.timeout
    assert (timeout.connect, timeout.read) == (10.0, 30.0)
    assert C.MAX_RETRIES == 3
    await client.aclose()


async def test_5xx_is_retried_three_times_with_doubling_waits_then_unavailable(
    world: World,
) -> None:
    await world.set_location()
    world.om.forecast_status = 503
    with pytest.raises(NotAvailable) as err:
        await world.service.sync(force=True)
    assert err.value.reason is UnavailableReason.service_unavailable
    assert len(world.om.to(FORECAST_HOST)) == 4  # the first try and three retries
    assert world.sleeps == [1.0, 2.0, 4.0]
    async with world.db.session() as session:
        assert (
            await store.hourly_rows(
                session,
                1,
                world.clock.now() - C.SYNC_INTERVAL * 100,
                world.clock.now() + C.SYNC_INTERVAL * 100,
            )
            == []
        )


async def test_a_failed_sync_writes_and_emits_nothing(world: World) -> None:
    seen: list[WeatherSyncedEvent] = []

    async def collect(event: WeatherSyncedEvent) -> None:
        seen.append(event)

    world.bus.subscribe(WeatherSyncedEvent, "test.collect", collect)
    loc = await world.set_location()
    world.om.forecast_hours = forecast_hours(world.clock.now())
    world.om.forecast_status = 500
    with pytest.raises(NotAvailable):
        await world.service.sync(force=True)
    await world.bus.drain()
    assert seen == []
    async with world.db.session() as session:
        rows = await store.hourly_rows(
            session,
            loc.id,
            world.clock.now() - 100 * C.SYNC_INTERVAL,
            world.clock.now() + 100 * C.SYNC_INTERVAL,
        )
    assert rows == []
    world.om.forecast_status = 200
    assert (await world.service.sync()).requested is True  # a failure left no sync clock behind


async def test_timeouts_are_retried(world: World) -> None:
    await world.set_location()
    world.om.timeouts_before_reply = 2
    result = await world.service.sync(force=True)
    assert result.requested is True
    assert len(world.om.to(FORECAST_HOST)) == 3
    assert world.sleeps == [1.0, 2.0]


async def test_4xx_is_not_retried(world: World) -> None:
    await world.set_location()
    world.om.forecast_status = 400
    with pytest.raises(NotAvailable):
        await world.service.sync(force=True)
    assert len(world.om.to(FORECAST_HOST)) == 1
    assert world.sleeps == []


async def test_a_reply_that_is_not_json_is_an_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>")

    client = OpenMeteoClient(transport=httpx.MockTransport(handler))
    with pytest.raises(OpenMeteoError):
        await client.forecast(52.52, 13.41)
    await client.aclose()

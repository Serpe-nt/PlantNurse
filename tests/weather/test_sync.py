"""Sync: acceptance 2 to 5, the sync clock, events and the measured/forecast flag."""

from __future__ import annotations

import itertools
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from plantnurse.domain.events import HeatingSeasonChangedEvent, WeatherSyncedEvent
from plantnurse.weather import rules, store
from tests.contracts.light_weather import make_hour, measured_hours
from tests.weather.conftest import World, at
from tests.weather.openmeteo import FORECAST_HOST, load

BERLIN = ZoneInfo("Europe/Berlin")
ELEVEN = {
    "direct_radiation",
    "direct_normal_irradiance",
    "diffuse_radiation",
    "shortwave_radiation",
    "cloud_cover",
    "temperature_2m",
    "relative_humidity_2m",
    "precipitation",
    "wind_speed_10m",
    "wind_gusts_10m",
    "snow_depth",
}


@pytest.mark.parametrize(
    ("fixture", "now", "day", "expected_hours"),
    [
        ("forecast_2026_03_dst.json", at(2026, 3, 30, 12), date(2026, 3, 29), 23),
        ("forecast_2026_10_dst.json", at(2026, 10, 26, 12), date(2026, 10, 25), 25),
    ],
)
async def test_clock_change_days_have_23_and_25_hours_and_no_gap_or_duplicate(
    world: World, fixture: str, now: datetime, day: date, expected_hours: int
) -> None:
    world.clock.set(now)
    loc = await world.set_location()
    world.om.forecast_raw = load(fixture)
    await world.service.sync(force=True)
    await world.service.sync(force=True)  # a repeat must not duplicate anything
    async with world.db.session() as session:
        rows = await store.hourly_rows(session, loc.id, at(2020, 1, 1), at(2030, 1, 1))
    assert len(rows) == 192
    assert all(b.hour_end - a.hour_end == timedelta(hours=1) for a, b in itertools.pairwise(rows))
    assert len({r.hour_end for r in rows}) == len(rows)
    on_day = [r for r in rows if rules.hour_date(r.hour_end, BERLIN) == day]
    assert len(on_day) == expected_hours
    assert len(rules.day_hour_ends(day, BERLIN)) == expected_hours
    summary = await world.service.summary(day)  # every hour of that local date is stored
    assert summary.local_date == day
    ordinary = day - timedelta(days=2)
    assert len(rules.day_hour_ends(ordinary, BERLIN)) == 24


async def test_a_value_stamped_noon_is_the_interval_11_to_12(world: World) -> None:
    world.clock.set(at(2026, 6, 1, 20))
    await world.set_location()
    hours = [
        make_hour(at(2026, 6, 1, h), world.clock.now(), forecast=False, temperature_c=float(h))
        for h in (10, 11, 12, 13)
    ]
    await world.serve(hours)
    covers = await world.service.measured(at(2026, 6, 1, 11), at(2026, 6, 1, 12))
    assert [h.hour_end for h in covers] == [at(2026, 6, 1, 12)]
    assert covers[0].temperature_c == 12.0
    assert await world.service.measured(at(2026, 6, 1, 12), at(2026, 6, 1, 12, 30)) == ()
    both = await world.service.measured(at(2026, 6, 1, 11, 59), at(2026, 6, 1, 12, 1))
    assert [h.hour_end for h in both] == [at(2026, 6, 1, 12)]


async def test_sync_names_all_eleven_variables_and_a_second_sync_makes_no_request(
    world: World,
) -> None:
    await world.set_location()
    first = await world.service.sync()
    assert first.requested is True
    request = world.om.to(FORECAST_HOST)[0]
    assert set(request.url.params["hourly"].split(",")) == ELEVEN
    assert request.url.params["past_days"] == "5"
    assert request.url.params["forecast_days"] == "3"
    assert request.url.params["wind_speed_unit"] == "ms"
    world.clock.advance(timedelta(hours=2, minutes=59))
    second = await world.service.sync()
    assert second.requested is False
    assert second.synced_at == first.synced_at
    assert len(world.om.requests) == 1
    world.clock.advance(timedelta(minutes=1))
    assert (await world.service.sync()).requested is True
    assert (await world.service.sync(force=True)).requested is True
    assert len(world.om.requests) == 3


async def test_snow_sets_ground_albedo_and_hourly_inputs_return_it(world: World) -> None:
    world.clock.set(at(2026, 3, 30, 12))
    loc = await world.set_location()
    world.om.forecast_raw = load("forecast_2026_03_dst.json")
    await world.service.sync(force=True)
    async with world.db.session() as session:
        inputs = await store.hourly_inputs(session, loc.id, at(2026, 3, 24, 23), at(2026, 3, 28))
    by_end = {i.hour_end: i for i in inputs}
    assert by_end[at(2026, 3, 25, 0)].albedo == 0.6  # 0.05 m of snow
    assert by_end[at(2026, 3, 25, 23)].albedo == 0.6
    assert by_end[at(2026, 3, 26, 1)].albedo == 0.2  # 0.019 m: below the 0.02 m threshold
    assert by_end[at(2026, 3, 27, 6)].albedo == 0.2
    noon = by_end[at(2026, 3, 25, 12)]
    assert noon.beam_horizontal > 0 and noon.diffuse_horizontal > 0
    assert not any(i.is_forecast for i in inputs)


def test_albedo_threshold_is_at_least_two_centimetres() -> None:
    assert rules.albedo(0.05) == 0.6
    assert rules.albedo(0.02) == 0.6
    assert rules.albedo(0.019) == 0.2
    assert rules.albedo(0.0) == 0.2
    assert rules.albedo(None) == 0.2  # unknown depth is not snow


async def test_hourly_inputs_skip_forecast_hours_unless_asked_and_never_fill_gaps(
    world: World,
) -> None:
    now = world.clock.now()
    loc = await world.set_location()
    past = make_hour(now - timedelta(hours=2), now, forecast=False, dni=300.0)
    future = make_hour(now + timedelta(hours=2), now, forecast=True, dni=300.0)
    gap = make_hour(now - timedelta(hours=1), now, forecast=False).model_copy(
        update={"direct_radiation": None}
    )
    await world.serve([past, gap, future])
    async with world.db.session() as session:
        measured = await store.hourly_inputs(
            session, loc.id, now - timedelta(days=1), now + timedelta(days=1)
        )
        with_forecast = await store.hourly_inputs(
            session, loc.id, now - timedelta(days=1), now + timedelta(days=1), include_forecast=True
        )
    assert [i.hour_end for i in measured] == [past.hour_end]
    assert [i.hour_end for i in with_forecast] == [past.hour_end, future.hour_end]
    assert [i.is_forecast for i in with_forecast] == [False, True]


async def test_rows_say_whether_their_hour_had_ended_and_a_later_sync_updates_them(
    world: World,
) -> None:
    now = world.clock.now()
    loc = await world.set_location()
    hour = now + timedelta(hours=1)
    await world.serve([make_hour(hour, now, forecast=True, temperature_c=3.0)])
    async with world.db.session() as session:
        (row,) = await store.hourly_rows(session, loc.id, now, now + timedelta(hours=2))
    assert row.is_forecast is True and row.fetched_at == now
    world.clock.advance(timedelta(hours=2))
    world.om.forecast_hours = [
        make_hour(hour, world.clock.now(), forecast=False, temperature_c=4.5)
    ]
    await world.service.sync(force=True)
    async with world.db.session() as session:
        (row,) = await store.hourly_rows(session, loc.id, now, now + timedelta(hours=2))
    assert row.is_forecast is False and row.temperature_c == 4.5
    assert row.fetched_at == world.clock.now()


async def test_sync_emits_weather_synced_once_per_request(world: World) -> None:
    seen: list[WeatherSyncedEvent] = []

    async def collect(event: WeatherSyncedEvent) -> None:
        seen.append(event)

    world.bus.subscribe(WeatherSyncedEvent, "test.synced", collect)
    now = world.clock.now()
    loc = await world.set_location()
    hours = [make_hour(now + timedelta(hours=i), now, forecast=True) for i in (1, 2, 3)]
    await world.serve(hours)
    await world.service.sync()  # throttled: no request, no event
    await world.bus.drain()
    assert len(seen) == 1
    assert seen[0].location_id == loc.id
    assert seen[0].synced_at == now
    assert seen[0].forecast_until == hours[-1].hour_end


async def test_no_location_means_no_request_and_a_typed_result(world: World) -> None:
    result = await world.service.sync(force=True)
    assert (result.location_id, result.requested, result.hours_written, result.synced_at) == (
        None,
        False,
        0,
        None,
    )
    assert world.om.requests == []


async def test_a_location_change_resets_the_sync_clock(world: World) -> None:
    first = await world.set_location()
    await world.service.sync()
    assert (await world.service.sync()).requested is False
    again = await world.set_location(48.14, 11.58, 520.0)  # a different city
    assert again.id != first.id
    assert (await world.service.sync()).requested is True
    await world.clear_location()
    assert (await world.service.sync()).location_id is None
    await world.set_location()
    assert (await world.service.sync()).requested is True


async def test_the_location_handler_tolerates_a_repeat(world: World) -> None:
    loc = await world.set_location()
    await world.service.sync()
    from plantnurse.domain.events import LocationChangedEvent

    event = LocationChangedEvent(location_id=loc.id, occurred_at=world.clock.now())
    await world.service.on_location_changed(event)
    await world.service.on_location_changed(event)
    assert (await world.service.sync()).requested is True


async def test_heating_season_changed_is_emitted_on_the_first_determination_and_on_change(
    world: World,
) -> None:
    seen: list[bool] = []

    async def collect(event: HeatingSeasonChangedEvent) -> None:
        seen.append(event.on)

    world.bus.subscribe(HeatingSeasonChangedEvent, "test.heating", collect)
    now = world.clock.now()
    await world.set_location()
    await world.serve(measured_hours(now, 120, temperature_c=11.9))
    await world.service.sync(force=True)  # the same flag again: no event
    await world.bus.drain()
    assert seen == [True]
    await world.serve(measured_hours(now, 120, temperature_c=12.0))
    await world.bus.drain()
    assert seen == [True, False]


async def test_heating_season_needs_120_measured_hours(world: World) -> None:
    from plantnurse.domain.enums import UnavailableReason
    from plantnurse.domain.errors import NotAvailable

    now = world.clock.now()
    await world.set_location()
    await world.serve(measured_hours(now, 119, temperature_c=5.0))
    with pytest.raises(NotAvailable) as err:
        await world.service.heating_season()
    assert err.value.reason is UnavailableReason.not_computed
    await world.serve(measured_hours(now, 120, temperature_c=5.0))
    assert (await world.service.heating_season()).until == now


async def test_heating_boundary_is_below_twelve() -> None:
    assert rules.heating_season_on(11.9, 12.0) is True
    assert rules.heating_season_on(12.0, 12.0) is False
    assert rules.heating_season_on(12.1, 12.0) is False


async def test_attributions_are_exactly_the_two_texts(world: World) -> None:
    assert world.service.attributions() == (
        "Weather data by Open-Meteo.com",
        "Generated using Copernicus Climate Change Service information",
    )
    await world.set_location()
    assert world.service.attributions()[0] == "Weather data by Open-Meteo.com"


async def test_job_slots_three_hours_apart_each_request(world: World) -> None:
    """QA L1 bug 2: the request takes time, so the stamp trails the slot; the next slot must still run."""
    await world.set_location()
    real = world.service._client.forecast

    async def slow(lat: float, lon: float) -> dict[str, object]:
        out = await real(lat, lon)
        world.clock.advance(timedelta(seconds=2))  # request latency
        return out  # type: ignore[no-any-return]

    world.service._client.forecast = slow  # type: ignore[assignment,method-assign]
    slot = at(2026, 6, 1, 3, 0)
    world.clock.set(slot + timedelta(seconds=7))
    assert (await world.service.sync()).requested
    world.clock.set(slot + timedelta(hours=3, seconds=7))
    assert (await world.service.sync()).requested
    world.clock.set(
        slot + timedelta(hours=5, minutes=50)
    )  # well inside the interval: still skipped
    assert not (await world.service.sync()).requested

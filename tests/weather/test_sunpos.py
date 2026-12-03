"""Acceptance 8: sun positions are computed once per location and year; closed forms and symmetry."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from plantnurse.light import solar
from plantnurse.weather import rules, sunpos
from plantnurse.weather.sun import SunPositions
from tests.contracts.light_weather import make_hour
from tests.weather.conftest import World, at

HOUR = timedelta(hours=1)


class Spy:
    """Wraps T11's solar function and counts calls by (first hour of the call)."""

    def __init__(self, real: Callable[..., solar.SunPositions]) -> None:
        self.real = real
        self.calls: list[tuple[float, datetime, int]] = []

    def __call__(self, location: solar.Location, hour_ends: list[datetime]) -> solar.SunPositions:
        self.calls.append((location.latitude, hour_ends[0], len(hour_ends)))
        return self.real(location, hour_ends)


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> Spy:
    spied = Spy(solar.sun_positions_for_hours)
    monkeypatch.setattr(solar, "sun_positions_for_hours", spied)
    return spied


async def test_one_solar_call_per_location_and_year_across_repeated_reads(
    world: World, spy: Spy
) -> None:
    now = world.clock.now()
    first = await world.set_location()
    day = date(2026, 11, 29)
    hours = [
        make_hour(end, now, forecast=False)
        for end in rules.day_hour_ends(day, ZoneInfo("Europe/Berlin"))
    ]
    await world.serve(hours)
    for _ in range(3):
        await world.service.summary(day)
    sun = SunPositions(world.db, world.clock)  # a second reader, as the pipeline will be
    await sun.ensure(first.id, 52.52, 13.41, 38.0, 2026)
    await sun.ensure(first.id, 52.52, 13.41, 38.0, 2026)
    assert [(c[1].year, c[2]) for c in spy.calls] == [(2026, 8760)]
    second = await world.set_location(48.14, 11.58, 520.0)  # another location: its own call
    await sun.ensure(second.id, 48.14, 11.58, 520.0, 2026)
    await sun.ensure(second.id, 48.14, 11.58, 520.0, 2025)
    assert sorted((c[0], c[1].year) for c in spy.calls) == [
        (48.14, 2025),
        (48.14, 2026),
        (52.52, 2026),
    ]


async def test_concurrent_first_reads_compute_once(world: World, spy: Spy) -> None:
    import asyncio

    loc = await world.set_location()
    sun = SunPositions(world.db, world.clock)
    await asyncio.gather(*(sun.ensure(loc.id, 52.52, 13.41, 38.0, 2026) for _ in range(4)))
    assert len(spy.calls) == 1


async def test_the_stored_year_matches_a_direct_computation(world: World) -> None:
    loc = await world.set_location()
    sun = SunPositions(world.db, world.clock)
    stored = await sun.ensure(loc.id, 52.52, 13.41, 38.0, 2026)
    read_back = await sun.read(loc.id, 2026)
    assert read_back is not None
    hour = at(2026, 6, 21, 11)
    direct = solar.sun_positions_for_hours(solar.Location(52.52, 13.41, 38.0), [hour])
    for got in (stored.at(hour), read_back.at(hour)):
        assert np.allclose(got[0], direct.azimuth_deg[0], atol=1e-3)
        assert np.allclose(got[1], direct.apparent_elevation_deg[0], atol=1e-3)
        assert np.allclose(got[2], direct.e0n[0], atol=1e-2)
    assert stored.hours == 8760
    assert (await sun.read(loc.id, 2027)) is None


def test_encode_decode_round_trip_is_deterministic_and_compact() -> None:
    year = sunpos.compute_year(50.0, 8.0, 100.0, 2025)
    blob = sunpos.encode(year)
    assert blob == sunpos.encode(year)
    assert len(blob) < 1_000_000  # a year of 12 sub-steps per hour in under a megabyte
    back = sunpos.decode(2025, blob)
    assert np.allclose(back.azimuth_deg, year.azimuth_deg, atol=1e-3)
    assert np.allclose(back.apparent_elevation_deg, year.apparent_elevation_deg, atol=1e-3)


def test_an_hour_outside_the_year_or_off_the_hour_is_refused() -> None:
    year = sunpos.compute_year(50.0, 8.0, 100.0, 2026)
    with pytest.raises(ValueError, match="inside this year"):
        year.at(datetime(2027, 1, 1, 0, 0, tzinfo=UTC))
    with pytest.raises(ValueError, match="inside this year"):
        year.at(datetime(2026, 5, 1, 10, 30, tzinfo=UTC))
    assert year.index(datetime(2026, 1, 1, 0, 0, tzinfo=UTC)) == 0
    assert year.index(datetime(2026, 12, 31, 23, 0, tzinfo=UTC)) == 8759


def _day_peak(year: sunpos.SunYear, day: datetime) -> tuple[float, float]:
    """(highest apparent elevation, its azimuth) over the sub-steps of a UTC day."""
    az: list[float] = []
    el: list[float] = []
    for h in range(1, 25):
        a, e, _ = year.at(day + h * HOUR)
        az.extend(a)
        el.extend(e)
    i = int(np.argmax(el))
    return float(el[i]), float(az[i])


def test_equinox_noon_is_due_south_at_the_complement_of_latitude_and_mirrors_in_the_south() -> None:
    day = datetime(2026, 3, 20, tzinfo=UTC)
    north = _day_peak(sunpos.compute_year(50.0, 8.0, 0.0, 2026), day)
    south = _day_peak(sunpos.compute_year(-50.0, 8.0, 0.0, 2026), day)
    # equinox (declination about -0.1 degrees on 20 March 2026), refraction adds a little
    assert north[0] == pytest.approx(40.0, abs=0.5)
    assert south[0] == pytest.approx(40.0, abs=0.5)
    assert abs(north[1] - 180.0) < 4.0  # the sun culminates in the south ...
    assert min(south[1], 360.0 - south[1]) < 4.0  # ... and in the north in the southern hemisphere


def test_polar_night_has_no_sun_up_all_day() -> None:
    year = sunpos.compute_year(78.0, 15.0, 0.0, 2026)
    day = datetime(2026, 12, 21, tzinfo=UTC)
    assert _day_peak(year, day)[0] < 0.0
    midsummer = _day_peak(year, datetime(2026, 6, 21, tzinfo=UTC))
    assert midsummer[0] > 30.0


def test_a_leap_year_has_8784_hours() -> None:
    assert sunpos.compute_year(50.0, 8.0, 0.0, 2024).hours == 8784

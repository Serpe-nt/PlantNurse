"""QA round 9 batch Q32: weather parse, rules and archive means."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.config import DEFAULTS
from plantnurse.domain.light_weather import WeatherHour
from plantnurse.weather import rules, store
from plantnurse.weather.parse import parse_geocoding
from plantnurse.weather.service import _mean_temperature


def _place(name: object) -> dict[str, object]:
    return {
        "name": name,
        "timezone": "Europe/Berlin",
        "latitude": 52.52,
        "longitude": 13.405,
        "country": "Germany",
    }


def test_blank_geocoding_names_are_not_candidates() -> None:
    """M071: a place with an empty or whitespace-only name cannot be a household location."""
    found = parse_geocoding({"results": [_place("   "), _place(""), _place("Berlin")]})
    assert [c.city for c in found] == ["Berlin"]


def _hour(i: int, temp: float) -> WeatherHour:
    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    return WeatherHour(
        hour_end=t0 + i * rules.HOUR,
        is_forecast=False,
        fetched_at=t0,
        temperature_c=temp,
        relative_humidity=None,
        precipitation_mm=None,
        cloud_cover=None,
        wind_speed_ms=None,
        wind_gusts_ms=None,
        snow_depth_m=None,
        direct_radiation=None,
        direct_normal_irradiance=None,
        diffuse_radiation=None,
        shortwave_radiation=None,
    )


def test_heating_season_is_off_at_an_exact_mean_of_twelve() -> None:
    """M072: 40 h at 1.2 and 80 h at 17.4 average exactly 12.0, but float summation lands below it."""
    mean = _mean_temperature([_hour(i, t) for i, t in enumerate([1.2] * 40 + [17.4] * 80)])
    assert rules.heating_season_on(mean, DEFAULTS.heating_season_mean_c) is False, repr(mean)


def test_heating_season_still_turns_on_just_below_the_threshold() -> None:
    assert rules.heating_season_on(11.99, 12.0) is True
    assert rules.heating_season_on(12.0 - 1e-6, 12.0) is True


class _Result:
    def __init__(self, rows: list[tuple[datetime, float]]) -> None:
        self._rows = rows

    def all(self) -> list[tuple[datetime, float]]:
        return self._rows


class _Session:
    def __init__(self, rows: list[tuple[datetime, float]]) -> None:
        self._rows = rows

    async def execute(self, _stmt: object) -> _Result:
        return _Result(self._rows)


async def test_archive_means_bucket_hours_by_household_local_month() -> None:
    """B001: Honolulu is UTC-10; the hour ending 2027-03-01 05:00 UTC is 28 February, 19:00 local."""
    late_feb = datetime(2027, 3, 1, 5, 0, tzinfo=UTC)
    means = await store.archive_monthly_mean_daily_ghi(
        cast(AsyncSession, _Session([(late_feb, 100.0)])), 1, "Pacific/Honolulu"
    )
    assert means[1] is not None and means[2] is None
    new_year = datetime(2027, 1, 1, 3, 0, tzinfo=UTC)  # 31 December, 17:00 local
    means = await store.archive_monthly_mean_daily_ghi(
        cast(AsyncSession, _Session([(new_year, 100.0)])), 1, "Pacific/Honolulu"
    )
    assert means[11] is not None and means[0] is None


async def test_archive_means_in_utc_zone_match_the_utc_month() -> None:
    hour_end = datetime(2027, 3, 1, 5, 0, tzinfo=UTC)
    means = await store.archive_monthly_mean_daily_ghi(
        cast(AsyncSession, _Session([(hour_end, 100.0)])), 1, "UTC"
    )
    assert means[2] is not None and means[1] is None

"""Acceptance 12 to 14: heating season, dark months, summary words, and the pure rules."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from plantnurse.domain.enums import UnavailableReason, WeatherCondition
from plantnurse.domain.errors import NotAvailable
from plantnurse.domain.light_weather import WeatherHour
from plantnurse.weather import rules, store
from plantnurse.weather.parse import ArchiveHour
from tests.contracts.light_weather import make_hour
from tests.weather.conftest import World, at

BERLIN = ZoneInfo("Europe/Berlin")
HOUR = timedelta(hours=1)


# --- dark months -----------------------------------------------------------------------------


def test_dark_months_are_exactly_those_under_40_percent_of_the_brightest() -> None:
    means: list[float | None] = [100.0] * 12
    means[5] = 1000.0  # June: the brightest
    means[0] = 399.9  # under 40%
    means[1] = 400.0  # exactly 40%: not dark
    means[2] = 400.1
    means[10] = 0.0
    means[11] = 12.0
    assert rules.dark_months(means, 0.4) == (1, 4, 5, 7, 8, 9, 10, 11, 12)
    assert 6 not in rules.dark_months(means, 0.4)  # the brightest month is never dark


def test_dark_months_ignore_months_without_data_and_survive_an_empty_archive() -> None:
    assert rules.dark_months([None] * 12, 0.4) == ()
    assert rules.dark_months([0.0] * 12, 0.4) == ()
    assert rules.dark_months([500.0, None, 100.0] + [None] * 9, 0.4) == (3,)


async def synthetic_archive(world: World, level_of_month: dict[int, float]) -> int:
    """Three complete years in which every hour of month m has global radiation level_of_month[m]."""
    loc = await world.set_location()
    async with world.db.transaction() as session:
        for year in (2023, 2024, 2025):
            n = rules.year_hour_count(year)
            first = datetime(year, 1, 1, tzinfo=UTC)
            rows = []
            for i in range(n):
                end = first + i * HOUR
                # the archive means are bucketed by the household-local month (Berlin in this world)
                ghi = level_of_month[(end - HOUR / 2).astimezone(BERLIN).month]
                rows.append(ArchiveHour(end, ghi * 0.6, ghi * 0.9, ghi * 0.4, ghi, 10.0, 0.0))
            await store.put_archive_year(session, loc.id, rows)
    return loc.id


async def test_dark_months_of_a_synthetic_archive(world: World) -> None:
    levels = {
        1: 70,
        2: 120,
        3: 140,
        4: 200,
        5: 250,
        6: 300,
        7: 250,
        8: 200,
        9: 140,
        10: 119,
        11: 60,
        12: 50,
    }
    await synthetic_archive(world, {m: float(v) for m, v in levels.items()})
    # 40% of 300 is 120: February sits exactly on it and is not dark; October is just under
    assert await world.service.dark_months() == (1, 10, 11, 12)


async def test_dark_months_not_computed_until_the_archive_is_complete(world: World) -> None:
    await world.set_location()
    with pytest.raises(NotAvailable) as err:
        await world.service.dark_months()
    assert err.value.reason is UnavailableReason.not_computed


# --- summary words and the low-light day -----------------------------------------------------


def day_of(world_now: datetime, day: date, **kw: float) -> list[WeatherHour]:
    return [make_hour(e, world_now, forecast=False, **kw) for e in rules.day_hour_ends(day, BERLIN)]


@pytest.mark.parametrize(
    ("cloud", "word"),
    [
        (0.0, WeatherCondition.clear),
        (24.99, WeatherCondition.clear),
        (25.0, WeatherCondition.partly_cloudy),
        (69.99, WeatherCondition.partly_cloudy),
        (70.0, WeatherCondition.overcast),
        (100.0, WeatherCondition.overcast),
    ],
)
def test_condition_words_switch_at_25_and_70(cloud: float, word: WeatherCondition) -> None:
    assert rules.weather_condition(cloud) is word


@pytest.mark.parametrize(
    ("ratio", "low"), [(0.49, True), (0.4999, True), (0.5, False), (0.51, False)]
)
def test_low_light_day_is_under_half_the_months_mean(ratio: float, low: bool) -> None:
    assert rules.is_low_light_day(ratio) is low


@pytest.mark.parametrize(
    ("per_hour", "low", "ratio"), [(49.0, True, 0.49), (50.0, False, 0.5), (51.0, False, 0.51)]
)
async def test_the_summary_compares_the_days_light_with_the_months_mean_day(
    world: World, per_hour: float, low: bool, ratio: float
) -> None:
    await synthetic_archive(world, {m: 100.0 for m in range(1, 13)})  # a mean day of 2400 Wh/m2
    day = date(2026, 11, 29)
    await world.serve(day_of(world.clock.now(), day, shortwave=per_hour, cloud_cover=50.0))
    summary = await world.service.summary(day)
    assert summary.global_light_ratio == pytest.approx(ratio)
    assert summary.low_light_day is low


async def test_without_a_complete_archive_the_ratio_and_the_flag_are_unknown(world: World) -> None:
    await world.set_location()
    day = date(2026, 11, 29)
    await world.serve(day_of(world.clock.now(), day, shortwave=10.0))
    summary = await world.service.summary(day)
    assert summary.global_light_ratio is None and summary.low_light_day is None


async def test_the_cloud_mean_is_over_daytime_hours_only(world: World) -> None:
    await world.set_location()
    day = date(2026, 11, 29)
    hours = []
    for e in rules.day_hour_ends(day, BERLIN):
        local_hour = e.astimezone(BERLIN).hour  # the local hour at which this hour ends
        night = local_hour <= 6 or local_hour >= 19 or local_hour == 0
        hours.append(
            make_hour(e, world.clock.now(), forecast=False, cloud_cover=100.0 if night else 10.0)
        )
    await world.serve(hours)
    summary = await world.service.summary(day)
    assert summary.mean_daytime_cloud_cover == pytest.approx(10.0)
    assert summary.condition is WeatherCondition.clear


async def test_summary_extremes_precipitation_and_forecast_flag(world: World) -> None:
    now = world.clock.now()
    await world.set_location()
    day = date(
        2026, 12, 1
    )  # today in Berlin: hours before 05:00 UTC are measured, later ones forecast
    hours = [
        make_hour(
            e,
            now,
            forecast=e > now,
            temperature_c=float(i) - 5.0,
            precipitation_mm=0.5,
            cloud_cover=40.0,
        )
        for i, e in enumerate(rules.day_hour_ends(day, BERLIN))
    ]
    await world.serve(hours)
    summary = await world.service.summary(day)
    assert (summary.min_temperature_c, summary.max_temperature_c) == (-5.0, 18.0)
    assert summary.precipitation_mm == pytest.approx(12.0)
    assert summary.is_forecast is True
    assert summary.condition is WeatherCondition.partly_cloudy


async def test_a_summary_needs_every_hour_of_the_local_date(world: World) -> None:
    await world.set_location()
    day = date(2026, 11, 29)
    hours = day_of(world.clock.now(), day, cloud_cover=10.0)
    await world.serve(hours[:-1])  # one hour missing
    with pytest.raises(NotAvailable) as err:
        await world.service.summary(day)
    assert err.value.reason is UnavailableReason.not_computed


# --- heating season --------------------------------------------------------------------------


async def test_heating_season_mean_of_the_last_120_measured_hours(world: World) -> None:
    now = world.clock.now()
    await world.set_location()
    older = [
        make_hour(now - HOUR * i, now, forecast=False, temperature_c=30.0) for i in range(120, 200)
    ]
    newest = [
        make_hour(now - HOUR * i, now, forecast=False, temperature_c=11.9) for i in range(120)
    ]
    forecast = [
        make_hour(now + HOUR * i, now, forecast=True, temperature_c=40.0) for i in range(1, 30)
    ]
    await world.serve(older + newest + forecast)
    season = await world.service.heating_season()
    assert season.on is True  # neither older hours nor forecast hours enter the mean
    assert season.mean_temperature_c == pytest.approx(11.9)
    assert season.until == now


# --- rain window (pure) ----------------------------------------------------------------------


def test_rain_total_counts_only_measured_hours_of_the_last_24() -> None:
    end = at(2026, 12, 1, 5)
    hours = [
        make_hour(end - HOUR * i, end, forecast=False, precipitation_mm=1.0) for i in range(30)
    ]
    hours[3] = hours[3].model_copy(update={"precipitation_mm": None})
    hours.append(make_hour(end + HOUR, end, forecast=True, precipitation_mm=50.0))
    # 24 hours in the window, one without a value, the older 6 and the forecast hour left out
    assert rules.rain_total(hours, end) == pytest.approx(23.0)


# --- archive window (pure) -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("today", "latest"),
    [
        (date(2026, 12, 3), 2025),
        (date(2027, 1, 14), 2025),
        (date(2027, 1, 15), 2026),
        (date(2027, 6, 1), 2026),
    ],
)
def test_the_newest_complete_year(today: date, latest: int) -> None:
    assert rules.latest_complete_year(today) == latest
    assert rules.archive_years(latest) == (latest - 2, latest - 1, latest)


def test_year_hour_counts() -> None:
    assert (rules.year_hour_count(2025), rules.year_hour_count(2024)) == (8760, 8784)


def test_day_hour_ends_follow_the_clock_changes() -> None:
    assert len(rules.day_hour_ends(date(2026, 3, 29), BERLIN)) == 23
    assert len(rules.day_hour_ends(date(2026, 10, 25), BERLIN)) == 25
    ends = rules.day_hour_ends(date(2026, 12, 1), BERLIN)
    assert (ends[0], ends[-1]) == (at(2026, 12, 1, 0), at(2026, 12, 1, 23))  # (23:00Z, 23:00Z]
    india = ZoneInfo("Asia/Kolkata")  # a half-hour offset: hours are still whole UTC hours
    assert len(rules.day_hour_ends(date(2026, 12, 1), india)) == 24

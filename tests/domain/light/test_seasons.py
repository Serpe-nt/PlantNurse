"""growing_start and is_rest_day (light-weather.md section 2.12, owner decision 2026-12-13)."""

from datetime import date

from plantnurse.domain.light_weather import growing_start, is_rest_day

NORTH = (1, 2, 3, 10, 11, 12)
SOUTH = (4, 5, 6, 7, 8, 9)


def test_growing_start_is_the_first_day_after_the_dark_months() -> None:
    assert growing_start(date(2027, 1, 15), NORTH) == date(2027, 4, 1)
    assert growing_start(date(2026, 11, 2), NORTH) == date(2027, 4, 1)
    assert growing_start(date(2026, 6, 15), SOUTH) == date(2026, 10, 1)


def test_growing_start_is_today_outside_the_dark_months_or_when_every_month_is_dark() -> None:
    assert growing_start(date(2027, 6, 10), NORTH) == date(2027, 6, 10)
    assert growing_start(date(2027, 1, 10), tuple(range(1, 13))) == date(2027, 1, 10)
    assert growing_start(date(2027, 1, 10), ()) == date(2027, 1, 10)


def test_rest_days_start_fourteen_days_before_the_dark_months() -> None:
    assert is_rest_day(date(2026, 9, 17), NORTH)
    assert not is_rest_day(date(2026, 9, 16), NORTH)
    assert is_rest_day(date(2027, 3, 31), NORTH)
    assert not is_rest_day(date(2027, 4, 1), NORTH)
    assert is_rest_day(date(2026, 3, 18), SOUTH)
    assert not is_rest_day(date(2026, 3, 17), SOUTH)

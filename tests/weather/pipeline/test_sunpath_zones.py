"""QA L1 bug 4: sunrise, solar noon and sunset land on the requested local date in every zone."""

from __future__ import annotations

from datetime import date, timedelta
from zoneinfo import ZoneInfo

import pytest

from plantnurse.domain.ids import LocationId
from plantnurse.domain.services import Location
from plantnurse.weather.pipeline.sunpath import sun_times

ZONES = [
    ("Pacific/Apia", -13.83, -171.76),
    ("Pacific/Kiritimati", 1.87, -157.4),
    ("Pacific/Chatham", -43.95, -176.55),
    ("Pacific/Auckland", -36.85, 174.76),
    ("Europe/Berlin", 52.52, 13.41),
]


@pytest.mark.parametrize(("zone", "lat", "lon"), ZONES)
def test_solar_noon_is_on_the_requested_local_date(zone: str, lat: float, lon: float) -> None:
    site = Location(
        id=LocationId(1),
        city="x",
        region=None,
        country=None,
        latitude=lat,
        longitude=lon,
        elevation_m=0.0,
        time_zone=zone,
    )
    tz = ZoneInfo(zone)
    for k in range(365):
        day = date(2026, 1, 1) + timedelta(days=k)
        t = sun_times(site, day)
        assert t.solar_noon.astimezone(tz).date() == day, (zone, day)
        assert t.sunrise is not None and t.sunset is not None
        assert t.sunrise < t.solar_noon < t.sunset, (zone, day)
        assert t.sunrise.astimezone(tz).date() == day == t.sunset.astimezone(tz).date()

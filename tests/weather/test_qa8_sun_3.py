"""QA8 batch 3 regressions: DST fall-back sun times, archive roll and back-off, azimuth range."""

from __future__ import annotations

from datetime import date

import httpx
import numpy as np

from plantnurse.domain.services import Location
from plantnurse.weather import store, sunpos
from plantnurse.weather.pipeline import sunpath
from tests.weather.conftest import World, at, world  # noqa: F401  (fixture)


def test_sun_times_in_repeated_dst_hour() -> None:  # A103
    loc = Location(
        id=1, city="x", region=None, country=None, latitude=-72.0, longitude=2.5,
        elevation_m=10.0, time_zone="Antarctica/Troll",
    )  # fmt: skip
    t = sunpath.sun_times(loc, date(2026, 10, 25))
    assert t.sunrise is not None and t.sunset is not None
    assert t.sunrise < t.solar_noon < t.sunset


async def test_interrupted_roll_never_holds_four_years(world: World) -> None:  # noqa: F811
    loc = await world.set_location()
    world.clock.set(at(2026, 6, 1, 12))
    await world.service.archive_job()
    world.clock.set(at(2028, 6, 1, 12))
    world.om.archive_fail_years = {2027}
    await world.service.archive_job()
    async with world.db.session() as session:
        held = await store.archive_years_held(session, loc.id)
    assert held == (2024, 2025, 2026)


async def test_any_bad_archive_reply_backs_off(world: World) -> None:  # noqa: F811
    await world.set_location()
    asked: list[int] = []

    async def broken(latitude: float, longitude: float, start, end):  # type: ignore[no-untyped-def]
        asked.append(start.year)
        raise httpx.DecodingError("corrupt body")

    world.service._client.archive = broken  # type: ignore[method-assign]
    await world.service.archive_job()
    await world.service.archive_job()
    assert asked == [2023]


def test_decoded_azimuth_stays_below_360() -> None:  # A106
    sun = sunpos.SunYear(
        2026, np.full((8760, 12), 359.99999), np.zeros((8760, 12)), np.zeros((8760, 12))
    )
    assert float(sunpos.decode(2026, sunpos.encode(sun)).azimuth_deg.max()) < 360.0

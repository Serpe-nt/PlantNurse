"""Acceptance 3, 4 and 8, and the rules of stored daily light (light-weather.md Light rules 8, 10, 11)."""

from __future__ import annotations

from datetime import date, time, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import numpy as np
import pytest
from sqlalchemy import delete, func, select

from plantnurse.clock import local_to_utc
from plantnurse.db.models.weather import LightDailyRow
from plantnurse.domain.enums import LightClass, Wall
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.light_weather import RoomFrame, WindowFrame
from plantnurse.light import Location as Site
from plantnurse.light import integration as li
from plantnurse.light import sun_positions_for_hours
from tests.weather.pipeline.support import (
    ZONE,
    Lab,
    local_day_hour_ends,
    quick_room_frame,
    sky_hours,
    utc,
)

SOUTH = WindowFrame(wall=Wall.C, offset_m=1.0, width_m=1.2, height_m=1.4, sill_m=0.85)
LOW_WINDOW = WindowFrame(wall=Wall.C, offset_m=0.8, width_m=1.6, height_m=1.6, sill_m=0.1)


async def rows(lab: Lab) -> list[SimpleNamespace]:
    """Detached copies of the stored daily rows (columns read while the session is open)."""
    async with lab.w.db.session() as session:
        found = (await session.execute(select(LightDailyRow))).scalars()
        cols = [c.key for c in LightDailyRow.__table__.columns]
        return [SimpleNamespace(**{c: getattr(r, c) for c in cols}) for r in found]


async def reference_day(
    lab: Lab, day: date, geometries: list[tuple[object, object]], site: Site
) -> li.SubstepRadiation:
    """Sub-step radiation of one local date built straight from the served hours and a fresh sun
    computation, bypassing the pipeline's own readers and stored sun years."""
    ends = local_day_hour_ends(day, ZONE)
    served = sky_hours(site, ends, fetched_at=lab.clock.now())
    hours = [
        li.HourInput(h.hour_end, h.direct_radiation or 0.0, h.diffuse_radiation or 0.0, 0.2)
        for h in served
    ]
    return li.substep_radiation(hours, sun_positions_for_hours(site, ends))


async def test_a_move_at_noon_uses_the_old_geometry_before_and_the_new_after(lab: Lab) -> None:
    """Acceptance 3."""
    await lab.location()
    day = date(2026, 11, 30)
    zone = ZoneInfo(ZONE)
    noon = local_to_utc(day, time(12), zone)
    room = await lab.room(quick_room_frame(), [SOUTH])
    plant = await lab.plant(room, 2.0, 3.5, 0.8, since=utc(2026, 11, 20))
    await lab.measured_days(day - timedelta(days=1), day)
    first = await lab.svc.compute_light(day - timedelta(days=1))
    assert first.written == (plant.id,)
    before = (await rows(lab))[0]
    old_geo = (await lab.svc._ctx(plant.id)).geo
    old_hash = old_geo.hash

    await lab.move(plant.id, 2.0, 1.0, 0.8, at=noon)
    new_hash = (await lab.svc._ctx(plant.id)).geo.hash
    assert new_hash != old_hash

    run = await lab.svc.compute_light(day)
    assert run.written == (plant.id,)
    stored = {r.local_date: r for r in await rows(lab)}
    moved_day = stored[day]
    assert moved_day.geometry_hashes == [old_hash, new_hash]  # both, in time order
    yesterday = stored[day - timedelta(days=1)]
    assert yesterday.geometry_hashes == [old_hash]
    assert (yesterday.dli_level, yesterday.computed_at) == (before.dli_level, before.computed_at)

    # the day is the morning of the old spot plus the afternoon of the new one
    loc = await lab.w.services.household.location()
    assert loc is not None
    site = Site(loc.latitude, loc.longitude, loc.elevation_m)
    sub = await reference_day(lab, day, [], site)
    ctx = await lab.svc._ctx(plant.id)
    geos = [(old_geo, True), (ctx.geo, False)]
    total = 0.0
    mid = sub.midpoints_ns().reshape(-1)
    for geo, early in geos:
        pt, rt = await lab.svc.tables.tables_of(geo)
        interval = li.GeometryInterval(utc(2026, 1, 1), utc(2027, 1, 1), pt, rt)
        level = li.substep_light(sub, [interval]).level
        select_ = (
            (mid < int(noon.timestamp()) * 10**9)
            if early
            else (mid >= int(noon.timestamp()) * 10**9)
        )
        total += float(level[select_].sum()) * 300.0 / 1e6
    assert moved_day.dli_level == pytest.approx(total, rel=1e-6)  # sun years differ at 1e-9

    # nothing more is written, and yesterday's value did not change
    again = await lab.svc.compute_light(day)
    assert again.written == ()
    assert again.skipped == (plant.id,)
    assert (await lab.svc.compute_light(day - timedelta(days=1))).written == ()
    assert len(await rows(lab)) == 2


async def test_the_day_of_the_spring_clock_change_is_built_from_23_hours(lab: Lab) -> None:
    """Acceptance 4: 29 March 2026 in Europe/Berlin."""
    lab.clock.set(utc(2026, 3, 31, 12))
    await lab.location()
    day = date(2026, 3, 29)
    ends = local_day_hour_ends(day, ZONE)
    assert len(ends) == 23
    room = await lab.room(quick_room_frame(), [SOUTH])
    plant = await lab.plant(room, 2.0, 1.0, 0.8, since=utc(2026, 3, 1))
    await lab.measured_days(day, day)

    run = await lab.svc.compute_light(day)
    assert run.written == (plant.id,)
    stored = (await rows(lab))[0]

    site = Site(50.0, 8.0, 100.0)
    sub = await reference_day(lab, day, [], site)
    ctx = await lab.svc._ctx(plant.id)
    pt, rt = await lab.svc.tables.tables_of(ctx.geo)
    interval = li.GeometryInterval(utc(2026, 1, 1), utc(2027, 1, 1), pt, rt)
    (expected,) = [d for d in li.daily_light(sub, [interval], ZONE) if d.local_date == day]
    assert expected.substeps == 12 * 23 and expected.complete
    assert stored.dli_level == pytest.approx(expected.dli_level, rel=1e-9)
    assert stored.direct_sun_hours == pytest.approx(expected.direct_sun_hours, rel=1e-9)

    # a day short of one hour is not stored: hours are never filled in
    day2 = date(2026, 3, 30)
    hours = sky_hours(site, local_day_hour_ends(day2, ZONE)[:-1], fetched_at=lab.clock.now())
    await lab.serve(hours)
    short = await lab.svc.compute_light(day2)
    assert short.written == () and short.skipped == (plant.id,)


async def test_snow_on_the_ground_raises_the_tilted_light_of_a_plant_that_sees_the_ground(
    lab: Lab,
) -> None:
    """Acceptance 8: the same day with and without snow."""
    await lab.location()
    day = date(2026, 11, 30)
    room = await lab.room(quick_room_frame(), [LOW_WINDOW])
    plant = await lab.plant(room, 1.6, 0.5, 0.4, since=utc(2026, 11, 20))
    await lab.measured_days(day, day, snow_m=0.0)
    await lab.svc.compute_light(day)
    bare = (await lab.svc.recent_light(plant.id, LightClass.medium, 7)).days[-1]

    async with (
        lab.w.db.transaction() as session
    ):  # the stored day is never replaced: clear it to rerun
        await session.execute(delete(LightDailyRow))
    await lab.measured_days(day, day, snow_m=0.1)
    await lab.svc.compute_light(day)
    snowy = (await lab.svc.recent_light(plant.id, LightClass.medium, 7)).days[-1]

    assert snowy.dli_tilted > bare.dli_tilted
    assert snowy.dli_tilted - bare.dli_tilted > 0.005 * bare.dli_tilted  # a visible rise
    assert snowy.dli_level >= bare.dli_level  # the level plane never loses light to snow
    assert snowy.beam == pytest.approx(bare.beam, rel=1e-6)  # the direct beam is not touched


async def test_compute_light_rules(lab: Lab) -> None:
    """Rule 10: no date from today on; archived plants and unplaced plants are skipped; one event."""
    await lab.location()
    day = lab.today() - timedelta(days=1)
    today = lab.today()
    room = await lab.room(quick_room_frame(), [SOUTH])
    placed = await lab.plant(room, 2.0, 1.0, 0.8, since=utc(2026, 11, 20))
    bare = await lab.plant(room, None, None, 0.5, since=utc(2026, 11, 20))
    gone = await lab.plant(room, 3.0, 1.0, 0.8, since=utc(2026, 11, 20))
    await lab.inv.archive(lab.admin, gone.id)
    await lab.measured_days(day, day)
    for bad in (today, today + timedelta(days=1)):
        with pytest.raises(ValidationFailed) as err:
            await lab.svc.compute_light(bad)
        assert err.value.field == "local_date"
    run = await lab.svc.compute_light(day)
    assert run.written == (placed.id,)
    assert run.skipped == (bare.id,)  # the archived plant is not even considered
    async with lab.w.db.session() as session:
        count = (
            await session.execute(select(func.count()).select_from(LightDailyRow))
        ).scalar_one()
    assert count == 1
    stored = (await rows(lab))[0]
    assert stored.model_key == li.model_key()  # the stored value keeps the key it was computed with
    recent = await lab.svc.recent_light(placed.id, LightClass.medium, 7)
    assert [d.local_date for d in recent.days] == [day]
    assert recent.mean_dli_level == pytest.approx(recent.days[0].dli_level)
    assert recent.thresholds.good_growth_min == 3.0


async def test_hours_that_are_still_forecast_are_not_stored(lab: Lab) -> None:
    await lab.location()
    day = lab.today() - timedelta(days=1)
    room = await lab.room(quick_room_frame(), [SOUTH])
    plant = await lab.plant(room, 2.0, 1.0, 0.8, since=utc(2026, 11, 20))
    site = Site(50.0, 8.0, 100.0)
    ends = local_day_hour_ends(day, ZONE)
    forecast = sky_hours(site, ends, fetched_at=utc(2026, 11, 28), forecast=True)
    now = lab.clock.now()
    lab.clock.set(
        ends[0] - timedelta(hours=1)
    )  # fetched before the day began: all of it is forecast
    await lab.serve(forecast)
    lab.clock.set(now)
    run = await lab.svc.compute_light(day)
    assert run.written == () and run.skipped == (plant.id,)
    assert await rows(lab) == []


async def test_yesterday_syncs_first_and_fills_the_missing_days_oldest_first(lab: Lab) -> None:
    await lab.location()
    room = await lab.room(quick_room_frame(), [SOUTH])
    plant = await lab.plant(room, 2.0, 1.0, 0.8, since=utc(2026, 11, 1))
    today = lab.today()
    calls: list[str] = []
    hours_by_day: dict[date, None] = {}
    site = Site(50.0, 8.0, 100.0)
    for back in range(1, 6):
        hours_by_day[today - timedelta(days=back)] = None
    lab.w.om.forecast_hours = sky_hours(
        site,
        [e for d in sorted(hours_by_day) for e in local_day_hour_ends(d, ZONE)],
        fetched_at=lab.clock.now(),
    )
    real_sync = lab.w.service.sync

    async def sync(*, force: bool = False) -> object:
        calls.append(f"sync force={force}")
        return await real_sync(force=force)

    lab.svc._sync = lambda: sync()
    runs = await lab.svc.compute_yesterday()
    assert calls == ["sync force=False"]
    assert [r.local_date for r in runs] == sorted(hours_by_day)
    assert all(r.written == (plant.id,) for r in runs)
    again = await lab.svc.compute_yesterday()
    assert again == ()  # every date already holds a value for every plant


async def test_forecast_light_stores_nothing(lab: Lab) -> None:
    await lab.location()
    room = await lab.room(quick_room_frame(), [SOUTH])
    plant = await lab.plant(room, 2.0, 1.0, 0.8, since=utc(2026, 11, 1))
    today = lab.today()
    site = Site(50.0, 8.0, 100.0)
    ends = local_day_hour_ends(today, ZONE)
    await lab.serve(
        sky_hours(site, ends, fetched_at=lab.clock.now() - timedelta(days=1), forecast=True)
    )
    out = await lab.svc.forecast_light(today)
    assert set(out) == {plant.id}
    assert out[plant.id].dli_level > 0
    assert await rows(lab) == []
    assert np.isfinite(out[plant.id].dli_tilted)


async def test_rooms_without_a_window_give_diffuse_only_light(lab: Lab) -> None:
    """Edge: a room with no window (or an outdoor plant) still stores a day without error."""
    await lab.location()
    day = lab.today() - timedelta(days=1)
    dark = await lab.room(RoomFrame(width_m=3.0, depth_m=3.0, height_m=2.5, rotation_deg=0.0), [])
    plant = await lab.plant(dark, 1.5, 1.5, 0.8, since=utc(2026, 11, 1))
    await lab.measured_days(day, day)
    run = await lab.svc.compute_light(day)
    assert run.written == (plant.id,)
    assert (await rows(lab))[0].dli_level == pytest.approx(0.0, abs=1e-9)

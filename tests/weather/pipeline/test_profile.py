"""Acceptance 5: the monthly profile is built per day from dated weather, never from averaged weather,
and recomputed only when its key changes."""

from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import UTC, date, datetime

import pytest

from plantnurse import light
from plantnurse.domain.enums import Wall
from plantnurse.domain.light_weather import WindowFrame
from plantnurse.light import Location as Site
from plantnurse.light import integration as li
from plantnurse.light import sun_positions_for_hours
from plantnurse.weather.pipeline.geometry import PlantGeometry
from tests.weather.openmeteo import default_ghi
from tests.weather.pipeline.conftest import Counts
from tests.weather.pipeline.support import HOUR, ZONE, Lab, quick_room_frame, utc

SOUTH = WindowFrame(wall=Wall.C, offset_m=0.8, width_m=1.6, height_m=1.2, sill_m=0.9)


def hour_ends(years: range) -> list[datetime]:
    out = []
    for y in years:
        t = datetime(y, 1, 1, tzinfo=UTC)
        while t.year == y:
            out.append(t)
            t += HOUR
    return out


def per_day(hours: list[li.HourInput], geo: PlantGeometry, site: Site) -> dict[date, li.DayResult]:
    """Daily light straight from hours, a fresh sun and fresh tables: no pipeline code."""
    sun = sun_positions_for_hours(site, [h.hour_end for h in hours])
    sub = li.substep_radiation(hours, sun)
    assert geo.room is not None and geo.position is not None
    interval = li.GeometryInterval(
        utc(2000, 1, 1),
        utc(2100, 1, 1),
        light.build_plant_table(geo.room, geo.position),
        light.build_room_table(geo.room),
    )
    return {d.local_date: d for d in li.daily_light(sub, [interval], ZONE) if d.complete}


def month_means(days: dict[date, li.DayResult], field: str = "dli_level") -> dict[int, float]:
    by: dict[int, list[float]] = defaultdict(list)
    for d, r in days.items():
        by[d.month].append(getattr(r, field))
    return {m: statistics.fmean(v) for m, v in by.items()}


def averaged_first(hours: list[li.HourInput]) -> list[li.HourInput]:
    """The wrong way: every hour gets the mean of its calendar month and hour of day."""
    groups: dict[tuple[int, int], list[li.HourInput]] = defaultdict(list)
    for h in hours:
        groups[(h.hour_end.month, h.hour_end.hour)].append(h)
    mean = {
        k: (
            statistics.fmean(h.beam_horizontal for h in v),
            statistics.fmean(h.diffuse_horizontal for h in v),
        )
        for k, v in groups.items()
    }
    return [
        li.HourInput(h.hour_end, *mean[(h.hour_end.month, h.hour_end.hour)], h.albedo)
        for h in hours
    ]


async def test_profile_is_built_from_days_not_from_averaged_weather(lab: Lab) -> None:
    await lab.location()
    room = await lab.room(quick_room_frame(), [SOUTH])
    plant = await lab.plant(room, 2.0, 3.2, 0.5, since=utc(2026, 11, 1))
    geo = (await lab.svc._ctx(plant.id)).geo
    site = Site(50.0, 8.0, 100.0)
    years = range(lab.clock.now().year - 3, lab.clock.now().year)
    ends = hour_ends(years)

    # clear-sky pass: on which dates does the beam reach this spot, and how strongly
    clear = [li.HourInput(e, 0.6 * default_ghi(e), 0.4 * default_ghi(e), 0.2) for e in ends]
    reach = per_day(clear, geo, site)
    by_month: dict[int, list[tuple[float, date]]] = defaultdict(list)
    for d, r in reach.items():
        by_month[d.month].append((r.beam, d))
    # sunny where the beam barely reaches, cloudy where it reaches best: the dates do not coincide
    cloudy: set[date] = set()
    for days in by_month.values():
        days.sort()
        cloudy.update(d for _, d in days[len(days) // 2 :])

    def ghi(hour_end: datetime) -> float:
        base = default_ghi(hour_end)
        return base * (0.15 if (hour_end - HOUR / 2).date() in cloudy else 1.0)

    lab.w.om.archive_ghi = ghi
    await lab.archive()
    profile = await lab.svc.monthly_profile(plant.id)

    loc = await lab.w.services.household.location()
    assert loc is not None
    state = await lab.svc.inputs.archive_state(loc)
    assert state is not None
    stored = (await lab.svc.inputs.archive(loc, state)).hours  # the weather as T20 holds it
    hand = month_means(per_day(list(stored), geo, site))
    first = month_means(per_day(averaged_first(list(stored)), geo, site))

    for m in profile.months:
        assert m.dli_level == pytest.approx(hand[m.month], rel=0.01), m.month
    worst = max(abs(first[m.month] - m.dli_level) / m.dli_level for m in profile.months)
    print("averaging first differs by up to", round(100 * worst, 1), "percent")
    assert worst > 0.05  # the pairing of sunny dates and beam dates is the whole difference


async def test_a_profile_is_recomputed_only_when_its_key_changes(
    lab: Lab, counts: Counts, monkeypatch: pytest.MonkeyPatch
) -> None:
    from plantnurse.light.integration import constants as t15

    await lab.location()
    await lab.weather_ready()
    room = await lab.room(quick_room_frame(), [SOUTH])
    plant = await lab.plant(room, 2.0, 1.0, 0.8, since=utc(2026, 11, 1))
    await lab.svc.monthly_profile(plant.id)
    await lab.svc.monthly_profile(plant.id)
    from plantnurse.domain.enums import LightClass, SunTolerance

    await lab.svc.light_verdict(plant.id, LightClass.medium, SunTolerance.low)
    await lab.svc.outlook(plant.id, LightClass.medium, SunTolerance.low)
    assert counts.monthly == 1  # every read after the first is from the stored profile

    await lab.move(plant.id, 2.0, 2.0, 0.8)  # geometry
    await lab.svc.monthly_profile(plant.id)
    assert counts.monthly == 2
    await lab.move(plant.id, 2.0, 1.0, 0.8)  # back to a geometry that has its profile
    await lab.svc.monthly_profile(plant.id)
    assert counts.monthly == 2

    monkeypatch.setattr(t15, "INTEGRATION_VERSION", "2")  # version
    await lab.svc.monthly_profile(plant.id)
    assert counts.monthly == 3

    lab.clock.set(utc(2027, 1, 20, 12))  # archive revision: from 15 January the newest year is 2026
    await lab.w.service.archive_job()
    await lab.svc.monthly_profile(plant.id)
    assert counts.monthly == 4
    await lab.svc.monthly_profile(plant.id)
    assert counts.monthly == 4

    await lab.location(52.5, 13.4, 34.0)  # location
    await lab.archive()
    await lab.svc.monthly_profile(plant.id)
    assert counts.monthly == 5

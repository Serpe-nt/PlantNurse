"""Acceptance 10 and 11 (alert part): frost, heat and gust alerts, urgency, keys, inertness."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from plantnurse.domain.enums import Compass8, UnavailableReason, UrgentAlertKind
from plantnurse.domain.errors import NotAvailable, NotFound
from plantnurse.domain.ids import PlantId
from plantnurse.domain.light_weather import WeatherHour
from plantnurse.light import solar
from plantnurse.weather import rules
from tests.contracts.light_weather import forecast_hours, make_hour
from tests.weather.conftest import World, at

BERLIN = ZoneInfo("Europe/Berlin")
MINIMUM = 5.0  # the species minimum used throughout


def kinds(alerts: tuple[object, ...]) -> list[UrgentAlertKind]:
    return [a.kind for a in alerts]  # type: ignore[attr-defined]


# --- frost -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("offset_h", "temp", "alert", "urgent"),
    [
        (11, 7.0, True, True),  # the cold hour at 11 h is urgent
        (12, 7.0, True, True),  # exactly 12 h still counts as within 12 h
        (13, 7.0, True, False),
        (36, 7.0, True, False),  # the last hour of the 36 h window
        (37, 7.0, False, False),  # outside the window: no alert
        (11, 7.1, False, False),  # a hair above minimum + 2: no alert
        (11, 6.9, True, True),
    ],
)
async def test_frost_alert_margin_window_and_urgency(
    world: World, offset_h: int, temp: float, alert: bool, urgent: bool
) -> None:
    now = world.clock.now()
    await world.set_location()
    plant = await world.outdoor_plant()
    await world.serve(forecast_hours(now, temps={offset_h: temp}))
    found = await world.service.outdoor_alerts(plant.id, MINIMUM)
    frost = [a for a in found if a.kind is UrgentAlertKind.frost]
    assert bool(frost) is alert
    if alert:
        (a,) = frost
        assert a.urgent is urgent
        assert a.first_hour_end == now + timedelta(hours=offset_h)
        assert a.threshold == 7.0
        assert a.value == temp
        local_day = rules.hour_date(a.first_hour_end, BERLIN)
        assert a.local_date == local_day
        assert a.key == f"frost:{plant.id}:{local_day.isoformat()}"
    assert found == await world.service.outdoor_alerts(plant.id, MINIMUM)  # deterministic


async def test_only_the_first_qualifying_hour_is_reported_once_per_kind(world: World) -> None:
    now = world.clock.now()
    await world.set_location()
    plant = await world.outdoor_plant()
    await world.serve(forecast_hours(now, temps={20: 3.0, 5: 6.5, 30: 1.0}))
    (frost,) = await world.service.outdoor_alerts(plant.id, MINIMUM)
    assert frost.first_hour_end == now + timedelta(hours=5)
    assert frost.urgent is True
    assert frost.value == 1.0  # the minimum over the window, not of the first hour


def test_frost_is_monotone_in_the_species_minimum() -> None:
    now = at(2026, 12, 1, 5)
    hours = [h for h in forecast_hours(now, temps={8: 4.0})]
    existed = []
    for minimum in (-10.0, -2.0, 1.9, 2.0, 2.1, 10.0):
        found = rules.outdoor_alerts(
            PlantId(1), rules.window_hours(hours, now), now, minimum, BERLIN, lambda h: False
        )
        existed.append(any(a.kind is UrgentAlertKind.frost for a in found))
    # a warmer-loving species is never safer than a hardier one: once true, always true
    assert existed == sorted(existed)
    assert existed[0] is False and existed[-1] is True
    assert existed[2:4] == [False, True]  # 4.0 is exactly minimum + 2 at a minimum of 2.0


# --- gusts -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("gust", "alert"), [(16.67, True), (16.6, False), (16.66, False), (25.0, True)]
)
async def test_gust_threshold_is_60_kmh(world: World, gust: float, alert: bool) -> None:
    now = world.clock.now()
    await world.set_location()
    plant = await world.outdoor_plant()
    await world.serve(forecast_hours(now, gusts={5: gust}))
    found = [
        a
        for a in await world.service.outdoor_alerts(plant.id, -50.0)
        if a.kind is UrgentAlertKind.gust
    ]
    assert bool(found) is alert
    if alert:
        assert found[0].threshold == 16.67 and found[0].value == gust and found[0].urgent is True


# --- heat ------------------------------------------------------------------------------------


SUMMER = at(2026, 6, 21, 8)  # 10:00 local; the sun is high in the south-east
HOT_OFFSET = 2  # the hour ending 10:00 UTC


def sun_there() -> tuple[float, float]:
    """(azimuth, elevation) of the middle sub-step of the hot hour: the test's own premise."""
    sp = solar.sun_positions_for_hours(solar.Location(52.52, 13.41, 38.0), [at(2026, 6, 21, 10)])
    return float(sp.azimuth_deg[0, 6]), float(sp.apparent_elevation_deg[0, 6])


def test_the_premise_the_sun_is_high_and_south_east() -> None:
    az, el = sun_there()
    assert 100.0 < az < 160.0 and el > 45.0


@pytest.mark.parametrize(
    ("temp", "dni", "facing", "alert"),
    [
        (30.0, 600.0, Compass8.s, True),
        (29.9, 600.0, Compass8.s, False),
        (30.0, 599.0, Compass8.s, False),
        (35.0, 900.0, Compass8.s, True),
        (30.0, 600.0, Compass8.n, False),  # the building mask hides the sun from a north balcony
        (35.0, 900.0, Compass8.n, False),
    ],
)
async def test_heat_needs_temperature_strong_beam_and_the_beam_reaching_the_plant(
    world: World, temp: float, dni: float, facing: Compass8, alert: bool
) -> None:
    world.clock.set(SUMMER)
    now = world.clock.now()
    await world.set_location()
    plant = await world.outdoor_plant(room=await world.outdoor_room(facing))
    await world.serve(forecast_hours(now, temps={HOT_OFFSET: temp}, dni={HOT_OFFSET: dni}))
    found = [
        a
        for a in await world.service.outdoor_alerts(plant.id, -50.0)
        if a.kind is UrgentAlertKind.heat
    ]
    assert bool(found) is alert
    if alert:
        (a,) = found
        assert a.first_hour_end == now + timedelta(hours=HOT_OFFSET)
        assert (a.threshold, a.value, a.urgent) == (30.0, temp, True)
        assert a.key == f"heat:{plant.id}:2026-06-21"


async def test_a_plant_without_a_position_counts_as_reached_when_the_sun_is_up(
    world: World,
) -> None:
    from plantnurse.weather.outdoor import beam_reaches

    az, el = sun_there()
    import numpy as np

    assert beam_reaches(None, np.array([az]), np.array([el])) is True
    assert beam_reaches(None, np.array([az]), np.array([-5.0])) is False


# --- inert and error cases -------------------------------------------------------------------


async def test_an_indoor_plant_has_no_alerts_even_with_no_forecast(world: World) -> None:
    await world.set_location()
    indoor = await world.indoor_plant()
    assert await world.service.outdoor_alerts(indoor.id, MINIMUM) == ()


async def test_an_outdoor_plant_without_a_stored_forecast_is_not_computed(world: World) -> None:
    await world.set_location()
    plant = await world.outdoor_plant()
    with pytest.raises(NotAvailable) as err:
        await world.service.outdoor_alerts(plant.id, MINIMUM)
    assert err.value.reason is UnavailableReason.not_computed


async def test_an_archived_outdoor_plant_and_an_unknown_plant(world: World) -> None:
    now = world.clock.now()
    await world.set_location()
    plant = await world.outdoor_plant()
    await world.serve(forecast_hours(now, temps={3: -9.0}))
    assert len(await world.service.outdoor_alerts(plant.id, MINIMUM)) == 1
    await world.services.inventory.archive(world.admin, plant.id)
    assert await world.service.outdoor_alerts(plant.id, MINIMUM) == ()
    with pytest.raises(NotFound):
        await world.service.outdoor_alerts(9999, MINIMUM)  # type: ignore[arg-type]


async def test_alerts_write_and_emit_nothing(world: World) -> None:
    now = world.clock.now()
    await world.set_location()
    plant = await world.outdoor_plant()
    await world.serve(forecast_hours(now, temps={3: -9.0}, gusts={4: 30.0}))
    await world.bus.drain()
    before = (len(world.services.store.events), world.services.store.env_events.copy())
    outbox_before = await outbox_size(world)
    assert len(await world.service.outdoor_alerts(plant.id, MINIMUM)) == 2
    assert (len(world.services.store.events), world.services.store.env_events) == before
    assert await outbox_size(world) == outbox_before


async def outbox_size(world: World) -> int:
    from sqlalchemy import func, select

    from plantnurse.db.models.core import OutboxRow

    async with world.db.session() as session:
        return int(
            (await session.execute(select(func.count()).select_from(OutboxRow))).scalar_one()
        )


# --- pure rule: local date of an hour --------------------------------------------------------


def test_the_local_date_of_an_hour_is_the_date_of_its_midpoint() -> None:
    last_of_day = at(2026, 12, 1, 22)  # 23:00 Berlin: covers 22:00-23:00 local on 1 December
    first_of_next = at(2026, 12, 1, 23)  # covers 23:00-24:00 local: still 1 December
    assert rules.hour_date(last_of_day, BERLIN).isoformat() == "2026-12-01"
    assert rules.hour_date(first_of_next, BERLIN).isoformat() == "2026-12-01"
    assert rules.hour_date(at(2026, 12, 2, 0), BERLIN).isoformat() == "2026-12-02"


def _hour(end: datetime, **kw: float) -> WeatherHour:
    return make_hour(end, end - timedelta(hours=100), forecast=True, **kw)

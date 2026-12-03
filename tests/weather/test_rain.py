"""Acceptance 9 and 11 (rain part): inferred rain events, never readings, forecasts leave no record."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest

from plantnurse.domain.actor import SYSTEM, Actor
from plantnurse.domain.enums import (
    Compass8,
    EnvironmentKind,
    HeightPreset,
    ObstructionPreset,
    WindowSizePreset,
)
from plantnurse.domain.events import EnvironmentRecordedEvent
from plantnurse.domain.light_weather import WeatherHour
from plantnurse.domain.services import NewPlant, PlacementInput, Plant
from tests.contracts.light_weather import make_hour
from tests.weather.conftest import World, at


def rain_hours(now: datetime, mm_in_24h: float, *, forecast_mm: float = 0.0) -> list[WeatherHour]:
    """30 measured hours ending at `now` (the last 24 share `mm_in_24h`), then 5 forecast hours."""
    per_hour = mm_in_24h / 24
    hours = [
        make_hour(
            now - timedelta(hours=i),
            now,
            forecast=False,
            precipitation_mm=per_hour if i < 24 else 0.0,
        )
        for i in range(30)
    ]
    hours += [
        make_hour(now + timedelta(hours=i), now, forecast=True, precipitation_mm=forecast_mm)
        for i in range(1, 6)
    ]
    return hours


class CareSpy:
    """Records the calls the service makes to Care.record_environment_event."""

    def __init__(self, world: World) -> None:
        self.calls: list[tuple[Actor, int, str, object]] = []
        real = world.services.care.record_environment_event

        async def spy(actor: Actor, plant_id: int, kind: EnvironmentKind, **kw: Any) -> Any:
            result = await real(actor, plant_id, kind, **kw)  # type: ignore[arg-type]
            self.calls.append((actor, plant_id, kw["dedupe_key"], result))
            return result

        world.services.care.record_environment_event = spy  # type: ignore[method-assign]


def nothing_else_was_written(world: World) -> None:
    """Rain is never a soil reading, a watering or a care entry."""
    store = world.services.store
    assert store.care_entries == {}
    assert store.readings == {}
    assert store.growth == {}
    assert store.occurrences == {}


async def test_three_mm_on_an_exposed_pot_creates_exactly_one_inferred_event_by_the_system(
    world: World,
) -> None:
    spy = CareSpy(world)
    now = world.clock.now()
    await world.set_location()
    plant = await world.outdoor_plant(rain_exposed=True)
    await world.serve(rain_hours(now, 3.0))
    events = await world.services.care.environment_events(plant.id)
    assert len(events) == 1
    (event,) = events
    assert event.kind is EnvironmentKind.rain
    assert event.amount_mm == pytest.approx(3.0)
    assert (event.period_start, event.period_end) == (now - timedelta(hours=24), now)
    assert event.happened_at == now
    assert [(c[0], c[2]) for c in spy.calls] == [(SYSTEM, f"rain:{plant.id}:2026-12-01")]
    nothing_else_was_written(world)


async def test_a_repeat_sync_creates_none(world: World) -> None:
    spy = CareSpy(world)
    now = world.clock.now()
    await world.set_location()
    plant = await world.outdoor_plant(rain_exposed=True)
    await world.serve(rain_hours(now, 3.0))
    await world.service.sync(force=True)
    await world.service.sync(force=True)
    assert len(await world.services.care.environment_events(plant.id)) == 1
    assert [c[3] is not None for c in spy.calls] == [True, False, False]  # Care said "already"
    nothing_else_was_written(world)


async def test_at_most_one_per_plant_per_local_date_and_a_new_date_a_new_event(
    world: World,
) -> None:
    now = world.clock.now()
    await world.set_location()
    plant = await world.outdoor_plant(rain_exposed=True)
    await world.serve(rain_hours(now, 3.0))
    world.clock.advance(
        timedelta(hours=3)
    )  # later on 1 December: the period end moves, the date does not
    await world.serve(rain_hours(world.clock.now(), 6.0))
    assert len(await world.services.care.environment_events(plant.id)) == 1
    world.clock.set(at(2026, 12, 2, 12))  # the next household date
    await world.serve(rain_hours(world.clock.now(), 4.0))
    events = await world.services.care.environment_events(plant.id)
    assert [e.period_end.date().isoformat() for e in events] == ["2026-12-02", "2026-12-01"]


@pytest.mark.parametrize(("mm", "expected"), [(1.5, 0), (1.99, 0), (2.0, 1), (10.0, 1)])
async def test_the_threshold_is_two_millimetres_in_24_hours(
    world: World, mm: float, expected: int
) -> None:
    now = world.clock.now()
    await world.set_location()
    plant = await world.outdoor_plant(rain_exposed=True)
    await world.serve(rain_hours(now, mm))
    assert len(await world.services.care.environment_events(plant.id)) == expected


async def test_a_sheltered_pot_gets_none_and_no_attempt_is_made(world: World) -> None:
    spy = CareSpy(world)
    now = world.clock.now()
    await world.set_location()
    plant = await world.outdoor_plant(rain_exposed=False)
    await world.serve(rain_hours(now, 8.0))
    assert await world.services.care.environment_events(plant.id) == ()
    assert spy.calls == []


async def test_an_archived_outdoor_plant_gets_none(world: World) -> None:
    now = world.clock.now()
    await world.set_location()
    plant = await world.outdoor_plant(rain_exposed=True)
    await world.services.inventory.archive(world.admin, plant.id)
    await world.serve(rain_hours(now, 8.0))
    assert await world.services.care.environment_events(plant.id) == ()


async def test_every_exposed_plant_gets_its_own_event(world: World) -> None:
    now = world.clock.now()
    await world.set_location()
    a = await world.outdoor_plant(rain_exposed=True)
    b = await world.outdoor_plant(rain_exposed=True)
    c = await world.outdoor_plant(rain_exposed=False)
    await world.serve(rain_hours(now, 3.0))
    assert [len(await world.services.care.environment_events(p.id)) for p in (a, b, c)] == [1, 1, 0]


async def test_a_ten_mm_forecast_that_disappears_leaves_no_record_anywhere(world: World) -> None:
    spy = CareSpy(world)
    now = world.clock.now()
    await world.set_location()
    plant = await world.outdoor_plant(rain_exposed=True)
    await world.serve(rain_hours(now, 0.0, forecast_mm=10.0))
    rainy = await world.service.forecast(36)
    assert sum(h.precipitation_mm or 0.0 for h in rainy) == pytest.approx(50.0)
    await world.serve(rain_hours(now, 0.0, forecast_mm=0.0))  # the forecast was revised away
    dry = await world.service.forecast(36)
    assert sum(h.precipitation_mm or 0.0 for h in dry) == 0.0
    assert spy.calls == []
    assert await world.services.care.environment_events(plant.id) == ()
    store = world.services.store
    assert store.env_events == {} and store.env_keys == set()
    assert not [e for e in store.events if isinstance(e, EnvironmentRecordedEvent)]
    nothing_else_was_written(world)


async def test_rain_before_the_24_hour_window_does_not_count(world: World) -> None:
    """More rain in the record is not always an event: only the last 24 hours decide."""
    now = world.clock.now()
    await world.set_location()
    plant = await world.outdoor_plant(rain_exposed=True)
    hours = rain_hours(now, 0.0)
    old = [
        h.model_copy(update={"precipitation_mm": 5.0})
        for h in hours
        if h.hour_end <= now - timedelta(hours=24)
    ]
    recent = [h for h in hours if h.hour_end > now - timedelta(hours=24)]
    await world.serve(sorted(old + recent, key=lambda h: h.hour_end))
    assert sum(h.precipitation_mm or 0.0 for h in old) >= 20.0
    assert await world.services.care.environment_events(plant.id) == ()


async def test_all_indoor_household_makes_no_event_no_alert_and_no_extra_request(
    world: World,
) -> None:
    """Acceptance 11: frost, heat, gust and rain fixtures change nothing without an outdoor plant."""
    spy = CareSpy(world)
    now = world.clock.now()
    await world.set_location()
    indoor = await world.indoor_plant()
    hours = rain_hours(now, 9.0)
    hours += [
        make_hour(
            now + timedelta(hours=i + 6),
            now,
            forecast=True,
            temperature_c=-5.0 if i == 0 else 35.0,
            dni=900.0,
            wind_gusts_ms=25.0,
        )
        for i in range(3)
    ]
    world.om.forecast_hours = hours
    result = await world.service.sync(force=True)
    assert result.requested is True
    assert len(world.om.requests) == 1  # the sync itself; nothing extra for rain or alerts
    assert await world.service.outdoor_alerts(indoor.id, 5.0) == ()
    assert spy.calls == []
    assert world.services.store.env_events == {}
    nothing_else_was_written(world)


def rain_between(now: datetime, per_hour: float, first_h: int, last_h: int) -> list[WeatherHour]:
    """30 measured hours ending at `now`; rain only in the hours ending first_h..last_h ago."""
    return [
        make_hour(
            now - timedelta(hours=i),
            now,
            forecast=False,
            precipitation_mm=per_hour if first_h <= i <= last_h else 0.0,
        )
        for i in range(30)
    ]


async def test_a_plant_moved_outdoors_after_the_rain_gets_no_event(world: World) -> None:
    """3 mm fell 10-20 hours ago; the plant went outdoors 6 hours ago and never saw it."""
    spy = CareSpy(world)
    now = world.clock.now()
    await world.set_location()
    plant = await world.outdoor_plant(rain_exposed=True, outdoors_for=timedelta(hours=6))
    await world.serve(rain_between(now, 0.3, 10, 19))
    assert await world.services.care.environment_events(plant.id) == ()
    assert spy.calls == []


async def test_rain_after_the_move_counts_and_the_event_covers_only_those_hours(
    world: World,
) -> None:
    now = world.clock.now()
    await world.set_location()
    plant = await world.outdoor_plant(rain_exposed=True, outdoors_for=timedelta(hours=6))
    await world.serve(rain_between(now, 0.5, 0, 5))  # 3 mm in the last 6 hours
    (event,) = await world.services.care.environment_events(plant.id)
    assert event.amount_mm == pytest.approx(3.0)
    assert (event.period_start, event.period_end) == (now - timedelta(hours=6), now)


async def test_only_rain_after_the_move_counts_toward_the_threshold(world: World) -> None:
    """1.5 mm before the move and 1.5 mm after: 3 mm fell, but the plant saw 1.5 mm."""
    now = world.clock.now()
    await world.set_location()
    plant = await world.outdoor_plant(rain_exposed=True, outdoors_for=timedelta(hours=6))
    hours = [
        h.model_copy(
            update={
                "precipitation_mm": 1.5 if h.hour_end in (now, now - timedelta(hours=12)) else 0.0
            }
        )
        for h in rain_between(now, 0.0, 0, 0)
    ]
    await world.serve(hours)
    assert await world.services.care.environment_events(plant.id) == ()


async def test_a_plant_outdoors_for_days_sees_the_whole_24_hours(world: World) -> None:
    now = world.clock.now()
    await world.set_location()
    plant = await world.outdoor_plant(rain_exposed=True, outdoors_for=timedelta(days=3))
    await world.serve(rain_between(now, 0.3, 10, 19))
    (event,) = await world.services.care.environment_events(plant.id)
    assert event.amount_mm == pytest.approx(3.0)
    assert event.period_start == now - timedelta(hours=24)


async def test_a_plant_moved_out_after_the_rain_stays_without_evidence_on_a_later_sync(
    world: World,
) -> None:
    """The sync that follows the move (the placement handler path) invents nothing either."""
    now = world.clock.now()
    await world.set_location()
    plant = await world.outdoor_plant(rain_exposed=True, outdoors_for=timedelta(hours=6))
    world.om.forecast_hours = rain_between(now, 0.3, 10, 19)
    await world.service.sync()
    await world.service.sync(force=True)
    assert await world.services.care.environment_events(plant.id) == ()


async def outdoor_plant_since(
    world: World, *, indoor_until: timedelta | None = None, edits: tuple[timedelta, ...] = ()
) -> Plant:
    """An outdoor plant. With `indoor_until`, it lived indoors until that long ago; each `edits`
    entry (time ago) appends a placement row in the same room (a height edit, as set_height does)."""
    now = world.clock.now()
    inventory = world.services.inventory
    room = await world.outdoor_room()
    try:
        if indoor_until is None:
            world.clock.set(now - timedelta(days=10))
            plant = await inventory.create_plant(
                world.admin, NewPlant(room_id=room.id, rain_exposed=True)
            )
        else:
            indoor = await inventory.quick_room(
                world.admin,
                "Den",
                Compass8.s,
                window=WindowSizePreset.medium,
                obstruction=ObstructionPreset.open_sky,
            )
            world.clock.set(now - timedelta(days=10))
            plant = await inventory.create_plant(
                world.admin, NewPlant(room_id=indoor.id, rain_exposed=True)
            )
            world.clock.set(now - indoor_until)
            await inventory.place(
                world.admin,
                plant.id,
                PlacementInput(
                    room_id=room.id,
                    x_m=None,
                    y_m=None,
                    height_preset=HeightPreset.exact,
                    canopy_height_m=0.5,
                ),
            )
        for ago in sorted(edits, reverse=True):
            world.clock.set(now - ago)
            await inventory.set_height(
                world.admin, plant.id, HeightPreset.exact, 0.4 + ago / timedelta(hours=100)
            )
    finally:
        world.clock.set(now)
    return plant


async def test_a_spot_or_height_edit_does_not_cut_the_rain_an_established_plant_saw(
    world: World,
) -> None:
    now = world.clock.now()
    await world.set_location()
    plant = await outdoor_plant_since(world, edits=(timedelta(hours=2),))
    assert len(await world.services.inventory.placements(plant.id)) == 2  # the edit is a new row
    await world.serve(rain_between(now, 0.3, 10, 19))
    (event,) = await world.services.care.environment_events(plant.id)
    assert event.amount_mm == pytest.approx(3.0)
    assert (event.period_start, event.period_end) == (now - timedelta(hours=24), now)


async def test_a_height_edit_after_a_move_outdoors_keeps_the_run_start_at_the_move(
    world: World,
) -> None:
    now = world.clock.now()
    await world.set_location()
    plant = await outdoor_plant_since(
        world, indoor_until=timedelta(hours=6), edits=(timedelta(hours=2),)
    )
    await world.serve(rain_between(now, 0.3, 10, 19))  # fell while the plant was indoors
    assert await world.services.care.environment_events(plant.id) == ()


async def test_rain_after_an_indoor_spell_counts_from_the_move_outdoors_not_the_edit(
    world: World,
) -> None:
    now = world.clock.now()
    await world.set_location()
    plant = await outdoor_plant_since(
        world, indoor_until=timedelta(hours=6), edits=(timedelta(hours=2),)
    )
    await world.serve(rain_between(now, 0.5, 0, 5))  # 3 mm in the last 6 hours
    (event,) = await world.services.care.environment_events(plant.id)
    assert event.amount_mm == pytest.approx(3.0)
    assert event.period_start == now - timedelta(hours=6)  # the move, not the edit 2 h ago

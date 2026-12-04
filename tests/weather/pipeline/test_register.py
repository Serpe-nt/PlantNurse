"""Acceptance 13: register() binds Light, subscribes to the events and adds both jobs."""

from __future__ import annotations

from datetime import time
from typing import cast

import pytest

from plantnurse.container import Container, Daily, EveryTick
from plantnurse.domain.events import (
    ArchiveRevisedEvent,
    LocationChangedEvent,
    PlacementChangedEvent,
    PlantArchivedEvent,
    PlantPurgedEvent,
    PlantRestoredEvent,
    RoomChangedEvent,
    RoomCreatedEvent,
)
from plantnurse.domain.light_weather import Light, Weather
from plantnurse.domain.services import Household, Inventory
from plantnurse.weather.pipeline import register
from plantnurse.weather.pipeline.service import LightService
from plantnurse.weather.service import WeatherService
from tests.weather.conftest import World
from tests.weather.test_register import FakeContainer


async def test_register_binds_light_subscribes_to_the_events_and_adds_both_jobs(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    container = FakeContainer(world.clock)
    container.db = world.db
    container.events = world.bus  # type: ignore[assignment]
    recorded: list[tuple[type, str, object]] = []
    monkeypatch.setattr(
        world.bus, "subscribe", lambda t, n, h: recorded.append((t, n, h)), raising=False
    )
    container.provide(Household, world.services.household)
    container.provide(Inventory, world.services.inventory)
    container.provide(WeatherService, world.service)
    container.provide(Weather, world.service)

    register(cast(Container, container))

    service = container.provided[Light]
    assert isinstance(service, LightService)
    assert {(t, n) for t, n, _ in recorded} == {
        (RoomCreatedEvent, "weather.light_room_created"),
        (RoomChangedEvent, "weather.light_room_changed"),
        (PlacementChangedEvent, "weather.light_placement_changed"),
        (PlantArchivedEvent, "weather.light_plant_archived"),
        (PlantRestoredEvent, "weather.light_plant_restored"),
        (PlantPurgedEvent, "weather.light_plant_purged"),
        (LocationChangedEvent, "weather.light_location_changed"),
        (ArchiveRevisedEvent, "weather.light_archive_revised"),
    }
    handlers = {n: h for _, n, h in recorded}
    assert handlers["weather.light_placement_changed"] == service.on_placement_changed
    assert handlers["weather.light_archive_revised"] == service.on_archive_revised
    assert handlers["weather.light_room_created"] == service.on_room_changed

    jobs = {j.name: j for j in container.jobs.list()}
    assert set(jobs) == {"light.yesterday", "light.heatmaps"}
    assert jobs["light.yesterday"].schedule == Daily(time(5, 30))
    assert jobs["light.yesterday"].after == ("weather.sync",)
    assert jobs["light.heatmaps"].schedule == EveryTick()
    assert jobs["light.heatmaps"].after == ()

    calls: list[str] = []

    async def yesterday() -> tuple[()]:
        calls.append("yesterday")
        return ()

    async def heatmaps() -> None:
        calls.append("heatmaps")
        return None

    monkeypatch.setattr(service, "compute_yesterday", yesterday)
    monkeypatch.setattr(service, "process_heatmap_queue", heatmaps)
    now = world.clock.now()
    await container.jobs.get("light.yesterday").fn(now)
    await container.jobs.get("light.heatmaps").fn(now)
    assert calls == ["yesterday", "heatmaps"]

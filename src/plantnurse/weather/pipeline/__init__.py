"""Light pipeline (T27): cached tables, stored daily light with dated placement, monthly profiles,
verdicts, the outlook and room heatmaps as a background job. Provides `Light`.

`weather.register` discovers this sub-package and calls its `register` (app.md section 2.4).
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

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
from plantnurse.weather.pipeline import constants as K
from plantnurse.weather.pipeline.service import LightService
from plantnurse.weather.service import WeatherService

if TYPE_CHECKING:
    from plantnurse.container import Container

__all__ = ["LightService", "register"]

SUBSCRIPTIONS = (
    "weather.light_room_created",
    "weather.light_room_changed",
    "weather.light_placement_changed",
    "weather.light_plant_archived",
    "weather.light_plant_restored",
    "weather.light_plant_purged",
    "weather.light_location_changed",
    "weather.light_archive_revised",
)


def register(container: Container) -> None:
    """Bind Light, subscribe to the room, window, placement, plant, location and archive events, and
    add the `light.yesterday` and `light.heatmaps` jobs."""
    from plantnurse.container import Daily, EveryTick

    service = LightService(
        db=container.db,
        clock=container.clock,
        events=container.events,
        household=lambda: container.get(Household),
        inventory=lambda: container.get(Inventory),
        sun=container.get(WeatherService).sun,
        sync=lambda: container.get(Weather).sync(),
    )
    container.provide(Light, service)
    bus = container.events
    bus.subscribe(RoomCreatedEvent, SUBSCRIPTIONS[0], service.on_room_changed)
    bus.subscribe(RoomChangedEvent, SUBSCRIPTIONS[1], service.on_room_changed)
    bus.subscribe(PlacementChangedEvent, SUBSCRIPTIONS[2], service.on_placement_changed)
    bus.subscribe(PlantArchivedEvent, SUBSCRIPTIONS[3], service.on_plant_archived_or_restored)
    bus.subscribe(PlantRestoredEvent, SUBSCRIPTIONS[4], service.on_plant_archived_or_restored)
    bus.subscribe(PlantPurgedEvent, SUBSCRIPTIONS[5], service.on_plant_purged)
    bus.subscribe(LocationChangedEvent, SUBSCRIPTIONS[6], service.on_location_changed)
    bus.subscribe(ArchiveRevisedEvent, SUBSCRIPTIONS[7], service.on_archive_revised)

    async def yesterday_job(now: datetime) -> None:
        await service.compute_yesterday()

    async def heatmap_job(now: datetime) -> None:
        await service.process_heatmap_queue()

    container.jobs.add(K.YESTERDAY_JOB, Daily(K.YESTERDAY_AT), ("weather.sync",), yesterday_job)
    container.jobs.add(K.HEATMAP_JOB, EveryTick(), (), heatmap_job)

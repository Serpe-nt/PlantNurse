"""Weather (T20): Open-Meteo client, three-hourly sync, dated archive, sun positions, inferred rain,
outdoor alerts, heating season, dark months and the weather summary. Provides `Weather`.

`weather.pipeline` (T27) builds on it and provides `Light`; `register` calls it when it exists.
"""

from __future__ import annotations

import importlib
import importlib.util
from datetime import datetime
from typing import TYPE_CHECKING

from plantnurse.domain.events import LocationChangedEvent, PlacementChangedEvent
from plantnurse.domain.light_weather import SyncResult, Weather
from plantnurse.domain.services import Care, Household, Inventory
from plantnurse.weather.client import OpenMeteoClient
from plantnurse.weather.service import WeatherService

if TYPE_CHECKING:
    from plantnurse.container import Container

PIPELINE = "plantnurse.weather.pipeline"
SYNC_JOB = "weather.sync"
ARCHIVE_JOB = "weather.archive"

__all__ = ["ARCHIVE_JOB", "PIPELINE", "SYNC_JOB", "WeatherService", "register", "sync_now"]


def register(container: Container) -> None:
    """Bind Weather, subscribe to location and placement events, add the two jobs, and call the
    pipeline's register when that sub-package exists (app.md section 2.4)."""
    from plantnurse.container import EveryTick, Interval
    from plantnurse.weather.constants import SYNC_INTERVAL

    service = WeatherService(
        db=container.db,
        clock=container.clock,
        events=container.events,
        state=container.state_for("weather"),
        household=lambda: container.get(Household),
        inventory=lambda: container.get(Inventory),
        care=lambda: container.get(Care),
        client=OpenMeteoClient(sleep=container.clock.sleep),
    )
    container.provide(Weather, service)
    container.provide(WeatherService, service)  # for weather.pipeline, which reads the stores

    async def sync_job(now: datetime) -> None:
        await service.sync()

    async def archive_job(now: datetime) -> None:
        await service.archive_job()

    container.jobs.add(SYNC_JOB, Interval(int(SYNC_INTERVAL.total_seconds())), (), sync_job)
    container.jobs.add(ARCHIVE_JOB, EveryTick(), (), archive_job)
    container.events.subscribe(
        LocationChangedEvent, "weather.location_changed", service.on_location_changed
    )
    container.events.subscribe(
        PlacementChangedEvent, "weather.placement_changed", service.on_placement_changed
    )
    container.on_shutdown(service.aclose)
    if importlib.util.find_spec(PIPELINE) is not None:
        importlib.import_module(PIPELINE).register(container)


async def sync_now(container: Container) -> SyncResult:
    """The engine's morning order: weather sync first, then light for yesterday, then evaluation."""
    return await container.get(Weather).sync()

"""Fixtures of the weather tests: the real WeatherService on a migrated database, the fakes of
Household, Inventory and Care, and a recorded stand-in for Open-Meteo. No network."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest

from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Database
from plantnurse.db.models.services import LocationRow
from plantnurse.domain.actor import Actor, member_actor
from plantnurse.domain.enums import Compass8, ObstructionPreset, Railing, WindowSizePreset
from plantnurse.domain.events import LocationChangedEvent
from plantnurse.domain.light_weather import GeocodeCandidate, WeatherHour
from plantnurse.domain.services import Location, NewPlant, Plant, Room
from plantnurse.events import EventBus
from plantnurse.state import StateHandle
from plantnurse.weather.client import OpenMeteoClient
from plantnurse.weather.service import WeatherService
from tests.fakes.services import FakeServices
from tests.weather.openmeteo import FakeOpenMeteo

ZONE = "Europe/Berlin"
BERLIN = (52.52, 13.41, 38.0, ZONE)


def candidate(
    lat: float = 52.52, lon: float = 13.41, elev: float = 38.0, zone: str = ZONE
) -> GeocodeCandidate:
    return GeocodeCandidate(
        city="Testville",
        region=None,
        country=None,
        country_code=None,
        latitude=lat,
        longitude=lon,
        elevation_m=elev,
        time_zone=zone,
    )


@dataclass
class World:
    """The service under test with everything around it."""

    clock: ManualClock
    db: Database
    bus: EventBus
    services: FakeServices
    om: FakeOpenMeteo
    service: WeatherService
    admin: Actor
    sleeps: list[float] = field(default_factory=list)
    _outdoor_rooms: dict[tuple[Compass8, bool, Railing], Room] = field(default_factory=dict)

    async def set_location(
        self, lat: float = 52.52, lon: float = 13.41, elev: float = 38.0, zone: str = ZONE
    ) -> Location:
        """Household.set_location on the fake, a matching row for the foreign keys, and the event."""
        loc = await self.services.household.set_location(
            self.admin, candidate(lat, lon, elev, zone)
        )
        async with self.db.transaction() as session:
            session.add(
                LocationRow(
                    id=loc.id,
                    city=loc.city,
                    region=loc.region,
                    country=loc.country,
                    latitude=loc.latitude,
                    longitude=loc.longitude,
                    elevation_m=loc.elevation_m,
                    time_zone=loc.time_zone,
                    created_at=self.clock.now(),
                )
            )
        await self.service.on_location_changed(
            LocationChangedEvent(location_id=loc.id, occurred_at=self.clock.now())
        )
        return loc

    async def clear_location(self) -> None:
        await self.services.household.clear_location(self.admin)
        await self.service.on_location_changed(
            LocationChangedEvent(location_id=None, occurred_at=self.clock.now())
        )

    async def outdoor_room(
        self,
        facing: Compass8 = Compass8.s,
        slab_above: bool = False,
        railing: Railing = Railing.none,
    ) -> Room:
        key = (facing, slab_above, railing)
        if key not in self._outdoor_rooms:
            name = f"Balcony {len(self._outdoor_rooms) + 1}"
            self._outdoor_rooms[key] = await self.services.inventory.quick_outdoor(
                self.admin, name, facing, slab_above, railing
            )
        return self._outdoor_rooms[key]

    async def outdoor_plant(
        self,
        *,
        rain_exposed: bool = False,
        room: Room | None = None,
        outdoors_for: timedelta = timedelta(days=10),
    ) -> Plant:
        """A plant whose outdoor placement began `outdoors_for` ago (by default: for days)."""
        room = room or await self.outdoor_room()
        now = self.clock.now()
        self.clock.set(now - outdoors_for)
        try:
            return await self.services.inventory.create_plant(
                self.admin, NewPlant(room_id=room.id, rain_exposed=rain_exposed)
            )
        finally:
            self.clock.set(now)

    async def indoor_plant(self) -> Plant:
        room = await self.services.inventory.quick_room(
            self.admin,
            "Living room",
            Compass8.s,
            window=WindowSizePreset.medium,
            obstruction=ObstructionPreset.open_sky,
        )
        return await self.services.inventory.create_plant(self.admin, NewPlant(room_id=room.id))

    async def serve(self, hours: Sequence[WeatherHour]) -> None:
        """Serve these hours as the forecast reply and sync for real."""
        self.om.forecast_hours = list(hours)
        await self.service.sync(force=True)


@pytest.fixture
async def world(manual_clock: ManualClock, migrated_db: Settings) -> AsyncIterator[World]:
    db = Database(migrated_db)
    bus = EventBus(db, manual_clock)
    services = FakeServices(manual_clock, default_time_zone=ZONE)
    om = FakeOpenMeteo()
    sleeps: list[float] = []

    async def no_wait(seconds: float) -> None:
        sleeps.append(seconds)

    service = WeatherService(
        db=db,
        clock=manual_clock,
        events=bus,
        state=StateHandle("weather", db, manual_clock),
        household=lambda: services.household,
        inventory=lambda: services.inventory,
        care=lambda: services.care,
        client=OpenMeteoClient(transport=om.transport, sleep=no_wait),
    )
    member = await services.users.ensure_admin(services.store.admin_telegram_id)
    try:
        yield World(
            clock=manual_clock,
            db=db,
            bus=bus,
            services=services,
            om=om,
            service=service,
            admin=member_actor(member.id, member.role),
            sleeps=sleeps,
        )
    finally:
        await service.aclose()
        await db.close()


def at(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)

"""Test support for the light pipeline: synthetic weather, the Lab (the real LightService on a
migrated database with the fakes of Household and Inventory) and the Light conformance arrange hooks.

Weather is built from the sun's position (no network); everything else is the real code: the
database, the event bus, T20's WeatherService with its recorded-style Open-Meteo stand-in, T11 and T15.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np

from plantnurse.clock import local_date, local_to_utc
from plantnurse.db.models.services import PlantRow, RoomRow, UserRow
from plantnurse.domain.enums import (
    HeightPreset,
    ObstructionPreset,
    Railing,
    RoomKind,
    Wall,
    WallReflectance,
    WindowSizePreset,
)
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
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.light_weather import RoomFrame, WeatherHour, WindowFrame
from plantnurse.domain.services import (
    NewPlant,
    ObstructionProfile,
    OutdoorSetup,
    Overhang,
    PlacementInput,
    Plant,
    Room,
    RoomGeometry,
    WindowInput,
)
from plantnurse.light import Location, sun_positions_for_hours
from plantnurse.light import integration as li
from plantnurse.weather.pipeline import store
from plantnurse.weather.pipeline.geometry import PlantGeometry
from plantnurse.weather.pipeline.profiles import encode_months
from plantnurse.weather.pipeline.service import LightService
from tests.weather.conftest import World

ZONE = "Europe/Berlin"
HOUR = timedelta(hours=1)


def window_input(w: WindowFrame, **extra: Any) -> WindowInput:
    return WindowInput(
        wall=w.wall,
        offset_m=w.offset_m,
        width_m=w.width_m,
        height_m=w.height_m,
        sill_m=w.sill_m,
        reveal_depth_m=w.reveal_depth_m,
        **extra,
    )


def geometry(
    frame: RoomFrame,
    windows: Sequence[WindowFrame | WindowInput],
    *,
    kind: RoomKind = RoomKind.indoor,
    name: str = "Room",
    reflectance: WallReflectance = WallReflectance.medium,
) -> RoomGeometry:
    inputs = tuple(w if isinstance(w, WindowInput) else window_input(w) for w in windows)
    return RoomGeometry(
        name=name,
        kind=kind,
        width_m=frame.width_m,
        depth_m=frame.depth_m,
        height_m=frame.height_m,
        rotation_deg=frame.rotation_deg,
        wall_reflectance=reflectance,
        outdoor=(
            OutdoorSetup(slab_above=False, railing=Railing.none)
            if kind is RoomKind.outdoor
            else None
        ),
        windows=() if kind is RoomKind.outdoor else inputs,
    )


def sky_hours(
    location: Location,
    hour_ends: Sequence[datetime],
    *,
    fetched_at: datetime,
    cloud: float = 1.0,
    snow_m: float = 0.0,
    forecast: bool = False,
) -> list[WeatherHour]:
    """Hourly means of a plausible sky: beam and diffuse follow the sun's height; `cloud` scales the
    beam (1.0 clear, 0.0 overcast)."""
    sun = sun_positions_for_hours(location, list(hour_ends))
    sin_up = np.clip(np.sin(np.radians(sun.apparent_elevation_deg)), 0.0, None)
    out = []
    for i, end in enumerate(hour_ends):
        beam = float(700.0 * cloud * np.mean(sin_up[i] ** 1.3))
        dhi = float(60.0 + 90.0 * (1.0 - 0.6 * cloud)) * float(np.mean(sin_up[i]))
        out.append(
            WeatherHour(
                hour_end=end,
                is_forecast=forecast,
                fetched_at=fetched_at,
                temperature_c=8.0,
                relative_humidity=70.0,
                precipitation_mm=0.0,
                cloud_cover=50.0,
                wind_speed_ms=2.0,
                wind_gusts_ms=4.0,
                snow_depth_m=snow_m,
                direct_radiation=beam,
                direct_normal_irradiance=beam,
                diffuse_radiation=dhi,
                shortwave_radiation=beam + dhi,
            )
        )
    return out


def solar_ghi(latitude: float, longitude: float) -> Callable[[datetime], float]:
    """A global-radiation function of the hour end for the archive stand-in, tied to the sun's height
    (declination and hour angle in closed form, no equation of time): the shape follows the real sun,
    so a point's lit hours and the sunny hours line up as they would in life."""

    def ghi(hour_end: datetime) -> float:
        mid = hour_end - HOUR / 2
        day = mid.timetuple().tm_yday
        decl = math.radians(23.44) * math.sin(2 * math.pi * (day - 81) / 365.0)
        hours = mid.hour + mid.minute / 60.0 + longitude / 15.0 - 12.0
        phi = math.radians(latitude)
        sin_el = math.sin(phi) * math.sin(decl) + math.cos(phi) * math.cos(decl) * math.cos(
            math.radians(15.0 * hours)
        )
        return float(round(900.0 * max(sin_el, 0.0) ** 1.2, 1))

    return ghi


def local_day_hour_ends(day: date, zone: str) -> list[datetime]:
    z = ZoneInfo(zone)
    start = local_to_utc(day, time(0), z)
    end = local_to_utc(day + timedelta(days=1), time(0), z)
    n = round((end - start) / HOUR)
    return [start + HOUR * (i + 1) for i in range(n)]


class Lab:
    """The real LightService with the fakes of Household and Inventory behind it."""

    def __init__(self, world: World) -> None:
        self.w = world
        self.clock = world.clock
        self.inv = world.services.inventory
        self.admin = world.admin
        self.svc = LightService(
            db=world.db,
            clock=world.clock,
            events=world.bus,
            household=lambda: world.services.household,
            inventory=lambda: world.services.inventory,
            sun=world.service.sun,
            sync=world.service.sync,
        )
        self._seen = 0
        self.frames: dict[RoomId, RoomFrame] = {}

    def restart(self) -> LightService:
        """A new service on the same database: what a new process starts with (empty caches, no scan done)."""
        self.svc = LightService(
            db=self.w.db,
            clock=self.clock,
            events=self.w.bus,
            household=lambda: self.w.services.household,
            inventory=lambda: self.w.services.inventory,
            sun=self.w.service.sun,
            sync=self.w.service.sync,
        )
        return self.svc

    # --- events and foreign-key rows ---------------------------------------------------------

    async def mirror(self) -> None:
        """Rows for the fake's members, rooms and plants, which the foreign keys of my tables need."""
        store = self.w.services.store
        async with self.w.db.transaction() as session:
            for m in store.members.values():
                if await session.get(UserRow, int(m.id)) is None:
                    session.add(
                        UserRow(
                            id=int(m.id),
                            telegram_user_id=m.telegram_user_id,
                            display_name=m.display_name,
                            role=m.role,
                            joined_at=self.clock.now(),
                        )
                    )
            await session.flush()
            for r in store.rooms.values():
                if await session.get(RoomRow, int(r.id)) is None:
                    session.add(
                        RoomRow(
                            id=int(r.id),
                            name=r.name,
                            kind=r.kind,
                            width_m=r.width_m,
                            depth_m=r.depth_m,
                            height_m=r.height_m,
                            rotation_deg=r.rotation_deg,
                            wall_reflectance=r.wall_reflectance,
                            created_at=self.clock.now(),
                        )
                    )
            await session.flush()
            for p in store.plants.values():
                if await session.get(PlantRow, int(p.id)) is None:
                    session.add(
                        PlantRow(
                            id=int(p.id),
                            nickname=p.nickname,
                            added_by=int(p.added_by),
                            added_at=p.added_at,
                        )
                    )

    async def pump(self) -> None:
        """Deliver the events the Inventory and Household fakes emitted since the last call."""
        await self.mirror()
        handlers: dict[type, Any] = {
            RoomCreatedEvent: self.svc.on_room_changed,
            RoomChangedEvent: self.svc.on_room_changed,
            PlacementChangedEvent: self.svc.on_placement_changed,
            PlantArchivedEvent: self.svc.on_plant_archived_or_restored,
            PlantRestoredEvent: self.svc.on_plant_archived_or_restored,
            PlantPurgedEvent: self.svc.on_plant_purged,
            LocationChangedEvent: self.svc.on_location_changed,
            ArchiveRevisedEvent: self.svc.on_archive_revised,
        }
        events = self.w.services.store.events
        while self._seen < len(events):
            event = events[self._seen]
            self._seen += 1
            handler = handlers.get(type(event))
            if handler is not None:
                await handler(event)

    # --- arrange -----------------------------------------------------------------------------

    async def location(
        self, lat: float = 50.0, lon: float = 8.0, elev: float = 100.0, zone: str = ZONE
    ) -> None:
        await self.w.set_location(lat, lon, elev, zone)
        await self.pump()

    async def clear_location(self) -> None:
        await self.w.clear_location()
        await self.pump()

    async def room(
        self,
        frame: RoomFrame,
        windows: Sequence[WindowFrame | WindowInput] = (),
        *,
        kind: RoomKind = RoomKind.indoor,
        name: str | None = None,
        reflectance: WallReflectance = WallReflectance.medium,
        deliver: bool = True,
    ) -> Room:
        room = await self.inv.create_room(
            self.admin,
            geometry(
                frame,
                windows,
                kind=kind,
                name=name or f"Room {len(self.frames) + 1}",
                reflectance=reflectance,
            ),
        )
        self.frames[room.id] = frame
        await self.pump() if deliver else await self.mirror()
        return room

    async def change_room(
        self,
        room_id: RoomId,
        frame: RoomFrame,
        windows: Sequence[WindowFrame | WindowInput],
        *,
        name: str | None = None,
    ) -> Room:
        old = await self.inv.room(room_id)
        keep = {(w.wall, w.offset_m, w.width_m, w.sill_m, w.height_m): w.id for w in old.windows}
        inputs = []
        for w in windows:
            wi = w if isinstance(w, WindowInput) else window_input(w)
            wid = keep.get((wi.wall, wi.offset_m, wi.width_m, wi.sill_m, wi.height_m))
            inputs.append(wi.model_copy(update={"id": wid}))
        g = geometry(frame, inputs, name=name or old.name, reflectance=old.wall_reflectance)
        room = await self.inv.save_room(self.admin, room_id, old.revision, g)
        self.frames[room_id] = frame
        await self.pump()
        return room

    async def plant(
        self,
        room: Room | RoomId,
        x: float | None,
        y: float | None,
        canopy: float = 0.8,
        width: float | None = 0.3,
        *,
        nickname: str | None = None,
        deliver: bool = True,
        since: datetime | None = None,
    ) -> Plant:
        """Create and place a plant; `since` backdates the placement (the clock is set back for it)."""
        room_id = room.id if isinstance(room, Room) else room
        now = self.clock.now()
        if since is not None:
            self.clock.set(since)
        try:
            plant = await self.inv.create_plant(
                self.admin, NewPlant(room_id=room_id, nickname=nickname)
            )
            await self.mirror()
            await self._place(plant.id, room_id, x, y, canopy, width, None)
        finally:
            self.clock.set(now)
        await self.pump() if deliver else await self.mirror()
        return await self.inv.plant(plant.id)

    async def _place(
        self,
        plant_id: PlantId,
        room_id: RoomId,
        x: float | None,
        y: float | None,
        canopy: float,
        width: float | None,
        at: datetime | None,
    ) -> None:
        await self.inv.place(
            self.admin,
            plant_id,
            PlacementInput(
                room_id=room_id,
                x_m=x,
                y_m=y,
                height_preset=HeightPreset.exact,
                canopy_height_m=canopy,
                canopy_width_m=width,
                effective_from=at,
            ),
        )

    async def move(
        self,
        plant_id: PlantId,
        x: float | None,
        y: float | None,
        canopy: float = 0.8,
        *,
        room_id: RoomId | None = None,
        width: float | None = 0.3,
        at: datetime | None = None,
    ) -> None:
        current = await self.inv.plant(plant_id)
        assert current.placement is not None
        await self._place(plant_id, room_id or current.placement.room_id, x, y, canopy, width, at)
        await self.pump()

    # --- weather -----------------------------------------------------------------------------

    async def archive(self) -> None:
        """Three archive years and their sun positions, from the stand-in service."""
        await self.w.service.archive_job()

    async def serve(self, hours: Sequence[WeatherHour]) -> None:
        await self.w.serve(hours)

    async def measured_days(
        self, first: date, last: date, *, zone: str = ZONE, **sky: Any
    ) -> list[WeatherHour]:
        """Serve every hour of the local dates first..last (measured: the clock is past them)."""
        loc = await self.w.services.household.location()
        assert loc is not None
        site = Location(loc.latitude, loc.longitude, loc.elevation_m)
        ends: list[datetime] = []
        day = first
        while day <= last:
            ends += local_day_hour_ends(day, zone)
            day += timedelta(days=1)
        hours = sky_hours(site, ends, fetched_at=self.clock.now(), **sky)
        await self.serve(hours)
        return hours

    async def script_profile(
        self,
        plant_id: PlantId,
        dli: Sequence[float],
        *,
        exceed: dict[int, tuple[float, float, float]] | None = None,
        geo: PlantGeometry | None = None,
    ) -> None:
        """Store these twelve monthly values (and exceedance hours by month) as the profile of a
        geometry (the plant's current one by default): the row the pipeline would have built."""
        ctx = await self.svc._ctx(plant_id)
        state = await self.svc.inputs.archive_state(ctx.location)
        assert state is not None
        months = [
            li.MonthMeans(m + 1, 90, v, v, 0.0, (exceed or {}).get(m + 1, (0.0, 0.0, 0.0)), 0.0)
            for m, v in enumerate(dli)
        ]
        key = ((geo or ctx.geo).hash, int(ctx.location.id), state.revision, li.model_key())
        async with self.w.db.transaction() as session:
            await store.put_monthly(session, key, encode_months(months), self.clock.now())

    def today(self, zone: str = ZONE) -> date:
        return local_date(self.clock.now(), ZoneInfo(zone))

    async def weather_ready(self) -> None:
        """The archive complete and the last five days measured."""
        await self.archive()
        today = self.today()
        await self.measured_days(today - timedelta(days=5), today - timedelta(days=1))


def quick_room_frame() -> RoomFrame:
    return RoomFrame(width_m=4.0, depth_m=5.0, height_m=2.6, rotation_deg=0.0)


def utc(y: int, m: int, d: int, h: int = 0, mi: int = 0) -> datetime:
    return datetime(y, m, d, h, mi, tzinfo=UTC)


__all__ = [
    "HOUR",
    "ZONE",
    "Lab",
    "ObstructionPreset",
    "ObstructionProfile",
    "Overhang",
    "Wall",
    "WindowSizePreset",
    "geometry",
    "math",
    "quick_room_frame",
    "sky_hours",
    "utc",
    "window_input",
]

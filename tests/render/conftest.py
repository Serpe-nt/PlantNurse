"""Fixtures of the render tests: the real RenderService on a migrated database, the fakes of the services,
Engine, CareAdvisor, species profiles, Light and ArtLibrary around it, and the canonical household
mirrored into FakeLight. No network."""

from __future__ import annotations

import io
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, cast

import pytest
from PIL import Image, ImageDraw

from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Database
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import SpeciesKnowledge
from plantnurse.domain.enums import (
    CareKind,
    GlazingPreset,
    HeightPreset,
    PhotoSource,
    PlantStatus,
    RoomKind,
    StatusSource,
    ViewType,
    Wall,
)
from plantnurse.domain.ids import AttachmentId, PlantId, RoomId
from plantnurse.domain.light_weather import RoomFrame, WindowFrame
from plantnurse.domain.services import (
    CareInput,
    NewPlant,
    PlacementInput,
    PlantFactsUpdate,
    Room,
    RoomGeometry,
    WindowInput,
)
from plantnurse.render.resolve import Ports
from plantnurse.render.service import RenderService
from tests.fakes.art import FakeArtLibrary
from tests.fakes.household import LOCATION, load_household
from tests.fakes.light_weather import FakeLight
from tests.fakes.plugin_core import FakeWorld
from tests.fakes.services import FakeServices


def photo_bytes(seed: int = 0, size: tuple[int, int] = (800, 1000)) -> bytes:
    """A deterministic JPEG that looks like something: a green gradient with leaf-like blobs."""
    image = Image.new("RGB", size, (200 - seed * 7 % 60, 225, 205))
    draw = ImageDraw.Draw(image)
    w, h = size
    for k in range(7):
        x = w * (0.2 + 0.1 * ((k * 3 + seed) % 7))
        y = h * (0.15 + 0.1 * ((k * 5 + seed) % 6))
        draw.ellipse(
            (x - 90, y - 160, x + 90, y + 160), fill=(30 + k * 12, 110 + k * 10, 60 + seed * 5 % 40)
        )
    draw.rectangle((w * 0.35, h * 0.82, w * 0.65, h), fill=(170, 100, 70))
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=85)
    return out.getvalue()


@dataclass(frozen=True)
class Sample:
    plant_id: PlantId
    room_id: RoomId


@dataclass
class World:
    """The render service under test with everything around it."""

    clock: ManualClock
    fake: FakeWorld
    light: FakeLight
    art: FakeArtLibrary
    render: RenderService
    admin: Actor
    ids: Mapping[str, Any]  # canonical household IDs by key; Any so they pass as PlantId or RoomId
    draws: list[int]

    @property
    def services(self) -> FakeServices:
        return self.fake.services

    async def mirror_room(self, room: Room) -> None:
        """Tell FakeLight about a room the inventory holds (same ID)."""
        frame = RoomFrame(
            width_m=room.width_m,
            depth_m=room.depth_m,
            height_m=room.height_m,
            rotation_deg=room.rotation_deg,
        )
        windows = [
            WindowFrame(
                wall=w.wall,
                offset_m=w.offset_m,
                width_m=w.width_m,
                height_m=w.height_m,
                sill_m=w.sill_m,
                reveal_depth_m=w.reveal_depth_m,
            )
            for w in room.windows
        ]
        await self.light.arrange.room(frame, windows, kind=room.kind, room_id=room.id)

    async def mirror_plant(self, plant_id: PlantId) -> None:
        """Tell FakeLight about a placed plant (same ID)."""
        plant = await self.services.inventory.plant(plant_id)
        spot = plant.placement
        assert spot is not None
        await self.light.arrange.plant(
            spot.room_id,
            spot.x_m,
            spot.y_m,
            spot.canopy_height_m,
            plant_id=plant_id,
            height_source=spot.height_source,
        )

    async def new_room(
        self,
        rotation_deg: float = 0.0,
        windows: tuple[tuple[str, float, float], ...] = (),
        *,
        name: str = "Test room",
        width_m: float = 4.0,
        depth_m: float = 3.0,
    ) -> Room:
        room = await self.services.inventory.create_room(
            self.admin,
            RoomGeometry(
                name=name,
                kind=RoomKind.indoor,
                width_m=width_m,
                depth_m=depth_m,
                height_m=2.6,
                rotation_deg=rotation_deg,
                windows=tuple(
                    WindowInput(
                        wall=Wall(wall),
                        offset_m=offset,
                        width_m=width,
                        height_m=1.4,
                        sill_m=0.8,
                        glazing=GlazingPreset.double,
                    )
                    for wall, offset, width in windows
                ),
            ),
        )
        await self.mirror_room(room)
        return room

    async def new_plant(
        self,
        room: Room,
        nickname: str,
        x_m: float | None = 1.0,
        y_m: float | None = 1.0,
        species: str | None = None,
        species_name: str | None = None,
        status: PlantStatus = PlantStatus.healthy,
    ) -> PlantId:
        inv = self.services.inventory
        plant = await inv.create_plant(
            self.admin,
            NewPlant(
                room_id=room.id,
                nickname=nickname,
                species_key=species,
                species_name=species_name,
            ),
        )
        if x_m is not None and y_m is not None:
            await inv.place(
                self.admin,
                plant.id,
                PlacementInput(room_id=room.id, x_m=x_m, y_m=y_m, height_preset=HeightPreset.table),
            )
            await self.mirror_plant(plant.id)
        else:
            await self.light.arrange.plant(room.id, None, None, 1.2, plant_id=plant.id)
        if status is not PlantStatus.healthy:
            await self.services.health.set_status(
                self.admin, plant.id, status, reason="test", source=StatusSource.admin
            )
        return plant.id

    async def add_photo(
        self,
        plant_id: PlantId,
        seed: int = 0,
        view: ViewType = ViewType.whole_plant,
        days_ago: int = 0,
    ) -> AttachmentId:
        original = self.clock.now()
        self.clock.set(original - timedelta(days=days_ago))
        try:
            att = await self.services.photos.add(
                self.admin,
                plant_id,
                photo_bytes(seed),
                source=PhotoSource.timeline,
                operation_id=f"photo-{plant_id}-{seed}-{days_ago}",
                view_type=view,
            )
        finally:
            self.clock.set(original)
        return att.id

    async def water(
        self, plant_id: PlantId, days_ago: int = 1, kind: CareKind = CareKind.water
    ) -> None:
        original = self.clock.now()
        at = original - timedelta(days=days_ago)
        self.clock.set(at + timedelta(minutes=1))
        try:
            await self.services.care.log_care(
                self.admin, plant_id, CareInput(kind=kind, happened_at=at)
            )
        finally:
            self.clock.set(original)

    async def clear_location(self) -> None:
        await self.services.household.clear_location(self.admin)
        await self.light.arrange.clear_location()


class RenderArrange:
    """The RenderArrange of tests/contracts/render.py over the real service's neighbours."""

    def __init__(self, world: World) -> None:
        self.w = world
        self._room: Room | None = None
        self._count = 0

    async def _default_room(self) -> Room:
        if self._room is None:
            self._room = await self.w.new_room(0.0, (("C", 1.0, 1.2),), name="Arrange room")
        return self._room

    async def plant(self, nickname: str, with_photo: bool = False) -> PlantId:
        room = await self._default_room()
        self._count += 1
        pid = await self.w.new_plant(room, nickname, 0.5 + 0.3 * self._count, 1.0)
        if with_photo:
            await self.w.add_photo(pid, self._count)
        return pid

    async def rename(self, plant_id: PlantId, nickname: str) -> None:
        await self.w.services.inventory.update_facts(
            self.w.admin, plant_id, PlantFactsUpdate(nickname=nickname)
        )

    async def room(
        self, rotation_deg: float = 0.0, windows: tuple[tuple[str, float, float], ...] = ()
    ) -> RoomId:
        self._count += 1
        room = await self.w.new_room(rotation_deg, windows, name=f"Room {self._count}")
        return room.id

    async def clear_location(self) -> None:
        await self.w.clear_location()

    async def sample(self) -> Sample:
        pid = await self.plant("Fern", with_photo=True)
        rid = await self.room(30.0, (("C", 1.0, 1.2),))
        return Sample(plant_id=pid, room_id=rid)


@pytest.fixture
async def world(
    manual_clock: ManualClock, migrated_db: Settings, fake_services: FakeWorld
) -> AsyncIterator[World]:
    db = Database(migrated_db)
    light = FakeLight(manual_clock)
    art = FakeArtLibrary(manual_clock, migrated_db.data_dir)
    services = fake_services.services
    ports = Ports(
        household=lambda: services.household,
        users=lambda: services.users,
        inventory=lambda: services.inventory,
        photos=lambda: services.photos,
        care=lambda: services.care,
        health=lambda: services.health,
        engine=lambda: fake_services.engine,
        light=lambda: light,
        species=lambda: cast(SpeciesKnowledge, fake_services.profiles),
        advisor=lambda: fake_services.advisor,
        art=lambda: art,
    )
    render = RenderService(db=db, clock=manual_clock, data_dir=migrated_db.data_dir, ports=ports)
    draws: list[int] = []
    real = render.rasterise

    def counting(spec, sources):  # type: ignore[no-untyped-def]
        draws.append(1)
        return real(spec, sources)

    render.rasterise = counting
    admin = await fake_services.admin()
    ids = await load_household(services.bundle, admin, species=fake_services.profiles)
    await light.arrange.set_location(
        LOCATION.latitude, LOCATION.longitude, LOCATION.elevation_m, LOCATION.time_zone
    )
    await light.arrange.weather_ready()
    w = World(manual_clock, fake_services, light, art, render, admin, ids, draws)
    for room in await services.inventory.rooms():
        await w.mirror_room(room)
    for plant in await services.inventory.plants():
        await w.mirror_plant(plant.id)
    try:
        yield w
    finally:
        await db.close()

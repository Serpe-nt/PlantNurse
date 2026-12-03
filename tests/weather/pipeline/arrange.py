"""The Light conformance arrange hooks for the real implementation (light-weather.md, Conformance).

Rooms and plants are made through the Inventory fake and the archive and measured days through T20's
service with its Open-Meteo stand-in. `monthly_dli` scripts a plant's profile exactly (the suite's
band checks need exact numbers): once the archive is ready it is written as the plant's stored profile
for its current geometry key, the row the pipeline would have built, so every read goes through the
real verdict code. A plant without `monthly_dli` gets the computed profile.

Events: `change_room` and `move` deliver the Inventory events to the pipeline's subscribers, because the
suite asserts that a changed room is recomputed. `room` and `plant` do not: the suite expects the
first `request_heatmap` of a fresh room to return True, and a room-created subscriber would already
have queued the job (see the report, Deviations).
"""

from __future__ import annotations

from collections.abc import Sequence

from plantnurse.domain.enums import RoomKind
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.light_weather import RoomFrame, WindowFrame
from tests.weather.pipeline.support import Lab


class LightWorldArrange:
    """Implements `tests.contracts.light_weather.LightArrange`."""

    def __init__(self, lab: Lab) -> None:
        self.lab = lab
        self.scripted: dict[PlantId, list[float]] = {}

    async def set_location(
        self, latitude: float, longitude: float, elevation_m: float, time_zone: str
    ) -> None:
        await self.lab.location(latitude, longitude, elevation_m, time_zone)

    async def clear_location(self) -> None:
        await self.lab.clear_location()

    async def room(
        self, room: RoomFrame, windows: Sequence[WindowFrame], *, kind: RoomKind = RoomKind.indoor
    ) -> RoomId:
        return (await self.lab.room(room, windows, kind=kind, deliver=False)).id

    async def plant(
        self,
        room_id: RoomId,
        x_m: float | None,
        y_m: float | None,
        canopy_height_m: float,
        canopy_width_m: float = 0.3,
        *,
        monthly_dli: Sequence[float] | None = None,
    ) -> PlantId:
        plant = await self.lab.plant(
            room_id, x_m, y_m, canopy_height_m, canopy_width_m, deliver=False
        )
        if monthly_dli is not None:
            self.scripted[plant.id] = list(monthly_dli)
        return plant.id

    async def move(self, plant_id: PlantId, x_m: float, y_m: float, canopy_height_m: float) -> None:
        await self.lab.move(plant_id, x_m, y_m, canopy_height_m)

    async def change_room(
        self, room_id: RoomId, room: RoomFrame, windows: Sequence[WindowFrame]
    ) -> None:
        await self.lab.change_room(room_id, room, windows)

    async def weather_ready(self) -> None:
        await self.lab.weather_ready()
        for plant_id, values in self.scripted.items():
            await self.lab.script_profile(plant_id, values)
        self.scripted.clear()  # plants at one spot share a key: the newest script is the one used

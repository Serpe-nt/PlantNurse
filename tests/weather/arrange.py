"""The conformance arrange hooks for the real Weather: recorded replies and the fakes of the other
packages, never SQL against another package's tables (the foreign-key row of a location excepted,
see World.set_location)."""

from __future__ import annotations

from collections.abc import Sequence

from plantnurse.domain.ids import PlantId
from plantnurse.domain.light_weather import GeocodeCandidate, WeatherHour
from plantnurse.weather import store
from tests.weather.conftest import World


class WeatherWorldArrange:
    """Implements `tests.contracts.light_weather.WeatherArrange`."""

    def __init__(self, world: World) -> None:
        self.w = world

    async def set_location(
        self, latitude: float, longitude: float, elevation_m: float, time_zone: str
    ) -> None:
        await self.w.set_location(latitude, longitude, elevation_m, time_zone)

    async def clear_location(self) -> None:
        await self.w.clear_location()

    def geocoder(self, candidates: Sequence[GeocodeCandidate] | None) -> None:
        self.w.om.geocode = None if candidates is None else list(candidates)

    async def hours(self, hours: Sequence[WeatherHour]) -> None:
        await self.w.serve(hours)

    async def archive_ready(self) -> None:
        await self.w.service.archive_job()
        location = await self.w.services.household.location()
        assert location is not None
        async with self.w.db.session() as session:
            assert len(await store.archive_years_held(session, location.id)) == 3

    async def outdoor_plant(self, *, rain_exposed: bool = False) -> PlantId:
        return (await self.w.outdoor_plant(rain_exposed=rain_exposed)).id

    async def indoor_plant(self) -> PlantId:
        return (await self.w.indoor_plant()).id

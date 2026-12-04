"""Helpers of the screen API tests (T33): the web app on the whole set of fakes.

web.build() of tests/web/conftest.py wires only the services, engine and care advisor. The screens also
read Care, Health, the decision store, the nudge store, the species profiles, Light and Weather, so
build_screen_app wires those too, on the same clock. FakeLight keeps its own rooms and plants, numbered
on its own; mirror_into_light gives it the inventory's indoor rooms and placed plants under the
inventory's IDs, so one ID means the same thing in both."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

import httpx

from plantnurse.app import App, build_app
from plantnurse.clock import local_to_utc
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.ai import SpeciesKnowledge
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import DecisionStore, Engine
from plantnurse.domain.enums import TaskKind, TaskOrigin
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.light_weather import Light, RoomFrame, Weather, WeatherHour, WindowFrame
from plantnurse.domain.nudges import NudgeStore
from plantnurse.domain.services import (
    Care,
    Health,
    Household,
    Inventory,
    NewOccurrence,
    Photos,
    Tasks,
    Users,
)
from tests.fakes.household import ADMIN_TELEGRAM_ID, HELPER_TELEGRAM_ID, HouseholdIds
from tests.fakes.light_weather import FakeLight, FakeWeather
from tests.fakes.plugin_core import FakeWorld
from tests.web.conftest import Web

Json = dict[str, Any]
COMPUTE_CALLS = ("compute_light", "compute_yesterday", "process_heatmap_queue", "evaluate_spot")


def build_screen_app(web: Web, light: FakeLight, weather: FakeWeather) -> App:
    world = web.world
    services = world.services
    app = build_app(
        web.settings(),
        web.clock,
        None,
        None,
        packages=["plantnurse.web"],
        overrides={
            Users: services.users,
            Household: services.household,
            Inventory: services.inventory,
            Tasks: services.tasks,
            Photos: services.photos,
            Care: services.care,
            Health: services.health,
            Engine: world.engine,
            DecisionStore: world.engine.decisions,
            NudgeStore: world.nudges,
            CareAdvisor: world.advisor,
            SpeciesKnowledge: world.profiles,
            Light: light,
            Weather: weather,
        },
    )
    web.apps.append(app)
    return app


async def mirror_into_light(light: FakeLight, inventory: Inventory) -> None:
    """The inventory's rooms and placed plants in FakeLight, under the inventory's own IDs."""
    for room in await inventory.rooms():
        frame = RoomFrame(
            width_m=room.width_m,
            depth_m=room.depth_m,
            height_m=room.height_m,
            rotation_deg=room.rotation_deg,
        )
        windows = [
            (
                w.id,
                WindowFrame(
                    wall=w.wall,
                    offset_m=w.offset_m,
                    width_m=w.width_m,
                    height_m=w.height_m,
                    sill_m=w.sill_m,
                    reveal_depth_m=w.reveal_depth_m,
                ),
            )
            for w in room.windows
        ]
        made = await light.arrange.room(frame, [f for _, f in windows], kind=room.kind)
        placed = [p for p in await inventory.plants(room_id=room.id) if p.placement is not None]
        for plant in placed:
            spot = plant.placement
            assert spot is not None and spot.x_m is not None and spot.y_m is not None
            new = await light.arrange.plant(
                made, spot.x_m, spot.y_m, spot.canopy_height_m, spot.canopy_width_m or 0.3
            )
            light._plants[plant.id] = light._plants.pop(
                new
            )  # shortcut: FakeLight has no pinned IDs
        light._rooms[room.id] = light._rooms.pop(made)
        light._rooms[room.id].windows = windows
        for plant in placed:
            light._plants[plant.id].room_id = room.id


def script_months(light: FakeLight, plant_id: int, dli: tuple[float, ...]) -> None:
    """Give a plant twelve scripted monthly values (level plane, mol/m2/day)."""
    light._plants[PlantId(plant_id)].monthly = dli


def weather_day(weather: FakeWeather, day: date, *, zone: str = "Europe/Berlin") -> None:
    """Twenty-four measured hours for a household-local day, so Weather.summary answers."""
    start = local_to_utc(day, datetime.min.time(), ZoneInfo(zone))
    fetched = start + timedelta(days=1)
    weather.store(
        [
            WeatherHour(
                hour_end=start + timedelta(hours=i + 1),
                is_forecast=False,
                fetched_at=fetched,
                temperature_c=4.0 + (i % 12),
                relative_humidity=70.0,
                precipitation_mm=0.0,
                cloud_cover=20.0,
                wind_speed_ms=2.0,
                wind_gusts_ms=4.0,
                snow_depth_m=0.0,
                direct_radiation=100.0,
                direct_normal_irradiance=200.0,
                diffuse_radiation=50.0,
                shortwave_radiation=150.0,
            )
            for i in range(24)
        ]
    )


def assert_no_credentials(body: object) -> None:
    """No key or string value of a response is a URL or carries initData, a hash or a token."""
    found = json.dumps(body).lower()
    for needle in ("http://", "https://", "initdata", "hash=", "tma ", "token", "signature"):
        assert needle not in found, needle
    keys: set[str] = set()

    def collect(node: object) -> None:
        if isinstance(node, dict):
            keys.update(str(k) for k in node)
            for child in node.values():
                collect(child)
        elif isinstance(node, list):
            for child in node:
                collect(child)

    collect(body)
    assert not {k for k in keys if k in ("url", "href", "src") or k.endswith("_url")}


async def make_task(
    screens: Screens,
    key: str,
    kind: TaskKind,
    due_on: date | None = None,
    *,
    origin: TaskOrigin = TaskOrigin.decision,
    payload: dict[str, Any] | None = None,
) -> OccurrenceId:
    """An open task for a canonical plant, with the window the engine gives it."""
    plant_id = PlantId(screens.ids[key])
    due = due_on or screens.web.clock.now().date()
    window = await screens.world.engine.window_for(kind, origin, plant_id, due)
    made = await screens.world.services.tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=plant_id,
            kind=kind,
            origin=origin,
            due_on=due,
            earliest_on=window.earliest_on,
            latest_on=window.latest_on,
            idempotency_key=f"web-test:{key}:{kind.value}:{due.isoformat()}:{origin.value}",
            payload=payload,
        ),
    )
    return made.id


def computed_since(light: FakeLight, mark: int) -> list[str]:
    """Light calls that compute (jobs, daily values, spot evaluation) made since len(light.calls) was mark."""
    return [name for name, _ in light.calls[mark:] if name in COMPUTE_CALLS]


class ScreenApi:
    """The screen endpoints over the ASGI client, signed in as one member."""

    def __init__(self, web: Web, http: httpx.AsyncClient, telegram_id: int, tick: bool) -> None:
        self.web = web
        self.http = http
        self.telegram_id = telegram_id
        self.tick = tick

    def _prepare(self) -> dict[str, str]:
        if self.tick:
            self.web.clock.advance(timedelta(seconds=3))  # stays under the per-member rate limits
        return self.web.auth(self.telegram_id)

    async def get(self, path: str) -> httpx.Response:
        return await self.http.get(path, headers=self._prepare())

    async def post(self, path: str, body: Json | None = None) -> httpx.Response:
        return await self.http.post(path, json=body, headers=self._prepare())

    async def put(self, path: str, body: Json) -> httpx.Response:
        return await self.http.put(path, json=body, headers=self._prepare())

    async def delete(self, path: str) -> httpx.Response:
        return await self.http.delete(path, headers=self._prepare())

    async def ok(self, response: httpx.Response) -> Json:
        assert response.status_code == 200, response.text
        body: Json = response.json()
        return body


@dataclass
class Screens:
    web: Web
    world: FakeWorld
    ids: HouseholdIds
    light: FakeLight
    weather: FakeWeather
    app: App

    @asynccontextmanager
    async def session(
        self, who: Literal["admin", "helper"] | int = "admin", *, tick: bool = True
    ) -> AsyncIterator[ScreenApi]:
        """Signed in as the admin (Alex), the helper (Anna) or any Telegram user ID."""
        telegram_id = {"admin": ADMIN_TELEGRAM_ID, "helper": HELPER_TELEGRAM_ID}.get(str(who), who)
        assert isinstance(telegram_id, int)
        async with self.web.client(self.app) as http:
            yield ScreenApi(self.web, http, telegram_id, tick)


async def make_screens(web: Web, world: FakeWorld, ids: HouseholdIds) -> Screens:
    weather = FakeWeather(web.clock)
    light = FakeLight(web.clock, weather)
    await weather.arrange.set_location(52.52, 13.41, 34.0, "Europe/Berlin")
    await light.arrange.weather_ready()
    await mirror_into_light(light, world.services.inventory)
    return Screens(web, world, ids, light, weather, build_screen_app(web, light, weather))

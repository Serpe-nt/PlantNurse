"""Helpers of the room, placement and outdoor API tests: JSON in the shape of web-api.md 10.7-10.10."""

from __future__ import annotations

from copy import deepcopy
from datetime import timedelta
from typing import Any

import httpx

from tests.web.conftest import HELPER_TELEGRAM_ID, Web

Json = dict[str, Any]

WINDOW_KEYS = (
    "window_id",
    "wall",
    "offset_m",
    "width_m",
    "height_m",
    "sill_m",
    "reveal_depth_m",
    "glazing",
    "glazed_fraction",
    "opens_for_airing",
    "overhang_depth_m",
    "overhang_height_m",
)
OUTDOOR_KEYS = (
    "slab_above",
    "slab_height_m",
    "slab_depth_m",
    "railing",
    "railing_height_m",
    "railing_distance_m",
)
ROOM_KEYS = ("name", "kind", "width_m", "depth_m", "height_m", "rotation_deg", "wall_reflectance")


def window_in(window: Json, **changes: Any) -> Json:
    """A WindowIn from a WindowOut: the preset when the window shows one, else its elevations."""
    body = {key: window[key] for key in WINDOW_KEYS}
    obstruction = window["obstruction"]
    body["obstruction"] = (
        {"preset": obstruction["preset"]}
        if obstruction["preset"] is not None
        else {"elevations": obstruction["elevations"]}
    )
    body.update(changes)
    return body


def new_window(wall: str = "A", **changes: Any) -> Json:
    """A new window of the contract's defaults on a wall."""
    body: Json = {
        "window_id": None,
        "wall": wall,
        "offset_m": 0.5,
        "width_m": 1.0,
        "height_m": 1.2,
        "sill_m": 0.9,
    }
    body.update(changes)
    return body


def save_in(room: Json, windows: list[Json] | None = None, **changes: Any) -> Json:
    """A RoomSaveIn that saves a RoomOut unchanged, except for the given room fields and windows."""
    geometry: Json = {key: room[key] for key in ROOM_KEYS}
    if room["kind"] == "outdoor":
        geometry.update({key: room[key] for key in OUTDOOR_KEYS})
    geometry["windows"] = (
        [window_in(w) for w in room["windows"]] if windows is None else deepcopy(windows)
    )
    geometry.update(changes)
    return {"expected_revision": room["revision"], "room": geometry}


def placement_in(
    plant_id: int, x_m: float, y_m: float, preset: str | None = "floor", **more: Any
) -> Json:
    """A PlacementIn; preset None leaves height_preset out, which keeps the plant's height."""
    height = {} if preset is None else {"height_preset": preset}
    return {"plant_id": plant_id, "x_m": x_m, "y_m": y_m, **height, **more}


def spot_in(spot: Json, **changes: Any) -> Json:
    """An OutdoorSpotIn that saves an OutdoorSpotOut unchanged, except for the given fields."""
    body: Json = {
        "expected_room_revision": spot["room_revision"],
        "facing_deg": spot["facing_deg"],
        "distance_m": spot["distance_m"],
        "canopy_height_m": spot["canopy_height_m"],
        **{key: spot[key] for key in OUTDOOR_KEYS},
    }
    body.update(changes)
    return body


class Api:
    """The Mini App's room endpoints over the ASGI client, signed in as the admin or a helper."""

    def __init__(self, web: Web, http: httpx.AsyncClient, headers: dict[str, str]) -> None:
        self.web = web
        self.http = http
        self.headers = headers

    def _tick(self) -> None:
        self.web.clock.advance(timedelta(seconds=3))  # stays under the per-member rate limits

    async def get(self, path: str) -> httpx.Response:
        self._tick()
        return await self.http.get(path, headers=self.headers)

    async def put(self, path: str, body: Json) -> httpx.Response:
        self._tick()
        return await self.http.put(path, json=body, headers=self.headers)

    async def room(self, room_id: int) -> Json:
        response = await self.get(f"/api/rooms/{room_id}")
        assert response.status_code == 200, response.text
        found: Json = response.json()
        return found

    async def spot(self, plant_id: int) -> Json:
        response = await self.get(f"/api/plants/{plant_id}/outdoor")
        assert response.status_code == 200, response.text
        found: Json = response.json()
        return found


def admin_api(web: Web, http: httpx.AsyncClient) -> Api:
    return Api(web, http, web.auth())


def helper_api(web: Web, http: httpx.AsyncClient) -> Api:
    return Api(web, http, web.auth(HELPER_TELEGRAM_ID))

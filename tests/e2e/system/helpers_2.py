"""Helpers of the second half of the system scenarios (N, O, Q, R, X, Y, Z): T53a2.

Built on T42's harness (tests/e2e/harness.py, read-only). Fixtures that other modules import from here:
`traffic_hash` is the run-to-run comparison of the recorded Telegram traffic (see test_first_integration.py).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import html
import io
import json
import re
from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from PIL import Image

from plantnurse.domain.bot_framework import BotDrain
from plantnurse.domain.enums import GrowingMedium, HeightPreset, PotSize
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.services import NewPlant, PlacementInput
from tests.e2e.harness import Harness
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import species_output

HarnessFactory = Callable[..., AbstractAsyncContextManager[Harness]]
FIXTURES_2 = Path(__file__).parent / "fixtures_2"


def traffic_hash(h: Harness) -> str:
    """A hash of every recorded Telegram call (method, chat, text), for the identical-traffic check."""
    return hashlib.sha256(json.dumps(h.traffic()).encode()).hexdigest()


def script_species(h: Harness, **kwargs: object) -> None:
    """Every species profile the AI is asked for comes back as this one (default light class and tolerance)."""
    h.ai.script("species_profile", ok(species_output(**kwargs)), repeat=True)  # type: ignore[arg-type]


async def add_plant(
    h: Harness,
    nickname: str,
    room_key: str,
    x_m: float,
    y_m: float,
    preset: HeightPreset = HeightPreset.table,
    *,
    medium: GrowingMedium = GrowingMedium.soil,
    since: datetime | None = None,
) -> PlantId:
    """A plant through the real inventory service, placed in a room of the household. With since, the plant
    is created and placed as of that moment (the clock is put there and back), so its light can be computed
    for the days before today."""
    admin = await h.admin_actor()
    room = RoomId(h.ids[room_key])
    now = h.clock.now()
    if since is not None:
        h.clock.set(since)
    try:
        plant = await h.services.inventory.create_plant(
            admin, NewPlant(room_id=room, nickname=nickname, medium=medium, pot_size=PotSize.medium)
        )
        await h.services.inventory.place(
            admin, plant.id, PlacementInput(room_id=room, x_m=x_m, y_m=y_m, height_preset=preset)
        )
    finally:
        h.clock.set(now)
    return plant.id


def serve_forecast(h: Harness, name: str) -> None:
    """Serve a forecast file of fixtures_2/ in place of the harness's December one. Call before the first sync."""
    h.weather._forecast = json.loads((FIXTURES_2 / name).read_text())


EXIF_GPS_IFD = 0x8825


def big_jpeg(width: int = 3200, height: int = 2400, *, gps: bool = True, seed: int = 0) -> bytes:
    """A deterministic photograph-sized JPEG (a colour gradient), with EXIF GPS when asked."""
    image = Image.linear_gradient("L").resize((width, height)).convert("RGB")
    image = Image.blend(
        image, Image.new("RGB", (width, height), (40 + seed * 37 % 200, 120, 60)), 0.5
    )
    exif = Image.Exif()
    if gps:
        ifd = exif.get_ifd(EXIF_GPS_IFD)
        ifd[1], ifd[2], ifd[3], ifd[4] = "N", (52.0, 31.0, 12.0), "E", (13.0, 24.0, 18.0)
        exif[EXIF_GPS_IFD] = ifd
    out = io.BytesIO()
    image.save(out, format="JPEG", exif=exif, quality=85)
    return out.getvalue()


def has_gps(data: bytes) -> bool:
    """Whether the image bytes carry an EXIF GPS block."""
    return bool(Image.open(io.BytesIO(data)).getexif().get_ifd(EXIF_GPS_IFD))


def long_edge(data: bytes) -> int:
    return max(Image.open(io.BytesIO(data)).size)


def request_images(body: Mapping[str, Any]) -> list[bytes]:
    """The bytes of every base64 image in a recorded Claude request body, in order."""
    found: list[bytes] = []

    def walk(node: Any) -> None:
        if isinstance(node, Mapping):
            if node.get("type") == "image" and isinstance(node.get("source"), Mapping):
                source = node["source"]
                if source.get("type") == "base64":
                    found.append(base64.b64decode(source["data"]))
            for value in node.values():
                walk(value)
        elif isinstance(node, list | tuple):
            for value in node:
                walk(value)

    walk(body)
    return found


async def crash_restart(h: Harness) -> None:
    """Harness.restart(crash=True) for a crash with events still in the outbox. The new process replays the
    outbox while it starts, and a handler that edits a message waits for its render window, which on the
    manual clock only ends when the clock moves: so the clock moves a second at a time (and the bot is drained)
    until the restart is through. Settle does the draining for every other wait; restart cannot."""
    restart = asyncio.ensure_future(h.restart(crash=True))
    for _ in range(120):
        done, _pending = await asyncio.wait({restart}, timeout=0.05)
        if done:
            break
        h.clock.advance(timedelta(seconds=1))
        await h.container.get(BotDrain).drain()
    await restart


def utf16(text: str) -> int:
    """Telegram's length measure: UTF-16 code units of the text as shown (tags removed, entities decoded)."""
    shown = html.unescape(re.sub(r"<[^>]+>", "", text))
    return len(shown.encode("utf-16-le")) // 2


def long_name(i: int) -> str:
    """A plant name of 38 characters (the limit is 40): a number, 32 emoji (two UTF-16 units each) and a word."""
    return f"{i:02d}" + "🌿🪴🌱🍃🌵🌸🌼🌻" * 4 + "Fern"

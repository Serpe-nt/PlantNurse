"""The arrange hooks the ArtLibrary conformance suite needs, for the real service.

Everything the service reads from other packages (the household's art switch, the inventory's
plants) comes from the services fake; the hooks drive it synchronously because the suite's arrange
protocol is synchronous and the fake's coroutines never suspend.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Coroutine
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from plantnurse.art.provider import ProviderError
from plantnurse.art.service import ArtService
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.domain.actor import SYSTEM, Actor, member_actor
from plantnurse.domain.enums import Compass8, ObstructionPreset, Role, WindowSizePreset
from plantnurse.domain.ids import ArtAssetId, MemberId, PlantId, RoomId, SpeciesKey
from plantnurse.domain.services import NewPlant, SettingsUpdate
from tests.art import images
from tests.fakes.services import FakeServices


def drive[T](coro: Coroutine[Any, Any, T]) -> T:
    """Run a fake coroutine that never suspends."""
    try:
        coro.send(None)
    except StopIteration as stop:
        return stop.value  # type: ignore[no-any-return]
    coro.close()
    raise RuntimeError("the fake awaited something that suspends")


@dataclass
class ScriptedProvider:
    """ArtProvider double. Results are consumed one per call, then "good" for ever.

    "good", "empty", "uniform", "error", "lettered" (drawn letters), "same" (identical bytes every time,
    of the requested size), "wrong_size" (twice as wide: a wrong aspect ratio, for every kind), "small"
    (right ratio, half the size: too small) and "large" (right ratio within 1 %, a little more than
    twice the size, identical bytes every time: accepted, resized to a PNG of the requested size).
    """

    queue: list[str] = field(default_factory=list)
    calls: int = 0
    prompts: list[str] = field(default_factory=list)
    references: list[bytes | None] = field(default_factory=list)

    async def generate(
        self, prompt: str, size: tuple[int, int], reference: bytes | None = None
    ) -> bytes:
        self.calls += 1
        self.prompts.append(prompt)
        self.references.append(reference)
        result = self.queue.pop(0) if self.queue else "good"
        if result == "error":
            raise ProviderError("scripted failure")
        if result == "empty":
            return b""
        if result == "wrong_size":
            return images.good((size[0] * 2, size[1]), str(self.calls))
        if result == "small":
            return images.good((size[0] // 2, size[1] // 2), str(self.calls))
        if result == "large":
            return images.good((size[0] * 2 + 4, size[1] * 2), "large")
        if result == "uniform":
            return images.uniform(size)
        if result == "lettered":
            return images.lettered(size)
        if result == "same":
            return images.good(size, "same")
        return images.good(size, f"{self.calls}|{prompt}")


class ArtWorldArrange:
    """ArtArrange (tests/contracts/art.py) over the real service."""

    def __init__(self, world: ArtWorld) -> None:
        self._w = world
        self._room: RoomId | None = None
        self._style = 1

    def actor(self, name: str) -> Actor:
        return {"admin": self._w.admin, "helper": self._w.helper, "system": SYSTEM}[name]

    def art_on(self, on: bool = True) -> None:
        drive(self._w.services.household.update_settings(self._w.admin, SettingsUpdate(art_on=on)))

    def meta_key(self, on: bool = True) -> None:
        self._w.key_on = on

    def cap(self, n: int) -> None:
        self._w.service.cap = n

    def running(self, on: bool = True) -> None:
        self._w.service._busy = on

    def script_provider(self, *results: str) -> None:
        self._w.provider.queue.extend(results)

    def provider_calls(self) -> int:
        return self._w.provider.calls

    def add_plant(self, species_key: str | None) -> PlantId:
        inventory = self._w.services.inventory
        if self._room is None:
            room = drive(
                inventory.quick_room(
                    self._w.admin,
                    "Living room",
                    Compass8.s,
                    window=WindowSizePreset.medium,
                    obstruction=ObstructionPreset.open_sky,
                )
            )
            self._room = room.id
        key = SpeciesKey(species_key) if species_key is not None else None
        return drive(
            inventory.create_plant(self._w.admin, NewPlant(room_id=self._room, species_key=key))
        ).id

    def archive_plant(self, plant_id: PlantId) -> None:
        drive(self._w.services.inventory.archive(self._w.admin, plant_id))

    def bump_style(self) -> None:
        self._style += 1
        self._w.service.style_version = f"house-{self._style}"

    def delete_file(self, asset_id: ArtAssetId) -> None:
        row = self._sql("SELECT path FROM art_assets WHERE id = ?", asset_id)
        assert row and row[0][0] is not None
        (self._w.settings.data_dir / row[0][0]).unlink()

    def events(self, event_type: str) -> tuple[dict[str, Any], ...]:
        rows = self._sql("SELECT payload FROM outbox WHERE event_type = ? ORDER BY id", event_type)
        return tuple(json.loads(r[0]) for r in rows)

    def art_dir(self) -> Path:
        return self._w.settings.art_dir.resolve()

    def _sql(self, query: str, *args: Any) -> list[tuple[Any, ...]]:
        """A read of the test database; the art tables and the outbox only."""
        con = sqlite3.connect(self._w.settings.db_path)
        try:
            return con.execute(query, args).fetchall()
        finally:
            con.close()


@dataclass
class ArtWorld:
    clock: ManualClock
    settings: Settings
    services: FakeServices
    service: ArtService
    provider: ScriptedProvider
    admin: Actor
    helper: Actor = field(default_factory=lambda: member_actor(MemberId(2), Role.helper))
    key_on: bool = True
    arrange: ArtWorldArrange = field(init=False)

    def __post_init__(self) -> None:
        self.arrange = ArtWorldArrange(self)

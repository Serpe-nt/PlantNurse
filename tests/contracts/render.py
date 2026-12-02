"""Conformance suite for Render (render.md, "Conformance" section, points 1 to 8).

The subject's `arrange` offers, as `RenderArrange`: `plant(nickname, with_photo)`, `rename`,
`room(rotation_deg, windows)`, `clear_location()` and `sample()` (a plant and a room). A real implementation
builds the same household through the protocols of Inventory, Photos and Household.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any, Protocol

import pytest

from plantnurse.domain.enums import RenderKind
from plantnurse.domain.errors import NotFound, ValidationFailed
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.render import RENDER_SIZES, Render, RenderResult
from tests.contracts.subject import Subject


class SampleHousehold(Protocol):
    @property
    def plant_id(self) -> PlantId: ...
    @property
    def room_id(self) -> RoomId: ...


class RenderArrange(Protocol):
    async def plant(self, nickname: str, with_photo: bool = False) -> PlantId: ...
    async def rename(self, plant_id: PlantId, nickname: str) -> None: ...
    async def room(
        self, rotation_deg: float = 0.0, windows: tuple[tuple[str, float, float], ...] = ()
    ) -> RoomId: ...
    async def clear_location(self) -> None: ...
    async def sample(self) -> SampleHousehold: ...


def _arrange(subject: Subject[Any]) -> RenderArrange:
    arrange: RenderArrange = subject.arrange
    return arrange


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", data[16:24])
    return int(width), int(height)


async def _all(render: Render, sample: SampleHousehold) -> list[RenderResult]:
    return [
        await render.plant_card(sample.plant_id),
        await render.room_map(sample.room_id),
        await render.sun_chart(sample.plant_id),
        await render.health_timeline(sample.plant_id),
    ]


class RenderConformance:
    async def test_each_method_returns_a_png_of_its_size(self, subject: Subject[Render]) -> None:
        sample = await _arrange(subject).sample()
        results = await _all(subject.impl, sample)
        assert [r.kind for r in results] == [
            RenderKind.plant_card,
            RenderKind.room_map,
            RenderKind.sun_chart,
            RenderKind.health_timeline,
        ]
        for r in results:
            assert len(r.key) == 64
            assert r.key == r.key.lower()
            int(r.key, 16)
            assert r.path.is_absolute()
            assert r.path.exists()
            assert r.path.suffix == ".png"
            assert (r.width, r.height) == RENDER_SIZES[r.kind]
            assert png_size(r.path) == RENDER_SIZES[r.kind]
            assert r.path.parent.name == r.key[:2]

    async def test_a_repeat_call_is_identical(self, subject: Subject[Render]) -> None:
        sample = await _arrange(subject).sample()
        first = await _all(subject.impl, sample)
        bytes_first = [r.path.read_bytes() for r in first]
        second = await _all(subject.impl, sample)
        assert second == first
        assert [r.path.read_bytes() for r in second] == bytes_first

    async def test_a_rename_changes_the_card_key_and_keeps_the_old_file(
        self, subject: Subject[Render]
    ) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        before = await subject.impl.plant_card(plant)
        old_bytes = before.path.read_bytes()
        await arrange.rename(plant, "Fernando")
        after = await subject.impl.plant_card(plant)
        assert after.key != before.key
        assert before.path.read_bytes() == old_bytes

    async def test_a_deleted_file_is_drawn_again_with_its_file_id(
        self, subject: Subject[Render]
    ) -> None:
        sample = await _arrange(subject).sample()
        first = await subject.impl.plant_card(sample.plant_id)
        original = first.path.read_bytes()
        await subject.impl.set_file_id(first.key, "F1")
        first.path.unlink()
        again = await subject.impl.plant_card(sample.plant_id)
        assert (again.key, again.path) == (first.key, first.path)
        assert again.path.exists()
        assert again.path.read_bytes() == original
        assert again.telegram_file_id == "F1"

    async def test_file_ids_are_set_and_forgotten(self, subject: Subject[Render]) -> None:
        sample = await _arrange(subject).sample()
        first = await subject.impl.plant_card(sample.plant_id)
        assert first.telegram_file_id is None
        await subject.impl.set_file_id(first.key, "F")
        assert (await subject.impl.plant_card(sample.plant_id)).telegram_file_id == "F"
        await subject.impl.forget_file_id(first.key)
        forgotten = await subject.impl.plant_card(sample.plant_id)
        assert forgotten.telegram_file_id is None
        assert forgotten.key == first.key
        await subject.impl.set_file_id("0" * 64, "X")
        await subject.impl.forget_file_id("0" * 64)

    async def test_unknown_ids_and_bad_days(self, subject: Subject[Render]) -> None:
        sample = await _arrange(subject).sample()
        with pytest.raises(NotFound):
            await subject.impl.plant_card(PlantId(999_999))
        with pytest.raises(NotFound):
            await subject.impl.room_map(RoomId(999_999))
        with pytest.raises(NotFound):
            await subject.impl.sun_chart(PlantId(999_999))
        with pytest.raises(NotFound):
            await subject.impl.health_timeline(PlantId(999_999))
        for days in (0, 366):
            with pytest.raises(ValidationFailed):
                await subject.impl.health_timeline(sample.plant_id, days=days)

    async def test_no_location_still_renders(self, subject: Subject[Render]) -> None:
        arrange = _arrange(subject)
        sample = await arrange.sample()
        await arrange.clear_location()
        chart = await subject.impl.sun_chart(sample.plant_id)
        room = await subject.impl.room_map(sample.room_id)
        assert chart.path.exists()
        assert room.path.exists()

    def test_the_protocol_has_exactly_six_methods(self) -> None:
        methods = {n for n in vars(Render) if not n.startswith("_")}
        assert methods == {
            "plant_card",
            "room_map",
            "sun_chart",
            "health_timeline",
            "set_file_id",
            "forget_file_id",
        }
        assert not [n for n in methods if any(w in n for w in ("banner", "nudge", "care_message"))]

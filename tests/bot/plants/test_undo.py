"""Undo: the ten-minute window, the too-late notice and a second Undo (brief steps 3 and 6)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import timedelta

import pytest

from plantnurse.bot.plants.callbacks import UndoCb
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.bot_framework import CheckSoilParams, PlantParams
from plantnurse.domain.ids import PlantId
from tests.bot.plants.conftest import ADMIN, Harness, press


async def reading(h: Harness) -> tuple[PlantId, Callable[[], Awaitable[int]]]:
    plant = PlantId(h.ids["monstera"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pk", CheckSoilParams(plant_id=plant)))
    await h.tap_and_pump(ADMIN, "Moist")

    async def count() -> int:
        return len(await h.world.services.care.readings(plant))

    return plant, count


async def care(h: Harness) -> tuple[PlantId, Callable[[], Awaitable[int]]]:
    plant = PlantId(h.ids["monstera"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pl", PlantParams(plant_id=plant)))
    await h.tap_and_pump(ADMIN, "Mist")
    await h.tap_and_pump(ADMIN, "Now")

    async def count() -> int:
        return len(await h.world.services.care.entries(plant))

    return plant, count


async def growth(h: Harness) -> tuple[PlantId, Callable[[], Awaitable[int]]]:
    plant = PlantId(h.ids["monstera"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pl", PlantParams(plant_id=plant)))
    await h.tap_and_pump(ADMIN, "New growth")
    await h.tap_and_pump(ADMIN, "Now")

    async def count() -> int:
        return len(await h.world.services.health.growth(plant))

    return plant, count


Counter = Callable[[], Awaitable[int]]
Arrange = Callable[[Harness], Awaitable[tuple[PlantId, Counter]]]
KINDS = [("reading", reading), ("care", care), ("growth", growth)]


def undo_data(h: Harness) -> str:
    button = next(b for b in h.buttons(ADMIN) if "Undo" in b.text)
    assert button.callback_data is not None
    UndoCb.unpack(button.callback_data)  # a well-formed raw Undo
    return button.callback_data


@pytest.mark.parametrize(("name", "arrange"), KINDS)
async def test_a_raw_undo_after_ten_minutes_is_too_late_and_keeps_the_record(
    plants_harness: Harness, name: str, arrange: Arrange
) -> None:
    h = plants_harness
    _plant, count = await arrange(h)
    data = undo_data(h)
    assert await count() == 1
    h.clock.advance(timedelta(minutes=11))
    await press(h, ADMIN, data)
    assert "Too late to undo" in h.screen(ADMIN).text
    assert await count() == 1


@pytest.mark.parametrize(("name", "arrange"), KINDS)
async def test_a_second_undo_says_already_undone_and_changes_nothing_more(
    plants_harness: Harness, name: str, arrange: Arrange
) -> None:
    h = plants_harness
    _plant, count = await arrange(h)
    data = undo_data(h)
    await press(h, ADMIN, data)
    assert await count() == 0
    await press(h, ADMIN, data)
    assert "already undone" in h.screen(ADMIN).text
    assert await count() == 0

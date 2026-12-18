"""QA9 P05: the inventory refuses a nickname with nothing a person can see."""

from __future__ import annotations

import pytest

from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import NewPlant, PlantFactsUpdate
from tests.services.conftest import World
from tests.services.helpers import study

INVISIBLE = ("​", "​‍ ‎", "⁠﻿", "\x00\x07", " \t​")


@pytest.mark.parametrize("name", INVISIBLE)
async def test_update_facts_refuses_an_invisible_nickname(world: World, name: str) -> None:
    plant = PlantId(world.ids["monstera"])
    before = (await world.inventory.plant(plant)).nickname
    with pytest.raises(ValidationFailed) as err:
        await world.inventory.update_facts(world.admin, plant, PlantFactsUpdate(nickname=name))
    assert (err.value.field, err.value.reason) == ("nickname", "empty")
    assert (await world.inventory.plant(plant)).nickname == before


@pytest.mark.parametrize("name", INVISIBLE)
async def test_create_plant_refuses_an_invisible_nickname(world: World, name: str) -> None:
    room = await study(world)
    with pytest.raises(ValidationFailed) as err:
        await world.inventory.create_plant(world.helper, NewPlant(room_id=room.id, nickname=name))
    assert (err.value.field, err.value.reason) == ("nickname", "empty")


async def test_a_nickname_with_a_visible_character_is_still_accepted(world: World) -> None:
    plant = PlantId(world.ids["monstera"])
    updated = await world.inventory.update_facts(
        world.admin, plant, PlantFactsUpdate(nickname="​Fig")
    )
    assert "Fig" in updated.nickname

"""QA8 planner batch 3: the default nickname count ignores a non-ASCII digit in an existing nickname."""

from __future__ import annotations

from plantnurse.domain.services import NewPlant
from tests.services.conftest import World
from tests.services.helpers import study


async def test_default_nickname_survives_a_unicode_digit_nickname(world: World) -> None:
    room = await study(world)
    # superscript two, circled one, Arabic-Indic three: all pass str.isdigit; the first two break int(), the third is kept out by the ASCII rule
    for digit in (0xB2, 0x2460, 0x663):
        nickname = "Plant " + chr(digit)
        await world.inventory.create_plant(
            world.admin, NewPlant(room_id=room.id, nickname=nickname)
        )
    made = await world.inventory.create_plant(world.admin, NewPlant(room_id=room.id))
    assert made.nickname == "Plant 10"  # the canonical household already uses "Plant 9"

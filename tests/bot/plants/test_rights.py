"""Rights: who may edit, delete and ask; crafted callbacks from a helper change nothing."""

from __future__ import annotations

from datetime import timedelta

import pytest

from plantnurse.bot.plants.callbacks import EdCb, PhCb, SoCb
from plantnurse.bot.plants.constants import NOT_ALLOWED_LINE
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.bot_framework import PagedPlantParams, PlantParams
from plantnurse.domain.enums import PhotoSource
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.services import NewPlant
from tests.bot.plants.conftest import HELPER, Harness, assert_clean, helper_actor, press
from tests.fakes.telegram import RecordedMessage, _jpeg


def edit_buttons(h: Harness) -> list[str]:
    return [b.text for b in h.buttons(HELPER) if "Edit" in b.text]


async def test_the_adder_loses_edit_after_a_day(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await h.world.services.inventory.create_plant(
        helper_actor(h), NewPlant(room_id=RoomId(h.ids["bedroom"]), nickname="Fresh")
    )
    h.session.text(HELPER, "/start")
    await h.pump()
    await press(h, HELPER, f"cgo:cc:{int(plant.id)}")
    await h.tap_and_pump(HELPER, "Not now")  # the first open asks a fact
    h.clock.advance(timedelta(hours=23))
    await press(h, HELPER, f"cgo:cc:{int(plant.id)}")
    assert edit_buttons(h)
    h.clock.advance(timedelta(hours=2))  # 25 hours after it was added
    await press(h, HELPER, f"cgo:cc:{int(plant.id)}")
    assert not edit_buttons(h)
    await press(h, HELPER, pack_screen("pe", PlantParams(plant_id=plant.id)))
    assert "Only the admin" in h.screen(HELPER).text


CRAFTED = [
    ("rename", 0),
    ("species", 0),
    ("move", 0),
    ("room", 1),
    ("rad", 0),
    ("rain", 0),
    ("archive", 0),
    ("restore", 0),
    ("purge", 0),
    ("purge1", 0),
    ("purge2", 0),
]


@pytest.mark.parametrize(("act", "ref"), CRAFTED)
async def test_a_crafted_edit_callback_from_a_helper_is_refused_with_no_change(
    plants_harness: Harness, act: str, ref: int
) -> None:
    h = plants_harness
    inventory = h.world.services.inventory
    plant = PlantId(h.ids["monstera"])  # added by the admin
    before = await inventory.plant(plant)
    h.session.text(HELPER, "/start")
    await h.pump()
    await press(h, HELPER, EdCb(plant_id=plant, act=act, ref_id=ref).pack())
    assert NOT_ALLOWED_LINE in h.screen(HELPER).text
    assert await inventory.plant(plant) == before
    await assert_clean(h, HELPER)


async def test_crafted_photo_callbacks_from_a_helper_are_refused(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    att = await h.world.services.photos.add(
        await h.world.admin(),
        plant,
        _jpeg(gps=False),
        source=PhotoSource.timeline,
        operation_id="rights-photo",
    )
    h.session.text(HELPER, "/start")
    await h.pump()
    await press(h, HELPER, pack_screen("pp", PagedPlantParams(plant_id=plant)))
    assert not any("Delete" in b.text for b in h.buttons(HELPER))
    for act in ("yes", "del"):
        await press(h, HELPER, PhCb(act=act, attachment_id=int(att.id)).pack())
        assert NOT_ALLOWED_LINE in h.screen(HELPER).text
        assert len(await h.world.services.photos.attachments(plant, limit=5)) == 1
    assert "Delete this photo" not in h.screen(HELPER).text  # no confirmation was opened
    await assert_clean(h, HELPER)


async def test_a_crafted_second_opinion_from_a_helper_asks_nothing(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    h.session.text(HELPER, "/start")
    await h.pump()
    await press(h, HELPER, SoCb(plant_id=plant).pack())
    assert NOT_ALLOWED_LINE in h.screen(HELPER).text
    assert h.ai.arrange.api_calls("rescue_plan") == 0
    sent: list[RecordedMessage] = [
        m for m in h.session.messages(HELPER) if "second opinion" in m.text
    ]
    assert sent == []
    await assert_clean(h, HELPER)

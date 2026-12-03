"""Edit, move, archive and purge (brief step 9)."""

from __future__ import annotations

from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.bot_framework import PlantParams
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import NewPlant
from tests.bot.plants.conftest import ADMIN, HELPER, Harness, assert_clean, press, say


async def open_edit(h: Harness, user: int, plant: PlantId) -> None:
    h.session.text(user, "/start")
    await h.pump()
    await press(h, user, pack_screen("pe", PlantParams(plant_id=plant)))


async def test_rename_and_species_are_typed(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    await open_edit(h, ADMIN, plant)
    await h.tap_and_pump(ADMIN, "Rename")
    await say(h, ADMIN, "Big Monty")
    inventory = h.world.services.inventory
    assert (await inventory.plant(plant)).nickname == "Big Monty"
    assert "Big Monty" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Species")
    await say(h, ADMIN, "Monstera adansonii")
    assert (await inventory.plant(plant)).species_name == "Monstera adansonii"


async def test_move_is_for_the_admin_and_dated_now(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    await open_edit(h, ADMIN, plant)
    await h.tap_and_pump(ADMIN, "Move to another room")
    await h.tap_and_pump(ADMIN, "Bedroom")
    placement = (await h.world.services.inventory.plant(plant)).placement
    assert placement is not None and placement.room_id == h.ids["bedroom"]
    assert "Bedroom" in h.screen(ADMIN).text


async def test_the_flags_toggle(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    await open_edit(h, ADMIN, plant)
    await h.tap_and_pump(ADMIN, "Near a radiator: no")
    assert (await h.world.services.inventory.plant(plant)).near_radiator is True
    assert any("Near a radiator: yes" in b.text for b in h.buttons(ADMIN))


async def test_edit_is_hidden_from_a_helper_who_did_not_add_the_plant(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    h.session.text(HELPER, "/start")
    await h.pump()
    await press(h, HELPER, f"cgo:cc:{int(plant)}")
    assert not any("Edit" in b.text for b in h.buttons(HELPER))
    await press(h, HELPER, pack_screen("pe", PlantParams(plant_id=plant)))
    assert "Only the admin" in h.screen(HELPER).text
    assert not any("Delete for good" in b.text for b in h.buttons(HELPER))


async def test_the_member_who_just_added_a_plant_can_edit_it(plants_harness: Harness) -> None:
    h = plants_harness
    from plantnurse.domain.actor import member_actor
    from plantnurse.domain.enums import Role
    from plantnurse.domain.ids import MemberId, RoomId

    anna = member_actor(MemberId(h.ids["anna"]), Role.helper)
    plant = await h.world.services.inventory.create_plant(
        anna, NewPlant(room_id=RoomId(h.ids["bedroom"]), nickname="Fresh")
    )
    h.session.text(HELPER, "/start")
    await h.pump()
    await press(h, HELPER, f"cgo:cc:{int(plant.id)}")
    await h.tap_and_pump(HELPER, "Not now")  # the first open asks a fact
    await press(h, HELPER, f"cgo:cc:{int(plant.id)}")
    await h.tap_and_pump(HELPER, "Edit")
    labels = [b.text for b in h.buttons(HELPER)]
    assert "✏️ Rename" in labels and not any("Move" in label for label in labels)
    await h.tap_and_pump(HELPER, "Rename")
    await say(h, HELPER, "Freshie")
    assert (await h.world.services.inventory.plant(plant.id)).nickname == "Freshie"


async def test_archive_and_restore(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    await open_edit(h, ADMIN, plant)
    await h.tap_and_pump(ADMIN, "Archive")
    assert (await h.world.services.inventory.plant(plant)).archived_at is not None
    await h.tap_and_pump(ADMIN, "Restore")
    assert (await h.world.services.inventory.plant(plant)).archived_at is None


async def test_purge_needs_two_confirmations_and_cancel_keeps_the_plant(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    inventory = h.world.services.inventory
    await open_edit(h, ADMIN, plant)
    await h.tap_and_pump(ADMIN, "Delete for good")
    assert "backups" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Cancel")
    await assert_clean(h)
    assert (await inventory.plant(plant)).nickname == "Monstera"
    await h.tap_and_pump(ADMIN, "Delete for good")
    await h.tap_and_pump(ADMIN, "Yes, continue")
    assert "Last check" in h.screen(ADMIN).text
    assert (await inventory.plant(plant)).nickname == "Monstera"  # still there
    await h.tap_and_pump(ADMIN, "Cancel")
    await assert_clean(h)
    await h.tap_and_pump(ADMIN, "Delete for good")
    await h.tap_and_pump(ADMIN, "Yes, continue")
    await h.tap_and_pump(ADMIN, "Delete for good")
    assert plant not in [p.id for p in await inventory.plants()]

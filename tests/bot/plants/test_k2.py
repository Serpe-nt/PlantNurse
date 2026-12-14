"""K2 leftovers: Edit without a window, the card's Not now, Cancel on typed screens of Add plant."""

from __future__ import annotations

from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.bot_framework import IntakeQuestionParams
from plantnurse.domain.enums import FactState, LazyFact
from plantnurse.domain.ids import PlantId
from tests.bot.plants.conftest import ADMIN, Harness, flow_state, press, say
from tests.bot.plants.test_add_facts import THE_CARD, new_plant, states
from tests.bot.plants.test_edit import open_edit
from tests.fakes.factories import room


async def test_edit_offers_no_spot_in_a_room_without_a_window(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    admin = await h.world.admin()
    inventory = h.world.services.inventory
    await inventory.create_room(admin, room("Cellar", windows=()))
    await open_edit(h, ADMIN, plant)
    assert any("Spot" in b.text for b in h.buttons(ADMIN))  # a room with windows keeps it
    await h.tap_and_pump(ADMIN, "Move to another room")
    await h.tap_and_pump(ADMIN, "Cellar")
    labels = [b.text for b in h.buttons(ADMIN)]
    assert "Cellar" in h.screen(ADMIN).text
    assert not any("Spot" in text for text in labels)
    assert any("Pot" in text for text in labels) and any("Height" in text for text in labels)
    assert LazyFact.spot not in await states(h, plant)  # nothing was set


async def test_not_now_on_the_first_height_screen_of_the_card_puts_off_the_whole_question(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["aloe"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(
        h, ADMIN, pack_screen("pq", IntakeQuestionParams(plant_id=plant, fact=LazyFact.height))
    )
    assert "Where does it stand" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Not now")
    assert "without the pot" not in h.screen(ADMIN).text
    assert await flow_state(h) is None
    assert (await states(h, plant))[LazyFact.height] is FactState.skipped


async def test_cancel_on_the_typed_pot_screen_keeps_saved_answers_and_captures_no_text(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await new_plant(h)
    await h.tap_and_pump(ADMIN, "South window")
    await h.tap_and_pump(ADMIN, "1 to 2 m")
    await h.tap_and_pump(ADMIN, "Left")  # the spot is saved
    await h.tap_and_pump(ADMIN, "Skip")  # the height
    await h.tap_and_pump(ADMIN, "Skip")  # its plant height question
    assert "How big is the pot" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Type the size")
    await h.tap_and_pump(ADMIN, "Cancel")
    assert any(THE_CARD in b.text for b in h.buttons(ADMIN))
    assert await flow_state(h) == "AddStates:done"
    assert (await states(h, plant))[LazyFact.spot] is FactState.answered
    before = (await h.world.services.inventory.plant(plant)).pot_diameter_cm
    await say(h, ADMIN, "18 x 16")  # not captured as a pot size
    assert (await h.world.services.inventory.plant(plant)).pot_diameter_cm == before
    assert await flow_state(h) == "AddStates:done"


async def test_finish_later_on_the_plant_height_screen_leaves_no_typing_state(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await new_plant(h)
    await h.tap_and_pump(ADMIN, "Skip")  # the spot
    await h.tap_and_pump(ADMIN, "On the floor")
    assert "without the pot" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Finish later")
    assert await flow_state(h) == "AddStates:done"
    await say(h, ADMIN, "45")
    assert (await h.world.services.inventory.plant(plant)).plant_height_cm is None
    assert len([m for m in h.session.messages(ADMIN) if m.from_bot and m.rows]) == 1

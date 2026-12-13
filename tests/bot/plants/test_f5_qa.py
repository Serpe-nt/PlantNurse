"""QA round F5: the Add plant result, partial answers, stale taps, Edit's Not now, size plausibility, archived triage, windows."""

from __future__ import annotations

from typing import Any

import pytest

from plantnurse.bot.plants.callbacks import IqCb, IqOccCb, TriCb
from plantnurse.bot.plants.sizes import parse_cm, parse_pot
from plantnurse.bot.screens.rooms import facing
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.bot_framework import TriageParams, max_callback_bytes
from plantnurse.domain.enums import (
    FactState,
    HeightPreset,
    LazyFact,
    PotSize,
    SpotDistance,
    SpotSide,
)
from plantnurse.domain.ids import PlantId
from tests.bot.plants.conftest import ADMIN, Harness, flow_state, press, say
from tests.bot.plants.test_add_facts import THE_CARD, new_plant, states
from tests.bot.plants.test_edit import open_edit


def labels(h: Harness) -> list[str]:
    return [b.text for b in h.buttons(ADMIN)]


# -- Q5: Done and Back leave Add plant ----------------------------------------------------------------
@pytest.mark.parametrize("how", ["later", "all_skipped"])
async def test_done_and_back_from_the_result_do_not_reopen_a_question(
    plants_harness: Harness, how: str
) -> None:
    h = plants_harness
    await new_plant(h)
    if how == "later":
        await h.tap_and_pump(ADMIN, "Finish later")
    else:
        for _ in range(12):
            if THE_CARD in " ".join(labels(h)):
                break
            await h.tap_and_pump(ADMIN, "Skip")
    assert any(THE_CARD in label for label in labels(h))
    await h.tap_and_pump(ADMIN, "Done")
    assert "❓" not in h.screen(ADMIN).text and "Its " not in h.screen(ADMIN).text
    assert await flow_state(h) is None
    assert "PlantNurse" in h.screen(ADMIN).text  # Home, where Add plant was opened from


async def test_back_from_the_result_goes_to_where_add_plant_was_opened_from(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    await new_plant(h)
    await h.tap_and_pump(ADMIN, "Finish later")
    await h.tap_and_pump(ADMIN, "Back")
    assert "PlantNurse" in h.screen(ADMIN).text and "❓" not in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Add plant")
    assert "Send a photo" in h.screen(ADMIN).text  # a fresh Add plant, not the old result


# -- Q6: a skip on a later screen keeps what was answered ----------------------------------------------
async def test_skip_at_the_drainage_keeps_the_typed_pot_size(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await new_plant(h, room="Bedroom")
    await h.tap_and_pump(ADMIN, "Skip")  # the spot
    await h.tap_and_pump(ADMIN, "Skip")  # the stand
    await h.tap_and_pump(ADMIN, "Skip")  # the plant's height
    await h.tap_and_pump(ADMIN, "Type the size")
    await say(h, ADMIN, "18 x 16")
    await h.tap_and_pump(ADMIN, "Skip")  # the drainage
    assert "made of" in h.screen(ADMIN).text  # only the drainage was left out
    await h.tap_and_pump(ADMIN, "I don't know")  # and the material
    now = await h.world.services.inventory.plant(plant)
    assert (now.pot_diameter_cm, now.pot_height_cm) == (18.0, 16.0)
    assert (await states(h, plant))[LazyFact.pot] is FactState.answered
    assert "grow in" in h.screen(ADMIN).text  # on to the next fact


async def test_skip_at_the_side_keeps_the_distance(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await new_plant(h, room="Bedroom")
    await h.tap_and_pump(ADMIN, "Under 1 m")
    await h.tap_and_pump(ADMIN, "Skip")
    now = await h.world.services.inventory.plant(plant)
    assert now.placement is not None and now.placement.spot_distance is SpotDistance.under_1m
    assert now.placement.spot_side is SpotSide.centre  # the middle of the window, an estimate
    assert now.placement.window_id is not None and now.placement.x_m is not None
    assert (await states(h, plant))[LazyFact.spot] is FactState.answered
    assert "Its height" in h.screen(ADMIN).text


async def test_skip_at_the_side_keeps_the_picked_window(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await new_plant(h)  # the living room has two windows
    await h.tap_and_pump(ADMIN, "East window")
    await h.tap_and_pump(ADMIN, "1 to 2 m")
    await h.tap_and_pump(ADMIN, "I don't know")
    inventory = h.world.services.inventory
    placement = (await inventory.plant(plant)).placement
    assert placement is not None and placement.spot_side is SpotSide.centre
    room = await inventory.room(placement.room_id)
    east = next(w for w in room.windows if facing(room.rotation_deg, w.wall) == "east")
    assert placement.window_id == east.id and placement.spot_distance is SpotDistance.between_1_2m


async def test_an_old_three_field_button_is_answered_with_the_stale_line(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    await new_plant(h, room="Bedroom")
    before = await states(h, PlantId(h.ids["aloe"]))
    await press(h, ADMIN, "piq:5:sp:under_1m")  # sent before the stage field existed
    assert "That button is out of date." in h.screen(ADMIN).text
    assert "How far from the window" in h.screen(ADMIN).text  # the live question is untouched
    assert await states(h, PlantId(h.ids["aloe"])) == before


# -- Q7: Edit's Not now leaves; a sub-screen skip leaves out only that screen ----------------------------
async def test_edit_not_now_on_the_stand_leaves_and_changes_nothing(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    inventory = h.world.services.inventory
    plant = PlantId(h.ids["aloe"])
    await inventory.set_height(await h.world.admin(), plant, HeightPreset.table)
    before = await inventory.plant(plant)
    await open_edit(h, ADMIN, plant)
    await h.tap_and_pump(ADMIN, "Height and size")
    await h.tap_and_pump(ADMIN, "Not now")
    assert "✏️" in h.screen(ADMIN).text and "Where does it stand" not in h.screen(ADMIN).text
    assert await flow_state(h) is None
    assert (await states(h, plant))[LazyFact.height] is FactState.answered
    assert await inventory.plant(plant) == before
    await h.tap_and_pump(ADMIN, "Height and size")
    await h.tap_and_pump(ADMIN, "Not now")  # a second time still skips nothing
    assert (await states(h, plant))[LazyFact.height] is FactState.answered
    assert await inventory.plant(plant) == before


@pytest.mark.parametrize("button", ["Spot", "Pot", "Medium"])
async def test_edit_not_now_on_spot_pot_and_medium_leaves(
    plants_harness: Harness, button: str
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["aloe"])
    before = await h.world.services.inventory.plant(plant)
    await open_edit(h, ADMIN, plant)
    await h.tap_and_pump(ADMIN, button)
    await h.tap_and_pump(ADMIN, "Not now")
    assert "✏️" in h.screen(ADMIN).text
    assert await flow_state(h) is None
    assert await h.world.services.inventory.plant(plant) == before


async def test_edit_i_dont_know_on_a_sub_screen_skips_only_that_screen(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["aloe"])
    await open_edit(h, ADMIN, plant)
    await h.tap_and_pump(ADMIN, "Pot")
    await h.tap_and_pump(ADMIN, "Large")
    await h.tap_and_pump(ADMIN, "I don't know")  # the drainage
    assert "made of" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Terracotta")
    now = await h.world.services.inventory.plant(plant)
    assert now.pot_size is PotSize.large and now.pot_material.value == "terracotta"
    assert "✏️" in h.screen(ADMIN).text


# -- Q12: late taps change nothing ----------------------------------------------------------------------
def data_of(h: Harness, label: str) -> str:
    data = h.button(ADMIN, label).callback_data
    assert data is not None
    return data


async def test_a_late_tap_on_an_earlier_question_does_not_hijack_the_loop(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await new_plant(h, room="Bedroom")
    stale = data_of(h, "Under 1 m")
    await h.tap_and_pump(ADMIN, "Under 1 m")
    await h.tap_and_pump(ADMIN, "Left")
    assert "Where does it stand" in h.screen(ADMIN).text
    await press(h, ADMIN, stale)
    text = h.screen(ADMIN).text
    assert "Already answered." in text and "Where does it stand" in text
    await h.tap_and_pump(ADMIN, "On a shelf")
    assert "without the pot" in h.screen(ADMIN).text
    placement = (await h.world.services.inventory.plant(plant)).placement
    assert placement is not None and placement.spot_distance is SpotDistance.under_1m


async def test_a_late_skip_does_not_flip_an_answered_fact(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await new_plant(h, room="Bedroom")
    stale = data_of(h, "Skip")
    await h.tap_and_pump(ADMIN, "Under 1 m")
    await h.tap_and_pump(ADMIN, "Left")
    await h.tap_and_pump(ADMIN, "On a shelf")
    await say(h, ADMIN, "40")
    await say(h, ADMIN, "30")
    assert "How big is the pot" in h.screen(ADMIN).text
    await press(h, ADMIN, stale)
    assert "Already answered." in h.screen(ADMIN).text
    assert "How big is the pot" in h.screen(ADMIN).text
    seen = await states(h, plant)
    assert seen[LazyFact.spot] is FactState.answered and LazyFact.pot not in seen


async def test_a_late_tap_on_an_earlier_screen_of_the_same_fact_is_stale(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    await new_plant(h, room="Bedroom")
    stale = data_of(h, "Under 1 m")
    await h.tap_and_pump(ADMIN, "Under 1 m")  # now on the side screen
    await press(h, ADMIN, stale)
    assert (
        "Already answered." in h.screen(ADMIN).text and "side of the window" in h.screen(ADMIN).text
    )


def test_callback_data_with_the_stage_stays_within_64_bytes() -> None:
    assert max_callback_bytes(IqCb) <= 64 and max_callback_bytes(IqOccCb) <= 64


# -- Q13: typed sizes are checked for sense --------------------------------------------------------------
def test_a_comma_with_three_digits_is_not_a_number() -> None:
    assert parse_cm("1,000", 1000.0) is None and parse_pot("1,000") is None
    assert parse_pot("1,000 x 16") is None
    assert parse_cm("1,5", 1000.0) == 1.5 and parse_pot("18,5 x 16,5") == (18.5, 16.5)


async def ask_plant_height(h: Harness) -> PlantId:
    plant = await new_plant(h, room="Bedroom")
    await h.tap_and_pump(ADMIN, "Skip")  # the spot
    await h.tap_and_pump(ADMIN, "On the floor")
    return plant


async def test_a_thousands_separator_is_refused_with_a_hint(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await ask_plant_height(h)
    await say(h, ADMIN, "1,000")
    assert (
        "without a separator" in h.screen(ADMIN).text and "without the pot" in h.screen(ADMIN).text
    )
    assert (await h.world.services.inventory.plant(plant)).plant_height_cm is None


async def test_a_plant_under_5_cm_asks_to_confirm_and_type_again_asks_again(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await ask_plant_height(h)
    await say(h, ADMIN, "1.5")
    assert "1.5 cm, is that right?" in h.screen(ADMIN).text
    assert {"Yes", "Type again"} <= set(labels(h))
    await h.tap_and_pump(ADMIN, "Type again")
    assert "without the pot" in h.screen(ADMIN).text
    await say(h, ADMIN, "1.5")
    await h.tap_and_pump(ADMIN, "Yes")
    assert "across the leaves" in h.screen(ADMIN).text
    await say(h, ADMIN, "30")
    assert (await h.world.services.inventory.plant(plant)).plant_height_cm == 1.5


async def test_typing_a_sensible_height_after_the_question_needs_no_confirmation(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    await ask_plant_height(h)
    await say(h, ADMIN, "1.5")
    await say(h, ADMIN, "60")  # a new number replaces the one in question
    assert (
        "is that right" not in h.screen(ADMIN).text and "across the leaves" in h.screen(ADMIN).text
    )


async def test_a_pot_under_4_cm_wide_asks_to_confirm(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await new_plant(h, room="Bedroom")
    for _ in range(3):
        await h.tap_and_pump(ADMIN, "Skip")  # the spot, the stand, the plant's height
    await h.tap_and_pump(ADMIN, "Type the size")
    await say(h, ADMIN, "3")
    assert "3 cm wide, is that right?" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Type again")
    await say(h, ADMIN, "18 x 16")  # sensible: no question
    assert "drainage" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Skip")
    await h.tap_and_pump(ADMIN, "Skip")
    assert (await h.world.services.inventory.plant(plant)).pot_diameter_cm == 18.0


# -- Q14: no triage for an archived plant -----------------------------------------------------------------
@pytest.mark.parametrize("act", ["start", "plant", "go", "diag"])
async def test_triage_refuses_an_archived_plant_and_calls_no_ai(
    plants_harness: Harness, act: str
) -> None:
    h = plants_harness
    plant = await new_plant(h)
    await h.tap_and_pump(ADMIN, "Finish later")
    await h.world.services.inventory.archive(await h.world.admin(), plant)
    asked: list[Any] = []
    real = h.ai.intelligence.diagnose

    async def spy(*args: Any, **kwargs: Any) -> Any:
        asked.append(args)
        return await real(*args, **kwargs)

    h.ai.intelligence.diagnose = spy  # type: ignore[method-assign]
    await press(h, ADMIN, TriCb(act=act, plant_id=plant).pack())
    assert "This plant is archived." in h.screen(ADMIN).text
    assert asked == []


# -- Q15: the window decides the spot questions ------------------------------------------------------------
async def test_a_room_without_a_window_does_not_ask_the_spot(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await new_plant(h, room="Balcony")
    assert "Its height" in h.screen(ADMIN).text
    assert (await states(h, plant))[LazyFact.spot] is FactState.unknown


async def test_a_room_with_several_windows_asks_which_one_first(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await new_plant(h)  # the living room has two windows
    assert "Which window" in h.screen(ADMIN).text
    assert {"South window", "East window"} <= set(labels(h))
    await h.tap_and_pump(ADMIN, "East window")
    assert "How far from the window" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "1 to 2 m")
    await h.tap_and_pump(ADMIN, "Left")
    inventory = h.world.services.inventory
    placement = (await inventory.plant(plant)).placement
    assert placement is not None and placement.x_m is not None and placement.y_m is not None
    room = await inventory.room(placement.room_id)
    east = next(w for w in room.windows if facing(room.rotation_deg, w.wall) == "east")
    assert placement.window_id == east.id
    assert (await states(h, plant))[LazyFact.spot] is FactState.answered


# -- Q23: one placement for the height answer -------------------------------------------------------------
async def test_the_height_answer_writes_one_placement(plants_harness: Harness) -> None:
    h = plants_harness
    inventory = h.world.services.inventory
    plant = await new_plant(h, room="Bedroom")
    await h.tap_and_pump(ADMIN, "Skip")  # the spot
    before = len(await inventory.placements(plant))
    await h.tap_and_pump(ADMIN, "On a shelf")
    await say(h, ADMIN, "45")
    await say(h, ADMIN, "30")
    assert len(await inventory.placements(plant)) == before + 1


async def test_edit_not_now_on_a_later_screen_leaves_and_saves_nothing(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    inventory = h.world.services.inventory
    plant = PlantId(h.ids["aloe"])
    before = await inventory.plant(plant)
    await open_edit(h, ADMIN, plant)
    await h.tap_and_pump(ADMIN, "Height and size")
    await h.tap_and_pump(ADMIN, "On the floor")
    await h.tap_and_pump(ADMIN, "Not now")
    assert "✏️" in h.screen(ADMIN).text and await flow_state(h) is None
    assert await inventory.plant(plant) == before
    await h.tap_and_pump(ADMIN, "Pot")
    await h.tap_and_pump(ADMIN, "Large")
    await h.tap_and_pump(ADMIN, "Not now")
    assert "✏️" in h.screen(ADMIN).text
    assert await inventory.plant(plant) == before


async def test_triage_opened_as_a_screen_refuses_an_archived_plant(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["aloe"])
    await h.world.services.inventory.archive(await h.world.admin(), plant)
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pt", TriageParams(plant_id=plant)))
    assert "This plant is archived." in h.screen(ADMIN).text
    assert not any("Skip" in label or "Looking" in label for label in labels(h))


@pytest.mark.parametrize(
    ("room", "windows"), [("Bedroom", [None]), ("Living room", ["South window", "East window"])]
)
async def test_every_distance_and_side_stores_a_position(
    plants_harness: Harness, room: str, windows: list[str | None]
) -> None:
    h = plants_harness
    inventory = h.world.services.inventory
    for window in windows:
        for distance in ("On the sill", "Under 1 m", "Over 3 m"):
            for side in ("Left", "Right"):
                plant = await new_plant(h, name=f"P {window} {distance} {side}", room=room)
                if window is not None:
                    await h.tap_and_pump(ADMIN, window)
                await h.tap_and_pump(ADMIN, distance)
                await h.tap_and_pump(ADMIN, side)
                placement = (await inventory.plant(plant)).placement
                assert placement is not None and placement.x_m is not None
                assert (await states(h, plant))[LazyFact.spot] is FactState.answered
                await h.tap_and_pump(ADMIN, "Finish later")
                await h.tap_and_pump(ADMIN, "Done")

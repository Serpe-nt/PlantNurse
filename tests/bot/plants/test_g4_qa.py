"""Final QA round G4: stale question flows, size plausibility, confirm taps, archived guards, Pl@ntNet scores."""

from __future__ import annotations

from typing import Any

import pytest
from aiogram.methods import SendMessage
from pydantic import SecretStr

from plantnurse.bot.plants.callbacks import CancelFollowCb, RescueCb, TriCb, TriReadCb, TriSymCb
from plantnurse.bot.plants.common import FlowStore
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.bot_framework import IntakeQuestionParams, PlantParams
from plantnurse.domain.enums import (
    FactState,
    LazyFact,
    ReadingLevel,
    SymptomKind,
    TaskKind,
    TaskOrigin,
    TaskState,
)
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import NewOccurrence
from tests.bot.plants.conftest import ADMIN, Harness, bridge_ai, flow_state, go, press, say
from tests.bot.plants.test_add_facts import mark, new_plant, states, switch
from tests.bot.plants.test_edit import open_edit
from tests.bot.plants.test_intake import script_identify


def labels(h: Harness) -> list[str]:
    return [b.text for b in h.buttons(ADMIN)]


async def iq(h: Harness) -> dict[str, Any]:
    return (await FlowStore(h.app.container).data(ADMIN)).get("iq") or {}


# -- B1: a question opened fresh starts its own flow ----------------------------------------------------
async def test_an_add_question_left_with_back_does_not_take_over_a_later_edit_question(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await new_plant(h, room="Bedroom")
    await h.tap_and_pump(ADMIN, "Under 1 m")
    await h.tap_and_pump(ADMIN, "Back")
    assert (await iq(h))["add"] is not None  # the walked-away flow is still stored
    await press(
        h, ADMIN, pack_screen("pe", PlantParams(plant_id=plant))
    )  # not /start: it clears flows
    await h.tap_and_pump(ADMIN, "Spot")
    assert (
        "How far from the window" in h.screen(ADMIN).text
    )  # the first screen, not the side screen
    assert "Not now" in labels(h) and "Finish later" not in labels(h)
    await h.tap_and_pump(ADMIN, "Not now")
    assert "Rename" in " ".join(labels(h)) and await flow_state(h) is None
    assert LazyFact.spot not in await states(h, plant)


async def test_an_add_question_left_with_home_does_not_take_over_the_cards_question(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await new_plant(h, room="Bedroom")
    await h.tap_and_pump(ADMIN, "Under 1 m")
    await h.tap_and_pump(ADMIN, "Home")
    await press(h, ADMIN, pack_screen("cc", PlantParams(plant_id=plant)))  # the first open asks
    assert "How far from the window" in h.screen(ADMIN).text
    assert "Finish later" not in labels(h)
    assert (await iq(h)).get("add") is None


async def test_the_next_question_of_add_plant_keeps_its_own_flow(plants_harness: Harness) -> None:
    h = plants_harness
    await new_plant(h, room="Bedroom")
    await h.tap_and_pump(ADMIN, "Under 1 m")
    assert "On which side" in h.screen(ADMIN).text and "Finish later" in labels(h)
    await h.tap_and_pump(ADMIN, "Left")
    assert "Its height" in h.screen(ADMIN).text and "Finish later" in labels(h)


# -- B2: typed heights and widths under 5 cm are confirmed -------------------------------------------------
async def test_a_typed_exact_stand_height_under_5_cm_asks_to_confirm(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await new_plant(h, room="Bedroom")
    await h.tap_and_pump(ADMIN, "Skip")  # the spot
    await h.tap_and_pump(ADMIN, "Type a height")
    await say(h, ADMIN, "1.5")
    assert "1.5 cm, is that right?" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Type again")
    assert "How tall is it, in centimetres" in h.screen(ADMIN).text
    await say(h, ADMIN, "1.5")
    await h.tap_and_pump(ADMIN, "Yes")
    assert "without the pot" in h.screen(ADMIN).text
    await say(h, ADMIN, "60")
    await say(h, ADMIN, "30")
    placement = (await h.world.services.inventory.plant(plant)).placement
    assert placement is not None and placement.canopy_height_m == pytest.approx(0.015)


async def test_a_typed_plant_width_under_5_cm_asks_to_confirm(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await new_plant(h, room="Bedroom")
    await h.tap_and_pump(ADMIN, "Skip")
    await h.tap_and_pump(ADMIN, "On the floor")
    await say(h, ADMIN, "60")
    await say(h, ADMIN, "1.5")
    assert "1.5 cm wide, is that right?" in h.screen(ADMIN).text
    assert (
        await h.world.services.inventory.plant(plant)
    ).plant_height_cm is None  # nothing kept yet
    await h.tap_and_pump(ADMIN, "Type again")
    assert "across the leaves" in h.screen(ADMIN).text
    await say(h, ADMIN, "35")
    assert "is that right" not in h.screen(ADMIN).text
    placement = (await h.world.services.inventory.plant(plant)).placement
    assert placement is not None and placement.canopy_width_m == pytest.approx(0.35)


# -- B3: a pending confirm takes only its own two buttons ---------------------------------------------------
async def test_a_stale_i_dont_know_on_the_confirm_screen_saves_nothing(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await new_plant(h, room="Bedroom")
    await h.tap_and_pump(ADMIN, "Skip")
    await h.tap_and_pump(ADMIN, "On the floor")
    stale = h.button(ADMIN, "I don't know").callback_data
    assert stale is not None
    await say(h, ADMIN, "2")
    assert "2 cm, is that right?" in h.screen(ADMIN).text
    await press(h, ADMIN, stale)
    assert "2 cm, is that right?" in h.screen(ADMIN).text and {"Yes", "Type again"} <= set(
        labels(h)
    )
    assert (await iq(h))["vals"].get("confirm") == "ph"
    assert (await h.world.services.inventory.plant(plant)).plant_height_cm is None
    await h.tap_and_pump(ADMIN, "Yes")
    assert "across the leaves" in h.screen(ADMIN).text


# -- B4: a skipped stand with a typed plant height asks only the stand when it comes back -------------------
async def test_a_height_that_comes_back_asks_only_the_stand_when_the_plant_height_is_known(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await new_plant(h, room="Bedroom")
    await h.tap_and_pump(ADMIN, "Skip")  # the spot
    await h.tap_and_pump(ADMIN, "Skip")  # the stand
    await say(h, ADMIN, "40")
    assert (await h.world.services.inventory.plant(plant)).plant_height_cm == 40.0
    assert (await states(h, plant))[LazyFact.height] is FactState.skipped
    await h.tap_and_pump(ADMIN, "Finish later")
    await open_edit(h, ADMIN, plant)
    await h.tap_and_pump(ADMIN, "Height and size")
    assert "Where does it stand" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "On the floor")  # no height question after it
    assert "Rename" in " ".join(labels(h)) and "without the pot" not in h.screen(ADMIN).text
    after = await h.world.services.inventory.plant(plant)
    assert after.plant_height_cm == 40.0
    assert (await states(h, plant))[LazyFact.height] is FactState.answered


# -- B5: Edit does not offer "I don't know" on an answered fact ----------------------------------------------
async def test_edit_does_not_offer_i_dont_know_on_the_first_screen_of_an_answered_fact(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await new_plant(h, room="Bedroom")
    await h.tap_and_pump(ADMIN, "Under 1 m")
    await h.tap_and_pump(ADMIN, "Left")
    assert (await states(h, plant))[LazyFact.spot] is FactState.answered
    await h.tap_and_pump(ADMIN, "Finish later")
    await open_edit(h, ADMIN, plant)
    await h.tap_and_pump(ADMIN, "Spot")
    assert "I don't know" not in labels(h) and "Not now" in labels(h)
    await h.tap_and_pump(ADMIN, "1 to 2 m")
    assert "I don't know" in labels(h)  # a later screen leaves just that screen out
    # a fact that is not answered still offers it
    await h.tap_and_pump(ADMIN, "Not now")
    await h.tap_and_pump(ADMIN, "Pot")
    assert "I don't know" in labels(h)


# -- the Add plant button on the Add result screen --------------------------------------------------------------
async def test_the_add_plant_button_on_the_result_screen_starts_a_new_add_plant(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    await new_plant(h, room="Bedroom")
    await h.tap_and_pump(ADMIN, "Finish later")
    assert any("Add several" in label for label in labels(h))
    await h.tap_and_pump(ADMIN, "Add plant")
    assert "Send a photo" in h.screen(ADMIN).text
    assert not any("Open plant" in label for label in labels(h))
    assert await flow_state(h) is None


# -- a task's Not now puts the whole height question off ---------------------------------------------------------
async def test_not_now_on_the_first_screen_of_a_height_task_puts_the_question_off_once(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["aloe"])
    today = h.clock.now().date()
    occ = await h.world.services.tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=plant,
            kind=TaskKind.intake_question,
            origin=TaskOrigin.intake_question,
            due_on=today,
            earliest_on=today,
            latest_on=today,
            idempotency_key="t:height",
            payload={"fact": LazyFact.height.value},
        ),
    )
    h.session.text(ADMIN, "/start")
    await h.pump()
    params = IntakeQuestionParams(plant_id=plant, fact=LazyFact.height, occurrence_id=occ.id)
    await press(h, ADMIN, pack_screen("pq", params))
    assert "Where does it stand" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Not now")
    assert "without the pot" not in h.screen(ADMIN).text and "PlantNurse" in h.screen(ADMIN).text
    assert (await states(h, plant))[LazyFact.height] is FactState.skipped
    assert (await h.world.services.tasks.get(occ.id)).state is not TaskState.open


# -- archived plants: nothing in the triage buttons or photos does anything ---------------------------------------
async def archived_plant(h: Harness) -> PlantId:
    plant = PlantId(h.ids["aloe"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await h.world.services.inventory.archive(await h.world.admin(), plant)
    return plant


async def test_a_symptom_tap_on_an_archived_plant_changes_nothing(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await archived_plant(h)
    await press(h, ADMIN, TriSymCb(plant_id=plant, symptom=next(iter(SymptomKind))).pack())
    assert "This plant is archived." in h.screen(ADMIN).text
    assert ((await FlowStore(h.app.container).data(ADMIN)).get("tri") or {}).get("symptoms") in (
        None,
        [],
    )


async def test_a_reading_tap_on_an_archived_plant_records_nothing(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await archived_plant(h)
    before = len(h.world.services.store.readings)
    await press(h, ADMIN, TriReadCb(plant_id=plant, level=ReadingLevel.wet, rev=0).pack())
    assert "This plant is archived." in h.screen(ADMIN).text
    assert len(h.world.services.store.readings) == before


async def test_a_rescue_plan_tap_on_an_archived_plant_sends_nothing(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await archived_plant(h)
    sends = len(h.calls_of(SendMessage))
    await press(h, ADMIN, RescueCb(plant_id=plant).pack())
    assert "This plant is archived." in h.screen(ADMIN).text
    assert len(h.calls_of(SendMessage)) == sends


async def test_cancelling_a_follow_up_of_an_archived_plant_does_nothing(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await archived_plant(h)  # archiving cancels the open ones: this one is made after
    today = h.clock.now().date()
    occ = await h.world.services.tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=plant,
            kind=TaskKind.follow_up,
            origin=TaskOrigin.diagnosis_follow_up,
            due_on=today,
            earliest_on=today,
            latest_on=today,
            idempotency_key="engine:follow_up:g4",
            source_ref="diagnosis:7",
        ),
    )
    await press(h, ADMIN, CancelFollowCb(plant_id=plant, diagnosis_id=7).pack())
    assert "This plant is archived." in h.screen(ADMIN).text
    assert (await h.world.services.tasks.get(occ.id)).state is TaskState.open


async def test_a_photo_in_a_triage_whose_plant_was_archived_is_not_kept(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["aloe"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, TriCb(act="start", plant_id=plant).pack())
    await press(h, ADMIN, TriCb(act="skip", plant_id=plant).pack())
    assert await flow_state(h) == "TriageStates:photo"
    await h.world.services.inventory.archive(await h.world.admin(), plant)
    before = len(h.world.services.store.attachments)
    h.session.photo(ADMIN)
    await go(h)
    assert "This plant is archived." in h.screen(ADMIN).text
    assert len(h.world.services.store.attachments) == before


# -- W1: Pl@ntNet's score is not shown as "% sure" -------------------------------------------------------------------
async def test_a_plantnet_only_pick_stores_no_confidence_and_a_claude_pick_keeps_it(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(subpackages=["plants"], plantnet_api_key=SecretStr("test-key"))
    bridge_ai(h)
    await switch(h, True)
    mark(h, ("both", "plantnet"), consulted=True)
    inventory = h.world.services.inventory
    for label, expected in (("from Pl@ntNet", None), ("Pl@ntNet agrees", 0.82)):
        script_identify(h)
        h.session.text(ADMIN, "/start")
        await h.pump()
        await h.tap_and_pump(ADMIN, "Add plant")
        h.session.photo(ADMIN)
        await go(h)
        await h.tap_and_pump(ADMIN, label)
        await h.tap_and_pump(ADMIN, "Bedroom")
        plants = await inventory.plants()
        plant = max(plants, key=lambda p: int(p.id))
        assert plant.species_confidence == expected
        await h.tap_and_pump(ADMIN, "Finish later")
        await h.tap_and_pump(ADMIN, "Open plant")
        assert ("% sure" in h.screen(ADMIN).text) is (expected is not None)
        await h.tap_and_pump(ADMIN, "Home")

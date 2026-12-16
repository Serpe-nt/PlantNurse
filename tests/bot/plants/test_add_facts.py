"""Add plant asks every fact: the walk, Skip, Finish later, typed sizes, Pl@ntNet lines and the card."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from pydantic import SecretStr

from plantnurse.bot.plants.common import FlowStore
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.bot_framework import IntakeQuestionParams, PlantParams
from plantnurse.domain.enums import (
    FactState,
    GrowingMedium,
    LazyFact,
    PotMaterial,
    PotSize,
    SpotDistance,
    SpotSide,
)
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import PlantFactsUpdate, SettingsUpdate
from tests.bot.plants.conftest import (
    ADMIN,
    HELPER,
    Harness,
    bridge_ai,
    flow_state,
    go,
    press,
    say,
)
from tests.bot.plants.test_intake import script_identify, start
from tests.fakes.factories_edges import identify_output

THE_CARD = "Add several"  # a button only the result screen has
PLANT_CARD = "Log care"  # a button only the plant card has


async def new_plant(
    h: Harness, user: int = ADMIN, name: str = "Rubber plant", room: str = "Living room"
) -> PlantId:
    """Add without a photo, up to the first fact question."""
    h.ai.arrange.unavailable()
    await start(h, user)
    await h.tap_and_pump(user, "Add without a photo")
    await say(h, user, name)
    await h.tap_and_pump(user, room)
    plants = await h.world.services.inventory.plants()
    return max((p for p in plants if p.nickname == name), key=lambda p: int(p.id)).id


async def states(h: Harness, plant: PlantId) -> dict[LazyFact, FactState]:
    return dict(await h.world.services.inventory.fact_states(plant))


async def test_every_fact_is_asked_in_order_and_the_card_opens_with_a_notice(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    inventory = h.world.services.inventory
    calls: list[tuple[str, Any]] = []
    set_height = inventory.set_height

    async def spy(*args: Any, **kwargs: Any) -> Any:
        calls.append(("set_height", kwargs.get("canopy_width_m")))
        return await set_height(*args, **kwargs)

    inventory.set_height = spy  # type: ignore[method-assign]
    plant = await new_plant(h)
    text = h.screen(ADMIN).text
    assert "Added Rubber plant" in text
    labels = [b.text for b in h.buttons(ADMIN)]
    assert {"I don't know", "Skip", "Finish later"} <= set(labels)
    assert "Which window" in text  # the living room has two windows
    await h.tap_and_pump(ADMIN, "South window")
    assert "How far from the window" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "1 to 2 m")
    await h.tap_and_pump(ADMIN, "Left")
    assert "Where does it stand" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "On a shelf")
    assert "without the pot" in h.screen(ADMIN).text
    await say(h, ADMIN, "45")
    assert "across the leaves" in h.screen(ADMIN).text
    await say(h, ADMIN, "30")
    assert "How big is the pot" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Type the size")
    await say(h, ADMIN, "abc")
    assert "like 18 x 16" in h.screen(ADMIN).text
    await say(h, ADMIN, "18 x 16")
    assert "drainage" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Yes")
    await h.tap_and_pump(ADMIN, "Terracotta")
    assert "grow in" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Potting soil")
    assert "last watered" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "About a week ago")
    assert "new to your home" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "No, it has been here")
    # the end: the card, with a notice, and not the first-open question
    screen = h.screen(ADMIN).text
    assert "✅ Added <b>Rubber plant</b>." in screen and "I will ask the rest later" not in screen
    assert "❓" not in screen and "Triage" not in screen
    assert [b.text for b in h.buttons(ADMIN)][:3] == ["🪴 Open plant", "🌱 Add several", "Done"]
    await h.tap_and_pump(ADMIN, "Open plant")
    card = h.screen(ADMIN).text
    assert "Pot: 18 × 16 cm, terracotta" in card  # noqa: RUF001
    assert "Plant: about 45 cm tall" in card and "❓" not in card
    now = await inventory.plant(plant)
    assert (now.pot_diameter_cm, now.pot_height_cm) == (18.0, 16.0)
    assert now.pot_size is not PotSize.unknown  # the services set the nearest size word
    assert (now.pot_material, now.medium) == (PotMaterial.terracotta, GrowingMedium.soil)
    assert now.plant_height_cm == 45.0
    placement = now.placement
    assert placement is not None
    assert (placement.spot_distance, placement.spot_side) == (
        SpotDistance.between_1_2m,
        SpotSide.left,
    )
    assert placement.canopy_width_m == pytest.approx(0.3)
    assert calls == [("set_height", pytest.approx(0.3))]  # one set_height, with the width
    assert set((await states(h, plant)).values()) == {FactState.answered}
    assert len(await states(h, plant)) == len(LazyFact)
    assert await flow_state(h) is None  # Open plant ended the flow


async def test_skip_and_i_dont_know_leave_facts_missing_and_finish_later_ends_the_flow(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    inventory = h.world.services.inventory
    plant = await new_plant(h)
    await h.tap_and_pump(ADMIN, "Skip")  # the spot
    assert "Where does it stand" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "I don't know")  # no stand: still the plant's own height
    assert "without the pot" in h.screen(ADMIN).text
    await say(h, ADMIN, "50")
    assert "across the leaves" not in h.screen(ADMIN).text  # a width needs a stand
    assert "How big is the pot" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Finish later")
    screen = h.screen(ADMIN).text
    assert "✅ Added <b>Rubber plant</b>." in screen and "I will ask the rest later" in screen
    assert "❓" not in screen and any(THE_CARD in b.text for b in h.buttons(ADMIN))
    seen = await states(h, plant)
    assert seen[LazyFact.spot] is FactState.skipped
    assert seen[LazyFact.height] is FactState.unknown
    assert LazyFact.pot not in seen and LazyFact.medium not in seen  # never offered
    assert (await inventory.plant(plant)).plant_height_cm == 50.0
    assert await inventory.next_missing_fact(plant) is LazyFact.spot  # asked later as a question
    assert await flow_state(h) == "AddStates:done"  # the result screen


async def test_skip_on_every_screen_still_ends_on_the_card(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await new_plant(h)
    asked: list[str] = []
    for _ in range(12):
        if any(THE_CARD in b.text for b in h.buttons(ADMIN)):
            break
        asked.append(h.screen(ADMIN).text)
        await h.tap_and_pump(ADMIN, "Skip")
    assert len(asked) == 7  # six facts; the height asks its stand and then the plant's own height
    assert (await states(h, plant))[LazyFact.new_to_home] is FactState.skipped
    assert "I will ask the rest later" in h.screen(ADMIN).text


async def test_same_as_the_last_plant_skips_the_pot_and_the_medium(plants_harness: Harness) -> None:
    h = plants_harness
    script_identify(h)
    h.session.photo(ADMIN)
    await h.pump()
    await h.tap_and_pump(ADMIN, "82%")
    await h.tap_and_pump(ADMIN, "Bedroom")
    first = max(await h.world.services.inventory.plants(), key=lambda p: int(p.id))
    await h.tap_and_pump(ADMIN, "Finish later")
    await h.tap_and_pump(ADMIN, "Add several")
    await h.world.services.inventory.update_facts(
        await h.world.admin(),
        first.id,
        PlantFactsUpdate(medium=GrowingMedium.bark, pot_size=PotSize.large),
    )
    script_identify(h)
    h.session.photo(ADMIN)
    await h.pump()
    await h.tap_and_pump(ADMIN, "82%")
    await h.tap_and_pump(ADMIN, "Same as the last plant")
    titles: list[str] = []
    for _ in range(12):
        if any(THE_CARD in b.text for b in h.buttons(ADMIN)):
            break
        titles.append(h.screen(ADMIN).text)
        await h.tap_and_pump(ADMIN, "Skip")
    joined = "\n".join(titles)
    assert "Its spot" in joined and "Its height" in joined and "Its last watering" in joined
    assert "Its pot" not in joined and "Its growing medium" not in joined
    assert "New to the home" in joined


async def test_a_helper_who_added_the_plant_may_answer(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await new_plant(h, user=HELPER, name="Fern", room="Bedroom")
    assert "How far from the window" in h.screen(HELPER).text
    await h.tap_and_pump(HELPER, "Under 1 m")
    await h.tap_and_pump(HELPER, "Right")
    assert (await states(h, plant))[LazyFact.spot] is FactState.answered
    await h.tap_and_pump(HELPER, "Finish later")
    assert any(THE_CARD in b.text for b in h.buttons(HELPER))


async def test_cancel_on_a_typing_screen_ends_the_flow_and_keeps_the_plant(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await new_plant(h)
    await h.tap_and_pump(ADMIN, "Skip")
    await h.tap_and_pump(ADMIN, "Type a height")
    assert "centimetres" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Cancel")
    assert any(THE_CARD in b.text for b in h.buttons(ADMIN))  # the result screen
    assert await flow_state(h) == "AddStates:done"  # the result screen
    assert (await states(h, plant))[LazyFact.spot] is FactState.skipped


# -- the plant size stages (lazy flow, shared with Add plant) ---------------------------------------
async def ask_height(h: Harness) -> PlantId:
    plant = PlantId(h.ids["aloe"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(
        h, ADMIN, pack_screen("pq", IntakeQuestionParams(plant_id=plant, fact=LazyFact.height))
    )
    return plant


async def test_the_width_goes_in_the_same_call_as_the_stand_and_the_height_is_a_fact_update(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    inventory = h.world.services.inventory
    plant = await ask_height(h)
    calls: list[str] = []
    set_height, update_facts = inventory.set_height, inventory.update_facts

    async def spy_set(*args: Any, **kwargs: Any) -> Any:
        calls.append(f"set_height width={kwargs.get('canopy_width_m')}")
        return await set_height(*args, **kwargs)

    async def spy_update(actor: Any, plant_id: Any, update: PlantFactsUpdate, **kw: Any) -> Any:
        calls.append(f"update_facts {sorted(update.model_fields_set)}")
        return await update_facts(actor, plant_id, update, **kw)

    inventory.set_height = spy_set  # type: ignore[method-assign]
    inventory.update_facts = spy_update  # type: ignore[method-assign]
    await h.tap_and_pump(ADMIN, "On the floor")
    assert calls == []  # nothing is applied until the sizes are collected
    await say(h, ADMIN, "1001")
    assert "from 1 to 1000" in h.screen(ADMIN).text
    await say(h, ADMIN, "80")
    await say(h, ADMIN, "0")
    assert "from 1 to 500" in h.screen(ADMIN).text
    await say(h, ADMIN, "35,5")
    assert calls == ["update_facts ['plant_height_cm']", "set_height width=0.355"]
    now = await inventory.plant(plant)
    assert now.plant_height_cm == 80.0
    assert now.placement is not None and now.placement.canopy_width_m == pytest.approx(0.355)
    assert await flow_state(h) is None


async def test_skip_leaves_a_plant_size_unset_and_the_width_is_still_asked(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await ask_height(h)
    await h.tap_and_pump(ADMIN, "On a table")
    await h.tap_and_pump(ADMIN, "I don't know")  # the plant's height
    assert "across the leaves" in h.screen(ADMIN).text
    await say(h, ADMIN, "20")
    now = await h.world.services.inventory.plant(plant)
    assert now.plant_height_cm is None
    assert now.placement is not None and now.placement.canopy_width_m == pytest.approx(0.2)


async def test_an_unknown_stand_asks_the_plant_height_and_never_the_width(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await ask_height(h)
    await h.tap_and_pump(ADMIN, "I don't know")  # the stand ("Not now" would put it all off)
    assert "without the pot" in h.screen(ADMIN).text
    await say(h, ADMIN, "70")
    assert await flow_state(h) is None  # no width question
    inventory = h.world.services.inventory
    assert (await inventory.plant(plant)).plant_height_cm == 70.0
    assert (await states(h, plant))[LazyFact.height] is FactState.unknown


async def test_a_stand_the_services_refuse_is_asked_again_with_the_sizes_kept(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await ask_height(h)
    inventory = h.world.services.inventory
    set_height = inventory.set_height
    refused: list[bool] = []

    async def refuse_once(*args: Any, **kwargs: Any) -> Any:
        if not refused:
            refused.append(True)
            raise ValidationFailed("exact_m", "out_of_range")
        return await set_height(*args, **kwargs)

    inventory.set_height = refuse_once  # type: ignore[method-assign]
    await h.tap_and_pump(ADMIN, "Type a height")
    await say(h, ADMIN, "900")  # fits the typed limit; the services say no
    await say(h, ADMIN, "60")
    await say(h, ADMIN, "40")
    text = h.screen(ADMIN).text
    assert "does not work" in text and "Where does it stand" in text
    await h.tap_and_pump(ADMIN, "On a shelf")
    # the plant's height was kept when the stand was refused, so only the stand is asked again
    assert "without the pot" not in h.screen(ADMIN).text and "❓" not in h.screen(ADMIN).text
    assert (await h.world.services.inventory.plant(plant)).plant_height_cm == 60.0


# -- the pot size screen, in the lazy flow and the edit screen ---------------------------------------
async def ask_pot(h: Harness) -> PlantId:
    plant = PlantId(h.ids["aloe"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pe", PlantParams(plant_id=plant)))
    await h.tap_and_pump(ADMIN, "Pot")  # the edit screen's Pot button
    return plant


@pytest.mark.parametrize(
    ("typed", "diameter", "height"),
    [
        ("18", 18.0, None),
        ("18 x 16", 18.0, 16.0),
        ("20 x 20 x 15", 22.6, 15.0),
        ("12,5*10", 12.5, 10.0),
    ],
)
async def test_a_typed_pot_size_goes_to_update_facts_without_a_size_word(
    plants_harness: Harness, typed: str, diameter: float, height: float | None
) -> None:
    h = plants_harness
    inventory = h.world.services.inventory
    plant = await ask_pot(h)
    sent: list[PlantFactsUpdate] = []
    update_facts = inventory.update_facts

    async def spy(actor: Any, plant_id: Any, update: PlantFactsUpdate, **kw: Any) -> Any:
        sent.append(update)
        return await update_facts(actor, plant_id, update, **kw)

    inventory.update_facts = spy  # type: ignore[method-assign]
    await h.tap_and_pump(ADMIN, "Type the size")
    await say(h, ADMIN, typed)
    assert "drainage" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "No")
    await h.tap_and_pump(ADMIN, "Plastic")
    (update,) = sent
    assert "pot_size" not in update.model_fields_set
    assert (update.pot_diameter_cm, update.pot_height_cm) == (diameter, height)
    now = await inventory.plant(plant)
    assert (now.pot_diameter_cm, now.pot_height_cm) == (diameter, height)
    assert now.pot_size is not PotSize.unknown  # the services chose the nearest word


@pytest.mark.parametrize(
    "typed", ["", "big", "0", "201", "18 x 0", "18 x 16 x 201", "1 x 2 x 3 x 4"]
)
async def test_a_pot_size_that_does_not_parse_gets_one_hint_and_stays(
    plants_harness: Harness, typed: str
) -> None:
    h = plants_harness
    plant = await ask_pot(h)
    before = await h.world.services.inventory.plant(plant)
    await h.tap_and_pump(ADMIN, "Type the size")
    await say(h, ADMIN, typed or " ")
    assert "Please type the size in cm, like 18 x 16 (width x height)." in h.screen(ADMIN).text
    assert await flow_state(h) is not None
    assert await h.world.services.inventory.plant(plant) == before


async def test_choosing_a_size_word_after_typed_centimetres_clears_them(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["aloe"])
    admin = await h.world.admin()
    inventory = h.world.services.inventory
    await inventory.update_facts(
        admin, plant, PlantFactsUpdate(pot_diameter_cm=18, pot_height_cm=16)
    )
    await ask_pot(h)
    for label in ("Large", "Yes", "Plastic"):
        await h.tap_and_pump(ADMIN, label)
    now = await inventory.plant(plant)
    assert (
        now.pot_size is PotSize.large and now.pot_diameter_cm is None and now.pot_height_cm is None
    )


# -- Pl@ntNet in identification results -------------------------------------------------------------
@pytest.fixture
async def plantnet_harness(make_harness: Callable[..., Any]) -> Harness:
    h: Harness = await make_harness(subpackages=["plants"], plantnet_api_key=SecretStr("test-key"))
    bridge_ai(h)
    return h


def mark(h: Harness, sources: tuple[str, ...], *, consulted: bool) -> None:
    real = h.ai.intelligence.identify

    async def identify(*args: Any, **kwargs: Any) -> Any:
        found = await real(*args, **kwargs)
        cands = tuple(
            c.model_copy(update={"source": s})
            for c, s in zip(found.candidates, sources, strict=True)
        )
        return found.model_copy(update={"candidates": cands, "plantnet_consulted": consulted})

    h.ai.intelligence.identify = identify  # type: ignore[method-assign]


async def switch(h: Harness, on: bool) -> None:
    await h.world.services.household.update_settings(
        await h.world.admin(), SettingsUpdate(plantnet_on=on)
    )


async def list_candidates(h: Harness) -> list[str]:
    script_identify(h)
    h.session.photo(ADMIN)
    await go(h)
    return [b.text for b in h.buttons(ADMIN) if "%" in b.text or "from Pl@ntNet" in b.text]


async def test_candidates_say_where_pl_at_ntnet_agrees_or_found_them(
    plantnet_harness: Harness,
) -> None:
    h = plantnet_harness
    await switch(h, True)
    mark(h, ("both", "plantnet"), consulted=True)
    labels = await list_candidates(h)
    assert labels[0].endswith("82% · Pl@ntNet agrees")
    assert (
        labels[1].endswith(" · from Pl@ntNet") and "%" not in labels[1]
    )  # its score is on its own scale
    assert "Pl@ntNet was asked too." in h.screen(ADMIN).text
    data = await FlowStore(h.app.container).data(ADMIN)
    assert [c["src"] for c in data["cands"]] == ["both", "plantnet"] and data["consulted"] is True


async def test_a_claude_only_answer_says_pl_at_ntnet_did_not_answer(
    plantnet_harness: Harness,
) -> None:
    h = plantnet_harness
    await switch(h, True)
    mark(h, ("claude", "claude"), consulted=False)
    labels = await list_candidates(h)
    assert all("Pl@ntNet" not in label for label in labels)
    text = h.screen(ADMIN).text
    assert "Pl@ntNet did not answer this time." in text and "asked too" not in text
    assert (await FlowStore(h.app.container).data(ADMIN))["consulted"] is False


async def test_with_the_switch_off_the_list_says_nothing_about_pl_at_ntnet(
    plantnet_harness: Harness,
) -> None:
    h = plantnet_harness
    await switch(h, False)
    mark(h, ("claude", "claude"), consulted=False)
    await list_candidates(h)
    assert "Pl@ntNet" not in h.screen(ADMIN).text


async def test_without_a_key_the_list_says_nothing_about_pl_at_ntnet(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    await switch(h, True)  # the household switch alone is not enough
    mark(h, ("claude", "claude"), consulted=True)
    await list_candidates(h)
    assert "Pl@ntNet" not in h.screen(ADMIN).text


# -- the plant card ---------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("update", "line"),
    [
        (
            PlantFactsUpdate(
                pot_diameter_cm=18, pot_height_cm=16, pot_material=PotMaterial.terracotta
            ),
            "Pot: 18 × 16 cm, terracotta",  # noqa: RUF001
        ),
        (
            PlantFactsUpdate(pot_diameter_cm=18.5, pot_material=PotMaterial.plastic),
            "Pot: 18.5 cm wide, plastic",
        ),
        (
            PlantFactsUpdate(
                pot_size=PotSize.extra_large,
                pot_diameter_cm=None,
                pot_height_cm=None,
                pot_material=PotMaterial.glazed_ceramic,
            ),
            "Pot: extra large, glazed ceramic",
        ),
    ],
)
async def test_the_card_tells_the_pot_as_typed_or_as_a_size_word(
    plants_harness: Harness, update: PlantFactsUpdate, line: str
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["aloe"])
    await h.world.services.inventory.update_facts(await h.world.admin(), plant, update)
    await h.world.services.inventory.update_facts(
        await h.world.admin(), plant, PlantFactsUpdate(plant_height_cm=60)
    )
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, f"cgo:cc:{int(plant)}")
    if "❓" in h.screen(ADMIN).text:  # the first open asks a question; skip it
        await h.tap_and_pump(ADMIN, "Not now")
    text = h.screen(ADMIN).text
    assert line in text and "Plant: about 60 cm tall" in text


# -- the result screen ------------------------------------------------------------------------------
async def test_the_result_offers_triage_only_when_the_photo_showed_problems(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    sick = identify_output(0.82, 0.1, names=["Monstera deliciosa", "Pothos x"]).model_copy(
        update={"visible_problems": True}
    )
    script_identify(h, sick)
    h.session.photo(ADMIN)
    await go(h)
    await h.tap_and_pump(ADMIN, "82%")
    await h.tap_and_pump(ADMIN, "Bedroom")
    await h.tap_and_pump(ADMIN, "Finish later")
    text = h.screen(ADMIN).text
    assert "⚠️ I saw signs of trouble in the photo. Want a closer look?" in text
    labels = [b.text for b in h.buttons(ADMIN)]
    assert labels[:4] == ["🩺 Triage", "🪴 Open plant", "🌱 Add several", "Done"]
    await h.tap_and_pump(ADMIN, "Triage")
    assert "Triage" in h.screen(ADMIN).text or "symptom" in h.screen(ADMIN).text.lower()


async def test_open_plant_shows_the_card_and_does_not_jump_into_a_question(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await new_plant(h)
    await h.tap_and_pump(ADMIN, "Finish later")  # the spot is still missing
    await h.tap_and_pump(ADMIN, "Open plant")
    assert "❓" not in h.screen(ADMIN).text
    assert any(PLANT_CARD in b.text for b in h.buttons(ADMIN))
    assert await flow_state(h) is None
    assert await h.world.services.inventory.next_missing_fact(plant) is LazyFact.spot


async def test_add_several_starts_a_fresh_add_plant_and_keeps_what_was_seen(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    script_identify(h)
    h.session.photo(ADMIN)
    await go(h)
    await h.tap_and_pump(ADMIN, "82%")
    await h.tap_and_pump(ADMIN, "Bedroom")
    await h.tap_and_pump(ADMIN, "Finish later")
    seen = (await FlowStore(h.app.container).data(ADMIN))["seen"]
    assert seen
    await h.tap_and_pump(ADMIN, "Add several")
    assert "Send a photo" in h.screen(ADMIN).text
    assert await flow_state(h) is None
    assert (await FlowStore(h.app.container).data(ADMIN))["seen"] == seen
    script_identify(h)
    h.session.photo(ADMIN)
    await go(h)
    assert "Is it one of these" in h.screen(ADMIN).text


async def test_done_closes_the_result_and_leaves_no_flow(plants_harness: Harness) -> None:
    h = plants_harness
    await new_plant(h)
    await h.tap_and_pump(ADMIN, "Finish later")
    await h.tap_and_pump(ADMIN, "Done")
    assert "✅ Added" not in h.screen(ADMIN).text
    assert await flow_state(h) is None
    live = [m for m in h.session.messages(ADMIN) if m.from_bot and m.rows]
    assert len(live) == 1

"""Lazy facts: one question at a time, each answer handed to the service that owns it (step 2)."""

from __future__ import annotations

from typing import Any

import pytest

from plantnurse.bot.plants.callbacks import IqOccCb
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.actor import SYSTEM, Actor
from plantnurse.domain.bot_framework import IntakeQuestionParams
from plantnurse.domain.enums import (
    CareOrigin,
    DecisionAction,
    Drainage,
    FactState,
    GrowingMedium,
    LazyFact,
    PotMaterial,
    PotSize,
    SpotDistance,
    SpotSide,
    TaskKind,
    TaskOrigin,
    TaskState,
)
from plantnurse.domain.ids import MemberId, OccurrenceId, PlantId, RoomId
from plantnurse.domain.services import NewOccurrence, NewPlant
from tests.bot.plants.conftest import ADMIN, HELPER, Harness, flow_state, helper_actor, press, say


async def ask(h: Harness, key: str, fact: LazyFact) -> PlantId:
    plant = PlantId(h.ids[key])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pq", IntakeQuestionParams(plant_id=plant, fact=fact)))
    return plant


async def test_last_watering_is_an_approximate_intake_entry_that_starts_no_cycle(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await ask(h, "aloe", LazyFact.last_watering)
    assert "reported estimate" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "A few days ago")
    care = h.world.services.care
    entry = await care.last_watering(plant, include_intake=True)
    assert entry is not None and entry.approximate and entry.origin is CareOrigin.intake
    assert (
        await care.last_watering(plant) is None
    )  # a reported watering is not care done in the app


async def test_the_card_shows_a_reported_watering_as_reported(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await ask(h, "aloe", LazyFact.last_watering)
    await h.tap_and_pump(ADMIN, "About a week ago")
    await press(h, ADMIN, f"cgo:cc:{int(plant)}")  # the first open asks the next fact
    await h.tap_and_pump(ADMIN, "Not now")
    await press(h, ADMIN, f"cgo:cc:{int(plant)}")
    assert "reported by Alex" in h.screen(ADMIN).text


async def test_the_pot_question_has_three_steps(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await ask(h, "aloe", LazyFact.pot)
    for label in ("Large", "No", "Terracotta"):
        await h.tap_and_pump(ADMIN, label)
    now = await h.world.services.inventory.plant(plant)
    assert (now.pot_size, now.drainage, now.pot_material) == (
        PotSize.large,
        Drainage.no,
        PotMaterial.terracotta,
    )


async def test_the_spot_question_sets_distance_and_side(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await ask(h, "aloe", LazyFact.spot)
    await h.tap_and_pump(ADMIN, "1 to 2 m")
    await h.tap_and_pump(ADMIN, "Left")
    placement = (await h.world.services.inventory.plant(plant)).placement
    assert placement is not None
    assert (placement.spot_distance, placement.spot_side) == (
        SpotDistance.between_1_2m,
        SpotSide.left,
    )


async def test_the_medium_question_and_i_dont_know(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await ask(h, "unknown_plant", LazyFact.medium)
    await h.tap_and_pump(ADMIN, "Bark")
    inventory = h.world.services.inventory
    assert (await inventory.plant(plant)).medium is GrowingMedium.bark
    await press(
        h, ADMIN, pack_screen("pq", IntakeQuestionParams(plant_id=plant, fact=LazyFact.pot))
    )
    await h.tap_and_pump(ADMIN, "I don't know")
    assert (await inventory.fact_states(plant))[LazyFact.pot] is FactState.unknown


async def test_a_typed_height_is_accepted(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await ask(h, "aloe", LazyFact.height)
    await h.tap_and_pump(ADMIN, "Type a height")
    assert "centimetres" in h.screen(ADMIN).text
    h.session.text(ADMIN, "60")
    await h.pump()
    assert "without the pot" in h.screen(ADMIN).text  # the plant's own size comes next
    await h.tap_and_pump(ADMIN, "Not now")
    await h.tap_and_pump(ADMIN, "Not now")
    placement = (await h.world.services.inventory.plant(plant)).placement
    assert placement is not None and placement.canopy_height_m == pytest.approx(0.6)
    assert (await h.world.services.inventory.fact_states(plant))[LazyFact.height] is (
        FactState.answered
    )


async def test_the_new_to_home_answer_sets_the_date(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await ask(h, "aloe", LazyFact.new_to_home)
    await h.tap_and_pump(ADMIN, "Yes, it is new")
    assert (await h.world.services.inventory.plant(plant)).new_to_home_on == h.clock.now().date()


async def test_the_home_checklist_counts_plants_with_missing_facts(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    h.session.text(ADMIN, "/start")
    await h.pump()
    count = await h.world.services.inventory.missing_fact_count()
    assert count > 0
    assert f"{count} plants have facts still to add" in h.screen(ADMIN).text


async def test_after_an_intake_watering_the_next_advice_is_to_check_the_soil(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await ask(h, "aloe", LazyFact.last_watering)
    await h.tap_and_pump(ADMIN, "A few days ago")
    advice = await h.world.engine.guarded_advice(plant)
    assert advice.action is DecisionAction.check_first


async def test_i_dont_know_on_the_last_watering_stores_no_watering(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await ask(h, "aloe", LazyFact.last_watering)
    await h.tap_and_pump(ADMIN, "I don't know")
    care = h.world.services.care
    assert await care.last_watering(plant, include_intake=True) is None
    assert await care.entries(plant, include_voided=True) == ()
    assert (await h.world.services.inventory.fact_states(plant))[
        LazyFact.last_watering
    ] is FactState.unknown


async def test_the_stored_watering_names_the_member_who_answered(plants_harness: Harness) -> None:
    h = plants_harness
    anna = helper_actor(h)
    plant = await h.world.services.inventory.create_plant(
        anna, NewPlant(room_id=RoomId(h.ids["bedroom"]), nickname="Fresh")
    )
    h.session.text(HELPER, "/start")
    await h.pump()
    await press(
        h,
        HELPER,
        pack_screen("pq", IntakeQuestionParams(plant_id=plant.id, fact=LazyFact.last_watering)),
    )
    await h.tap_and_pump(HELPER, "About a week ago")
    entry = await h.world.services.care.last_watering(plant.id, include_intake=True)
    assert entry is not None and entry.member_id == MemberId(h.ids["anna"])
    assert entry.origin is CareOrigin.intake


async def test_a_new_plants_card_asks_one_question_and_then_shows_the_card(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    admin = await h.world.admin()
    plant = await h.world.services.inventory.create_plant(
        admin, NewPlant(room_id=RoomId(h.ids["bedroom"]), nickname="Fresh")
    )
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, f"cgo:cc:{int(plant.id)}")
    assert "❓" in h.screen(ADMIN).text  # exactly one question first
    await h.tap_and_pump(ADMIN, "Not now")
    text = h.screen(ADMIN).text
    assert "❓" not in text and "Fresh" in text
    assert any("Log care" in b.text for b in h.buttons(ADMIN))  # the card itself


async def test_an_answer_to_an_intake_task_passes_the_seen_revision(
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
            idempotency_key="test:intake:pot",
            payload={"fact": LazyFact.pot.value},
        ),
    )
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(
        h,
        ADMIN,
        pack_screen(
            "pq",
            IntakeQuestionParams(plant_id=plant, fact=LazyFact.pot, occurrence_id=occ.id),
        ),
    )
    button = h.button(ADMIN, "Not now")
    assert button.callback_data is not None
    seen = IqOccCb.unpack(button.callback_data)
    assert seen.occurrence_id == occ.id
    assert seen.rev == (await h.world.services.inventory.plant(plant)).care_state_revision
    tasks = h.world.services.tasks
    complete = tasks.complete
    passed: list[int] = []

    async def spy(actor: Actor, occurrence_id: OccurrenceId, rev: int, *a: Any, **kw: Any) -> Any:
        passed.append(rev)
        return await complete(actor, occurrence_id, rev, *a, **kw)

    tasks.complete = spy  # type: ignore[method-assign,assignment]
    await h.tap_and_pump(ADMIN, "Not now")
    assert passed == [seen.rev]
    assert (await tasks.get(occ.id)).state is TaskState.done


@pytest.mark.parametrize("typed", ["nan", "inf", "-5", "0", "abc", "100000"])
async def test_a_bad_typed_height_gets_a_friendly_notice(
    plants_harness: Harness, typed: str
) -> None:
    h = plants_harness
    plant = await ask(h, "aloe", LazyFact.height)
    before = (await h.world.services.inventory.plant(plant)).placement
    await h.tap_and_pump(ADMIN, "Type a height")
    await say(h, ADMIN, typed)
    assert "does not work" in h.screen(ADMIN).text
    assert await flow_state(h) is not None  # still waiting for a good number
    assert (await h.world.services.inventory.plant(plant)).placement == before
    await say(h, ADMIN, "60")
    assert "without the pot" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Not now")
    await h.tap_and_pump(ADMIN, "Not now")
    assert await flow_state(h) is None

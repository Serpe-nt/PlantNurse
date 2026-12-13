"""Cancel at every step leaves no flow state and exactly one live screen (brief: navigation rule)."""

from __future__ import annotations

import pytest

from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.bot_framework import (
    IntakeQuestionParams,
    PagedPlantParams,
    PlantParams,
    TriageParams,
)
from plantnurse.domain.enums import LazyFact, PhotoSource, PotSize
from plantnurse.domain.ids import PlantId
from tests.bot.plants.conftest import ADMIN, Harness, assert_clean, go, press
from tests.bot.plants.test_intake import script_identify
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import second_opinion_output
from tests.fakes.telegram import _jpeg


async def open_on(h: Harness, code: str, params: object) -> None:
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen(code, params))  # type: ignore[arg-type]


def monstera(h: Harness) -> PlantId:
    return PlantId(h.ids["monstera"])


async def test_triage_cancel_at_the_symptoms_step(plants_harness: Harness) -> None:
    h = plants_harness
    await open_on(h, "pt", TriageParams(plant_id=monstera(h)))
    await h.tap_and_pump(ADMIN, "Yellowing")
    await h.tap_and_pump(ADMIN, "Cancel")
    await assert_clean(h)
    assert await h.world.services.health.open_symptoms(monstera(h)) == ()  # nothing recorded


async def test_triage_cancel_at_the_reading_step(plants_harness: Harness) -> None:
    h = plants_harness
    await open_on(h, "pt", TriageParams(plant_id=monstera(h)))
    await h.tap_and_pump(ADMIN, "Next")
    assert "soil" in h.screen(ADMIN).text.lower()
    await h.tap_and_pump(ADMIN, "Cancel")
    await assert_clean(h)
    assert await h.world.services.care.readings(monstera(h)) == ()


async def test_care_log_cancel_at_the_when_step(plants_harness: Harness) -> None:
    h = plants_harness
    await open_on(h, "pl", PlantParams(plant_id=monstera(h)))
    await h.tap_and_pump(ADMIN, "Mist")
    await h.tap_and_pump(ADMIN, "Cancel")
    await assert_clean(h)
    assert await h.world.services.care.entries(monstera(h)) == ()


async def test_care_log_cancel_at_the_pest_result_step(plants_harness: Harness) -> None:
    h = plants_harness
    await open_on(h, "pl", PlantParams(plant_id=monstera(h)))
    await h.tap_and_pump(ADMIN, "Pest check")
    await h.tap_and_pump(ADMIN, "Cancel")
    await assert_clean(h)


async def test_lazy_height_cancel_at_the_exact_step(plants_harness: Harness) -> None:
    h = plants_harness
    await open_on(h, "pq", IntakeQuestionParams(plant_id=monstera(h), fact=LazyFact.height))
    await h.tap_and_pump(ADMIN, "Type a height")
    await h.tap_and_pump(ADMIN, "Cancel")
    await assert_clean(h)


async def test_lazy_pot_cancel_through_not_now_midway(plants_harness: Harness) -> None:
    h = plants_harness
    await open_on(h, "pq", IntakeQuestionParams(plant_id=monstera(h), fact=LazyFact.pot))
    await h.tap_and_pump(ADMIN, "Large")  # the first of three steps
    await h.tap_and_pump(ADMIN, "Not now")  # leaves out the drainage only
    await h.tap_and_pump(ADMIN, "Not now")  # and the material
    await assert_clean(h)
    assert (await h.world.services.inventory.plant(monstera(h))).pot_size is PotSize.large


@pytest.mark.parametrize("step", ["Rename", "Species", "Move to another room"])
async def test_edit_cancel_at_each_typing_or_choosing_step(
    plants_harness: Harness, step: str
) -> None:
    h = plants_harness
    await open_on(h, "pe", PlantParams(plant_id=monstera(h)))
    await h.tap_and_pump(ADMIN, step)
    assert await h.world.services.inventory.plant(monstera(h)) is not None
    await h.tap_and_pump(ADMIN, "Cancel")
    await assert_clean(h)
    assert (await h.world.services.inventory.plant(monstera(h))).nickname == "Monstera"


async def test_edit_cancel_at_both_purge_steps(plants_harness: Harness) -> None:
    h = plants_harness
    inventory = h.world.services.inventory
    await open_on(h, "pe", PlantParams(plant_id=monstera(h)))
    await h.tap_and_pump(ADMIN, "Delete for good")
    await h.tap_and_pump(ADMIN, "Cancel")
    await assert_clean(h)
    await h.tap_and_pump(ADMIN, "Delete for good")
    await h.tap_and_pump(ADMIN, "Yes, continue")
    assert "Last check" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Cancel")
    await assert_clean(h)
    assert monstera(h) in [p.id for p in await inventory.plants()]
    assert any("Delete for good" in b.text for b in h.buttons(ADMIN))


async def test_photos_cancel_of_the_delete_confirmation(plants_harness: Harness) -> None:
    h = plants_harness
    await h.world.services.photos.add(
        await h.world.admin(),
        monstera(h),
        _jpeg(gps=False),
        source=PhotoSource.timeline,
        operation_id="cancel-test",
    )
    await open_on(h, "pp", PagedPlantParams(plant_id=monstera(h)))
    await h.tap_and_pump(ADMIN, "Delete photo")
    assert "Delete this photo" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Keep it")
    await assert_clean(h)
    assert len(await h.world.services.photos.attachments(monstera(h), limit=5)) == 1
    assert "Delete this photo" not in h.screen(ADMIN).text


async def test_new_photo_back_leaves_nothing_behind(plants_harness: Harness) -> None:
    h = plants_harness
    await open_on(h, "pn", PlantParams(plant_id=monstera(h)))
    await h.tap_and_pump(ADMIN, "Back")
    await assert_clean(h)


async def test_second_opinion_leaves_no_flow_and_one_live_screen(plants_harness: Harness) -> None:
    h = plants_harness
    h.ai.arrange.script("rescue_plan", ok(second_opinion_output()))
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, f"cgo:cc:{int(monstera(h))}")
    await h.tap_and_pump(ADMIN, "Not now")  # the first open asks a fact
    await press(h, ADMIN, f"cgo:cc:{int(monstera(h))}")
    await h.tap_and_pump(ADMIN, "Second opinion")
    await assert_clean(h)


async def test_add_plant_cancel_at_the_candidates_step(plants_harness: Harness) -> None:
    h = plants_harness
    script_identify(h)
    h.session.photo(ADMIN)
    await go(h)
    await h.tap_and_pump(ADMIN, "Cancel")
    await assert_clean(h)

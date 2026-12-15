"""N1 (QA round 3): Edit steps stay with their plant, dead Back entries, archived plants, helper card."""

from __future__ import annotations

import logging

import pytest

from plantnurse.bot.plants.callbacks import EdCb
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.bot.ui.constants import GONE_LINE
from plantnurse.bot.ui.theme import labelled_estimate
from plantnurse.domain.bot_framework import PlantParams
from plantnurse.domain.enums import ChoreCadence, TaskKind
from plantnurse.domain.ids import PlantId
from tests.bot.plants.conftest import ADMIN, HELPER, Harness, press, say
from tests.bot.plants.test_chores import change
from tests.bot.plants.test_edit import open_edit


async def opened(h: Harness, plant: PlantId) -> None:
    """The card's first-open question is not under test."""
    container = h.app.container
    async with container.db.transaction() as session:
        await container.state_for("bot").set_if_absent(session, f"card_opened:{int(plant)}", {})


# -- 1: a step of one plant's Edit screen is never carried to another plant -------------------------
async def test_a_purge_step_of_one_plant_does_not_reach_another_plant(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    one, two = PlantId(h.ids["monstera"]), PlantId(h.ids["aloe"])
    await open_edit(h, ADMIN, one)
    await h.tap_and_pump(ADMIN, "Delete for good")
    await h.tap_and_pump(ADMIN, "Yes, continue")
    assert "Last check" in h.screen(ADMIN).text
    await press(h, ADMIN, pack_screen("pe", PlantParams(plant_id=two)))
    assert "Last check" not in h.screen(ADMIN).text
    await press(
        h, ADMIN, EdCb(plant_id=two, act="purge2").pack()
    )  # the old button, now on another plant
    ids = [p.id for p in await h.world.services.inventory.plants()]
    assert one in ids and two in ids


async def test_a_typed_name_after_leaving_another_plants_rename_renames_nobody(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    one, two = PlantId(h.ids["monstera"]), PlantId(h.ids["aloe"])
    inventory = h.world.services.inventory
    names = [(await inventory.plant(p)).nickname for p in (one, two)]
    await open_edit(h, ADMIN, one)
    await h.tap_and_pump(ADMIN, "Rename")
    await press(h, ADMIN, pack_screen("pe", PlantParams(plant_id=two)))
    assert "Type the new name" not in h.screen(ADMIN).text
    await say(h, ADMIN, "Wrong plant")
    assert [(await inventory.plant(p)).nickname for p in (one, two)] == names


# -- 4: a Back entry for a plant that is gone is dropped, Back keeps going -------------------------------
async def test_back_skips_a_plant_that_was_purged_meanwhile(plants_harness: Harness) -> None:
    h = plants_harness
    gone = PlantId(h.ids["aloe"])
    await opened(h, gone)
    h.session.text(ADMIN, "/start")
    await h.pump()
    await h.tap_and_pump(ADMIN, "Plants")
    plants_text = h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Aloe")
    await h.tap_and_pump(ADMIN, "Edit")
    await h.world.services.inventory.purge(await h.world.admin(), gone)
    await h.tap_and_pump(ADMIN, "Back")  # the card beneath is gone: dropped, the list is next
    text = h.screen(ADMIN).text
    assert GONE_LINE not in text and text.split("\n")[0] == plants_text.split("\n")[0]


# -- 5 and 15: an archived plant -------------------------------------------------------------------------
async def test_edit_chores_of_an_archived_plant_says_it_is_archived(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await change(h, "monstera", TaskKind.rotate, ChoreCadence.stopped)
    await opened(h, plant)
    await open_edit(h, ADMIN, plant)
    await h.tap_and_pump(ADMIN, "Chores")
    assert "Rotate" in h.screen(ADMIN).text
    await h.world.services.inventory.archive(await h.world.admin(), plant)
    await h.tap_and_pump(ADMIN, "Rotate: back to normal")
    text = h.screen(ADMIN).text
    assert "archived" in text.lower() and "No chore has been changed" not in text


def test_the_estimate_label_is_added_once() -> None:
    assert labelled_estimate("dry by Friday") == "dry by Friday (estimate)"
    assert labelled_estimate("dry by Friday (estimate)") == "dry by Friday (estimate)"


async def test_an_archived_plants_card_offers_no_log_care_and_no_ask(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    await opened(h, plant)
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, f"cgo:cc:{int(plant)}")
    assert any("Log care" in b.text for b in h.buttons(ADMIN))
    await h.world.services.inventory.archive(await h.world.admin(), plant)
    await press(h, ADMIN, f"cgo:cc:{int(plant)}")
    labels = [b.text for b in h.buttons(ADMIN)]
    assert not any("Log care" in t for t in labels), labels


# -- 10: the helper's first open shows no question the helper cannot answer -------------------------------
async def test_a_helpers_first_card_open_asks_nothing_and_leaves_the_question_to_the_admin(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["aloe"])
    h.session.text(HELPER, "/start")
    await h.pump()
    await press(h, HELPER, f"cgo:cc:{int(plant)}")
    assert "Not now" not in " ".join(b.text for b in h.buttons(HELPER))
    state = h.app.container.state_for("bot")
    assert f"card_opened:{int(plant)}" not in await state.list("card_opened:")
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, f"cgo:cc:{int(plant)}")
    assert any("Not now" in b.text for b in h.buttons(ADMIN))  # the admin still gets it


# -- 16: a helper reaches the changed chores from the card -------------------------------------------------
async def test_a_helper_gets_a_chores_button_on_the_card_and_back_returns_to_it(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await change(h, "monstera", TaskKind.rotate, ChoreCadence.stopped)
    await opened(h, plant)
    h.session.text(HELPER, "/start")
    await h.pump()
    await press(h, HELPER, f"cgo:cc:{int(plant)}")
    assert any("Chores" in b.text for b in h.buttons(HELPER))
    await h.tap_and_pump(HELPER, "Chores")
    assert "Rotate" in h.screen(HELPER).text
    await h.tap_and_pump(HELPER, "Back")
    assert "Chores changed" in h.screen(HELPER).text


async def test_the_admin_has_no_chores_button_on_the_card(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await change(h, "monstera", TaskKind.rotate, ChoreCadence.stopped)
    await opened(h, plant)
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, f"cgo:cc:{int(plant)}")
    assert not any("Chores" in b.text and "changed" not in b.text for b in h.buttons(ADMIN))


async def test_chores_of_a_purged_plant_say_so_without_error_logs(
    plants_harness: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    h = plants_harness
    plant = await change(h, "monstera", TaskKind.rotate, ChoreCadence.stopped)
    await opened(h, plant)
    await open_edit(h, ADMIN, plant)
    await h.tap_and_pump(ADMIN, "Chores")
    await h.world.services.inventory.purge(await h.world.admin(), plant)
    with caplog.at_level(logging.WARNING):
        await h.tap_and_pump(ADMIN, "Rotate: back to normal")
    assert "no longer here" in h.screen(ADMIN).text
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []

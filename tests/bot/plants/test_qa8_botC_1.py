"""QA round 8, bot plant flows, batch 1: empty soil walk, voided care line, download drop, purge step, grammar."""

from __future__ import annotations

from datetime import timedelta

import pytest
from aiogram import Bot

from plantnurse.bot.plants.copy import COPY
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.actor import member_actor
from plantnurse.domain.bot_framework import PlantParams, SoilWalkParams
from plantnurse.domain.enums import Language, Role
from plantnurse.domain.ids import MemberId, PlantId
from plantnurse.domain.services import UndoTarget
from tests.bot.plants.conftest import ADMIN, Harness, flow_state, go, press


async def test_soil_walk_with_no_rooms_does_not_ask_a_question_with_no_choices(
    plants_harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = plants_harness

    async def no_rooms() -> tuple[()]:
        return ()

    monkeypatch.setattr(h.world.services.inventory, "rooms", no_rooms)
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pw", SoilWalkParams()))
    text = h.screen(ADMIN).text
    assert "Which room" not in text
    assert "No rooms yet" in text


async def test_log_care_does_not_say_logged_after_the_entry_was_undone_elsewhere(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pl", PlantParams(plant_id=plant)))
    await h.tap_and_pump(ADMIN, "Mist")
    await h.tap_and_pump(ADMIN, "Now")
    assert "Logged" in h.screen(ADMIN).text
    (entry,) = await h.world.services.care.entries(plant)
    admin = member_actor(MemberId(h.ids["alex"]), Role.admin)
    await h.world.services.care.undo(admin, UndoTarget(kind="care", id=int(entry.id)))
    await press(h, ADMIN, pack_screen("pl", PlantParams(plant_id=plant)))
    assert "Logged" not in h.screen(ADMIN).text


async def test_a_dropped_download_ends_the_add_step_with_a_notice(
    plants_harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = plants_harness

    async def drop(self: Bot, *args: object, **kwargs: object) -> None:
        raise TimeoutError

    monkeypatch.setattr(Bot, "download_file", drop)
    h.session.photo(ADMIN)
    await go(h)
    assert await flow_state(h) is None
    assert "Looking at your photos" not in h.screen(ADMIN).text


async def test_a_half_way_delete_does_not_come_back_on_the_next_visit(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pe", PlantParams(plant_id=plant)))
    await h.tap_and_pump(ADMIN, "Delete for good")
    await h.tap_and_pump(ADMIN, "Yes, continue")
    assert "Last check" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Home")
    h.clock.advance(timedelta(days=7))
    await press(h, ADMIN, pack_screen("pe", PlantParams(plant_id=plant)))
    screen = h.screen(ADMIN)
    assert "Last check" not in screen.text
    await h.tap_and_pump(ADMIN, "Delete for good")  # the first step again, never the last
    assert "Last check" not in h.screen(ADMIN).text
    assert (await h.world.services.inventory.plant(plant)).nickname == "Monstera"


def test_symptom_gone_reads_right_for_plural_names() -> None:
    for key in ("symptom.brown_tips", "symptom.spots", "symptom.pests"):
        label = COPY.t(Language.en, "log.symptom_gone", symptom=COPY.t(Language.en, key))
        assert " is gone" not in label

"""QA round 8, bot plant flows, batch 2: markers kept by Edit, photo download drops, intake photo link,
helper answer to a withdrawn question, windows changed under a spot question."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import aiohttp
import pytest
from aiogram import Bot

from plantnurse.bot.plants.common import FlowStore
from plantnurse.bot.plants.copy import COPY
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.bot_framework import IntakeQuestionParams, PlantParams
from plantnurse.domain.enums import (
    FactState,
    Language,
    LazyFact,
    TaskKind,
    TaskOrigin,
    Wall,
)
from plantnurse.domain.errors import Conflict
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.services import (
    NewOccurrence,
    RoomGeometry,
    WindowInput,
)
from tests.bot.plants.conftest import ADMIN, HELPER, Harness, go, press, say
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import identify_output


async def _log_mist(h: Harness, plant: PlantId) -> None:
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pl", PlantParams(plant_id=plant)))
    await h.tap_and_pump(ADMIN, "Mist")
    await h.tap_and_pump(ADMIN, "Now")
    assert "Logged" in h.screen(ADMIN).text


# --- A41: Edit keeps the Logged line and Undo of a fresh care entry -----------------------------


@pytest.mark.parametrize("edit", ["rename", "species", "move", "cancel"])
async def test_edit_steps_keep_the_logged_line_of_a_fresh_care_entry(
    plants_harness: Harness, edit: str
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    await _log_mist(h, plant)
    await press(h, ADMIN, pack_screen("pe", PlantParams(plant_id=plant)))
    if edit == "rename":
        await h.tap_and_pump(ADMIN, "Rename")
        await say(h, ADMIN, "Big Monty")
    elif edit == "species":
        await h.tap_and_pump(ADMIN, "Species")
        await say(h, ADMIN, "Monstera adansonii")
    elif edit == "move":
        await h.tap_and_pump(ADMIN, "Move to another room")
        await h.tap_and_pump(ADMIN, "Bedroom")
    else:
        await h.tap_and_pump(ADMIN, "Rename")
        await h.tap_and_pump(ADMIN, "Cancel")
    await press(h, ADMIN, pack_screen("pl", PlantParams(plant_id=plant)))
    assert "Logged" in h.screen(ADMIN).text
    assert any("Undo" in b.text for b in h.buttons(ADMIN))


# --- A42: a dropped download never leaves a flow busy (timeline upload too) ---------------------


@pytest.mark.parametrize("error", [TimeoutError(), aiohttp.ClientConnectionError()])
async def test_a_dropped_download_of_a_timeline_photo_says_so(
    plants_harness: Harness, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pn", PlantParams(plant_id=plant)))

    async def drop(self: Bot, *args: object, **kwargs: object) -> None:
        raise error

    monkeypatch.setattr(Bot, "download_file", drop)
    h.session.photo(ADMIN)
    await go(h)
    assert COPY.t(Language.en, "line.fetch_failed") in h.screen(ADMIN).text
    assert not await h.world.services.photos.attachments(plant, limit=10)


# --- A43: the plant is created once, even when the draft's photos were removed meanwhile ---------


async def test_intake_photos_removed_before_the_room_tap_do_not_make_a_second_plant(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    inventory, photos = h.world.services.inventory, h.world.services.photos
    h.ai.arrange.script("identify", _identify_ok())
    h.session.text(ADMIN, "/start")
    await h.pump()
    await h.tap_and_pump(ADMIN, "Add plant")
    h.session.photo(ADMIN)
    await go(h)
    await h.tap_and_pump(ADMIN, "Not sure yet")
    before = len(await inventory.plants())
    h.clock.advance(timedelta(hours=49))
    assert await photos.cleanup_unlinked()  # the draft's upload is gone (services.md Photos rule 4)
    await h.tap_and_pump(ADMIN, "Bedroom")
    plants = await inventory.plants()
    assert len(plants) == before + 1
    assert "Added" in h.screen(ADMIN).text


def _identify_ok() -> Any:
    return ok(identify_output(0.82, 0.1, names=["Monstera deliciosa", "Pothos x"]))


# --- A44: a helper's answer to a withdrawn intake question ends it, with no permission line -----


async def _withdraw_aware(h: Harness) -> None:
    """The real service says occurrence_not_open for a withdrawn task before it checks rights."""
    inv = h.world.services.inventory
    tasks = h.world.services.tasks
    original = inv.set_spot

    async def set_spot(*args: Any, occurrence_id: OccurrenceId | None = None, **kw: Any) -> Any:
        if occurrence_id is not None and (await tasks.get(occurrence_id)).state.value != "open":
            raise Conflict("occurrence_not_open")
        return await original(*args, occurrence_id=occurrence_id, **kw)

    inv.set_spot = set_spot  # type: ignore[method-assign]


async def test_a_helpers_answer_after_the_question_was_withdrawn_says_it_is_done(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["aloe"])
    today = h.clock.now().date()
    tasks = h.world.services.tasks
    occ = await tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=plant,
            kind=TaskKind.intake_question,
            origin=TaskOrigin.intake_question,
            due_on=today,
            earliest_on=today,
            latest_on=today,
            idempotency_key="qa8:intake:spot",
            payload={"fact": LazyFact.spot.value},
        ),
    )
    await _withdraw_aware(h)
    h.session.text(HELPER, "/start")
    await h.pump()
    await press(
        h,
        HELPER,
        pack_screen(
            "pq", IntakeQuestionParams(plant_id=plant, fact=LazyFact.spot, occurrence_id=occ.id)
        ),
    )
    await h.tap_and_pump(HELPER, "1 to 2 m")
    admin = await h.world.admin()
    await tasks.cancel(admin, occ.id, reason="archived")
    await h.tap_and_pump(HELPER, "Left")
    text = h.screen(HELPER).text
    assert "household admin" not in text
    assert COPY.t(Language.en, "line.windows_changed") not in text
    assert "already answered" in text
    assert await FlowStore(h.app.container).state(HELPER) is None
    states = await h.world.services.inventory.fact_states(plant)
    assert states.get(LazyFact.spot) is not FactState.answered


# --- A45: a window removed while the spot question is open asks it again -------------------------


async def test_a_window_removed_under_an_open_spot_question_asks_again(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    inv = h.world.services.inventory
    admin = await h.world.admin()
    plant_id = PlantId(h.ids["aloe"])
    room = await inv.room((await inv.plant(plant_id)).placement.room_id)  # type: ignore[union-attr]
    first = room.windows[0]
    extra = first.model_dump(exclude={"id", "room_id"})
    base = room.model_dump(include=set(RoomGeometry.model_fields) - {"windows"})

    def geometry(*windows: dict[str, Any]) -> RoomGeometry:
        return RoomGeometry(**base, windows=tuple(WindowInput(**w) for w in windows))

    room = await inv.save_room(
        admin,
        room.id,
        room.revision,
        geometry({**extra, "id": first.id}, {**extra, "wall": Wall.B}),
    )
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(
        h, ADMIN, pack_screen("pq", IntakeQuestionParams(plant_id=plant_id, fact=LazyFact.spot))
    )
    before = (await inv.plant(plant_id)).placement
    pick = next(b for b in h.buttons(ADMIN) if (b.callback_data or "").startswith("piq"))
    h.session.callback(ADMIN, h.screen(ADMIN).message_id, pick.callback_data or "")
    await go(h)
    # both windows are replaced by new ones: the stored pick no longer exists
    await inv.save_room(
        admin,
        room.id,
        room.revision,
        geometry({**extra, "wall": Wall.C}, {**extra, "wall": Wall.D}),
    )
    await h.tap_and_pump(ADMIN, "1 to 2 m")
    await h.tap_and_pump(ADMIN, "Left")
    assert COPY.t(Language.en, "line.windows_changed") in h.screen(ADMIN).text
    assert any((b.callback_data or "").startswith("piq") for b in h.buttons(ADMIN))
    assert (await inv.plant(plant_id)).placement == before  # nothing was recorded

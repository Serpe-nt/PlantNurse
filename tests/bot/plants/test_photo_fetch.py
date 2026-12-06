"""A photo Telegram will not hand over (too big, network) ends the step with a notice, never a stuck state."""

from __future__ import annotations

from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.methods import GetFile

from plantnurse.bot.plants.constants import FETCH_FAILED_LINE
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.bot_framework import PlantParams
from plantnurse.domain.ids import PlantId
from tests.bot.plants.conftest import ADMIN, Harness, flow_state, go, press
from tests.bot.plants.test_triage import open_triage
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import diagnose_output

TOO_BIG = TelegramBadRequest(method=GetFile(file_id="x"), message="Bad Request: file is too big")


async def test_add_plant_with_a_too_big_document_clears_busy_and_says_so(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    h.session.script_error(GetFile, TOO_BIG)
    h.session.document_photo(ADMIN)
    await go(h)
    assert await flow_state(h) is None
    assert FETCH_FAILED_LINE in h.screen(ADMIN).text
    assert not await h.world.services.photos.attachments(PlantId(h.ids["monstera"]), limit=10)


async def test_add_plant_with_a_network_failure_clears_busy_and_says_so(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    h.session.script_error(
        GetFile, TelegramNetworkError(method=GetFile(file_id="x"), message="down")
    )
    h.session.photo(ADMIN)
    await go(h)
    assert await flow_state(h) is None
    assert FETCH_FAILED_LINE in h.screen(ADMIN).text


async def test_a_timeline_photo_that_cannot_be_fetched_says_so(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pn", PlantParams(plant_id=plant)))
    h.session.script_error(GetFile, TOO_BIG)
    h.session.photo(ADMIN)
    await go(h)
    assert FETCH_FAILED_LINE in h.screen(ADMIN).text
    assert not await h.world.services.photos.attachments(plant, limit=10)


async def test_a_diagnosis_photo_that_cannot_be_fetched_keeps_the_triage_open(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    h.ai.arrange.script("diagnose", ok(diagnose_output()))
    plant = await open_triage(h, "monstera")
    await h.tap_and_pump(ADMIN, "Next")
    await h.tap_and_pump(ADMIN, "Moist")
    h.session.script_error(GetFile, TOO_BIG)
    h.session.photo(ADMIN)
    await go(h)
    assert FETCH_FAILED_LINE in h.screen(ADMIN).text
    assert not await h.world.services.photos.attachments(plant, limit=10)
    await h.tap_and_pump(ADMIN, "Diagnose now")  # the member can still go on without it

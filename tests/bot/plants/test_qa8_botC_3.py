"""QA round 8, bot plant flows, batch 3: archived second opinion, superseded opinion, stale photo marker,
watering undone elsewhere."""

from __future__ import annotations

from datetime import date

from plantnurse.bot.plants.callbacks import CheckCb, SoCb
from plantnurse.bot.plants.copy import COPY
from plantnurse.bot.plants.opinion import opinion_blocks
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.ai import SecondOpinionResult
from plantnurse.domain.bot_framework import CheckSoilParams, PlantParams
from plantnurse.domain.enums import Language, SecondOpinionReason
from plantnurse.domain.ids import HealthLogId, PlantId
from plantnurse.domain.services import UndoTarget
from tests.bot.plants.conftest import ADMIN, Harness, go, press
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import second_opinion_output, staged_plan


async def test_a_stale_second_opinion_button_on_an_archived_plant_says_so(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await h.world.services.inventory.archive(await h.world.admin(), plant)
    h.ai.arrange.script("rescue_plan", ok(second_opinion_output()))
    await press(h, ADMIN, SoCb(plant_id=plant).pack())
    assert COPY.t(Language.en, "line.archived") in h.screen(ADMIN).text
    assert not any("second opinion" in (m.text or "") for m in h.session.messages(ADMIN))


def _result(*, superseded: bool) -> SecondOpinionResult:
    opinion = second_opinion_output(holds=False).opinion.model_copy(
        update={"revised_plan": staged_plan()}
    )
    return SecondOpinionResult(
        kind="second_opinion",
        plant_id=PlantId(1),
        reason=SecondOpinionReason.admin_request,
        opinion=opinion,
        health_log_id=None if superseded else HealthLogId(7),
        superseded=superseded,
        from_cache=False,
        served_model="m",
    )


def test_a_superseded_opinion_is_not_shown_as_a_revised_plan() -> None:
    text = "\n".join(opinion_blocks("Monty", _result(superseded=True), None, date(2026, 1, 1)))
    assert COPY.t(Language.en, "so.not_applied") in text
    assert COPY.t(Language.en, "so.plan_pending") not in text
    assert "Revised plan" not in text


def test_a_recorded_opinion_without_a_plan_view_still_promises_the_plan() -> None:
    text = "\n".join(opinion_blocks("Monty", _result(superseded=False), None, date(2026, 1, 1)))
    assert COPY.t(Language.en, "so.plan_pending") in text
    assert COPY.t(Language.en, "so.not_applied") not in text


async def _upload(h: Harness, plant: PlantId) -> None:
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pn", PlantParams(plant_id=plant)))
    h.session.photo(ADMIN)
    await go(h)
    assert "Added 1 photo" in h.screen(ADMIN).text


async def test_a_reopened_new_photo_screen_does_not_claim_an_earlier_upload(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    await _upload(h, plant)
    await press(h, ADMIN, f"cgo:cc:{int(plant)}")  # leave for the card
    await press(h, ADMIN, pack_screen("pn", PlantParams(plant_id=plant)))
    assert "Added" not in h.screen(ADMIN).text
    assert not any("Diagnose" in b.text for b in h.buttons(ADMIN))


async def test_a_deleted_photo_is_no_longer_offered_for_diagnosis(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    await _upload(h, plant)
    admin = await h.world.admin()
    for att in await h.world.services.photos.attachments(plant, limit=10):
        await h.world.services.photos.delete(admin, att.id)
    await press(
        h, ADMIN, pack_screen("pn", PlantParams(plant_id=plant))
    )  # a redraw, not a fresh open
    assert "Added" not in h.screen(ADMIN).text
    assert not any("Diagnose" in b.text for b in h.buttons(ADMIN))


async def test_a_watering_undone_elsewhere_no_longer_reads_watered(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, CheckCb(plant_id=plant).pack())
    await h.tap_and_pump(ADMIN, "Dry")
    await h.tap_and_pump(ADMIN, "Watered")
    assert "Watered. Thank you." in h.screen(ADMIN).text
    (entry,) = await h.world.services.care.entries(plant, limit=1)
    await h.world.services.care.undo(
        await h.world.admin(), UndoTarget(kind="care", id=int(entry.id))
    )  # what the Mini App does
    await press(h, ADMIN, pack_screen("pk", CheckSoilParams(plant_id=plant)))
    text = h.screen(ADMIN).text
    assert "Watered. Thank you." not in text
    assert any(b.text.endswith("Watered") or b.text == "Watered" for b in h.buttons(ADMIN))

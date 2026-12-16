"""A photo request: Send photo, the held comparison, the result and Retake (brief criterion 24)."""

from __future__ import annotations

import asyncio
import io
from datetime import timedelta
from typing import Any

from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import GetFile, SendChatAction
from PIL import Image

from plantnurse.bot.ui.constants import WORKING_ACTION_INTERVAL_S, WORKING_LINE
from plantnurse.domain.ai import CompareOutput
from plantnurse.domain.enums import (
    ComparisonOutcome,
    PhotoSource,
    Role,
    TaskKind,
    TaskState,
    ViewType,
)
from tests.bot.nudges.conftest import HELPER, Runner
from tests.fakes.ai_routes import AttachmentRec, PlantRec
from tests.fakes.claude_client import ok


def png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "green").save(buffer, "PNG")
    return buffer.getvalue()


def world_photos(runner: Runner, plant_id: Any) -> list[Any]:
    return [a for a in runner.world.services.store.attachments.values() if a.plant_id == plant_id]


def bridge_comparison(runner: Runner, gate: asyncio.Event | None = None) -> None:
    """Copy the plant and its photos into the AI fakes' world before a comparison, optionally held open."""
    h = runner.h
    world, inventory, photos = h.ai.world, h.world.services.inventory, h.world.services.photos
    real = h.ai.comparison.compare

    async def compare(plant_id: Any, later: Any, earlier: Any = None) -> Any:
        plant = await inventory.plant(plant_id)
        world.plants[plant_id] = PlantRec(
            plant.nickname, plant.species_key, None, plant.status, plant.revision
        )
        for att in world_photos(runner, plant_id):
            world.attachments[att.id] = AttachmentRec(att.plant_id, att.view_type, att.attached_at)
        att = await photos.attachment(later)
        world.attachments[later] = AttachmentRec(att.plant_id, att.view_type, att.attached_at)
        if gate is not None:
            await gate.wait()
        return await real(plant_id, later, earlier)

    h.ai.comparison.compare = compare  # type: ignore[method-assign,assignment]


async def test_send_photo_attaches_it_and_a_first_photo_offers_a_retake(
    runner: Runner,
) -> None:
    gate = asyncio.Event()
    bridge_comparison(runner, gate)
    item = await runner.sheet("basil", TaskKind.photo_request)
    await runner.tap(HELPER, "Send photo")
    status_before = (await runner.world.services.inventory.plant(item.plant_id)).status
    runner.h.session.photo(HELPER)
    for _ in range(40):  # let the bot reach the held comparison
        await asyncio.sleep(0.02)
    runner.h.clock.advance(timedelta(seconds=2))
    await asyncio.sleep(0.1)
    assert WORKING_LINE in runner.text(HELPER)
    first = len(runner.h.calls_of(SendChatAction))
    assert first >= 1
    for _ in range(2):
        runner.h.clock.advance(timedelta(seconds=WORKING_ACTION_INTERVAL_S))
        await asyncio.sleep(0.05)
    assert len(runner.h.calls_of(SendChatAction)) > first  # repeated chat actions while it works
    gate.set()
    runner.h.clock.advance(timedelta(seconds=2))
    await runner.h.pump()
    await runner.emit()
    text = runner.text(HELPER)
    assert WORKING_LINE not in text
    attachments = list(runner.world.services.store.attachments.values())
    assert len(attachments) == 1 and attachments[0].source is PhotoSource.photo_request
    assert (await runner.world.services.tasks.get(item.occurrence_id)).state is TaskState.done
    assert "First photo saved" in text and "could not tell" not in text  # nothing to compare yet
    assert any("Retake" in label for label in runner.labels(HELPER))
    assert (await runner.world.services.inventory.plant(item.plant_id)).status is status_before


async def test_a_recipient_removed_before_a_photo_request_is_sent_gets_nothing(
    runner: Runner,
) -> None:
    item = await runner.item("basil", TaskKind.photo_request)
    nudge = await runner.create(await runner.care_content([item]), ["alex", "anna"])
    await runner.world.services.users.remove_member(
        runner.actor("alex", Role.admin), runner.member("anna"), purge_conversations=False
    )
    await runner.release()
    assert [m for m in runner.h.session.messages(HELPER) if m.from_bot] == []
    assert len([m for m in runner.h.session.messages(100001) if m.from_bot]) == 1
    del nudge


async def test_a_comparison_with_an_earlier_photo_shows_the_result(runner: Runner) -> None:
    bridge_comparison(runner)
    earlier = await runner.world.services.photos.add(
        runner.actor("alex", Role.admin),
        runner.plant("basil"),
        png(),
        source=PhotoSource.timeline,
        operation_id="earlier",
    )
    runner.h.clock.advance(timedelta(days=7))
    runner.h.ai.arrange.script(
        "photo_compare",
        ok(
            CompareOutput(
                outcome=ComparisonOutcome.better,
                evidence="More new leaves than before.",
                inconclusive_reason=None,
                retake_hint=None,
                earlier_view=ViewType.whole_plant,
                later_view=ViewType.whole_plant,
            )
        ),
    )
    await runner.sheet("basil", TaskKind.photo_request)
    await runner.tap(HELPER, "Send photo")
    runner.h.session.photo(HELPER)
    runner.h.clock.advance(timedelta(seconds=2))
    await runner.h.pump()
    await runner.emit()
    assert "Better than the earlier photo" in runner.text(HELPER)
    assert "More new leaves than before." in runner.text(HELPER)
    del earlier


async def compare_with(runner: Runner, outcome: ComparisonOutcome) -> None:
    """Send the photo of a basil photo request that the comparison finds better or worse."""
    bridge_comparison(runner)
    await runner.world.services.photos.add(
        runner.actor("alex", Role.admin),
        runner.plant("basil"),
        png(),
        source=PhotoSource.timeline,
        operation_id="earlier",
    )
    runner.h.clock.advance(timedelta(days=7))
    runner.h.ai.arrange.script(
        "photo_compare",
        ok(
            CompareOutput(
                outcome=outcome,
                evidence="Some evidence.",
                inconclusive_reason=None,
                retake_hint=None,
                earlier_view=ViewType.whole_plant,
                later_view=ViewType.whole_plant,
            )
        ),
    )
    await runner.sheet("basil", TaskKind.photo_request)
    await runner.tap(HELPER, "Send photo")
    runner.h.session.photo(HELPER)
    runner.h.clock.advance(timedelta(seconds=2))
    await runner.h.pump()
    await runner.emit()


async def test_a_worse_comparison_offers_diagnose_which_opens_the_diagnosis_flow(
    runner: Runner,
) -> None:
    await compare_with(runner, ComparisonOutcome.worse)
    assert "Worse than the earlier photo" in runner.text(HELPER)
    assert any("Diagnose" in label for label in runner.labels(HELPER))
    await runner.tap(HELPER, "Diagnose")
    assert "What do you see?" in runner.text(HELPER)


async def test_a_better_comparison_offers_no_diagnose(runner: Runner) -> None:
    await compare_with(runner, ComparisonOutcome.better)
    assert "Better than the earlier photo" in runner.text(HELPER)
    assert not any("Diagnose" in label for label in runner.labels(HELPER))


async def test_the_photo_item_in_the_care_message_does_not_say_weekly(runner: Runner) -> None:
    item = await runner.item("basil", TaskKind.photo_request)
    await runner.create(await runner.care_content([item]), ["alex", "anna"])
    await runner.release()
    assert "photo, same angle as last time." in runner.text(HELPER)
    assert "weekly" not in runner.text(HELPER).lower()


async def test_a_photo_telegram_will_not_hand_over_leaves_the_request_waiting(
    runner: Runner, caplog: Any
) -> None:
    await runner.sheet("basil", TaskKind.photo_request)
    await runner.tap(HELPER, "Send photo")
    error = TelegramBadRequest(method=GetFile(file_id="x"), message="Bad Request: file is too big")
    runner.h.session.script_error(GetFile, error)
    runner.h.session.photo(HELPER)
    await runner.h.pump()
    assert not runner.world.services.store.attachments
    assert not [r for r in caplog.records if r.levelname == "ERROR"]

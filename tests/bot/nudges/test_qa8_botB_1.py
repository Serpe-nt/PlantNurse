"""QA8 batch 1: nudge copy, refill thanks, bulk replay after undo, ack after a purge, photo download faults."""

from __future__ import annotations

from typing import Any

import aiohttp
import pytest

import plantnurse.bot.nudges.photo as photo_mod
from plantnurse.bot.nudges.copy import COPY
from plantnurse.domain.enums import (
    CareKind,
    Language,
    Role,
    TaskKind,
    TaskState,
)
from plantnurse.domain.nudges import UrgentAlertContent
from plantnurse.domain.services import CareInput
from tests.bot.nudges.conftest import HELPER, Runner
from tests.bot.nudges.test_bulk_claims import mixed
from tests.bot.nudges.test_shared import waterings
from tests.contracts.nudges import frost


def test_other_pests_reads_as_a_noun_phrase_in_the_alert_sentence() -> None:
    for lang in (Language.en, Language.uk):
        text = COPY.t(
            lang,
            "alert.pests",
            source="Monstera",
            pest=COPY.t(lang, "pest.other"),
            subject="Fern",
        )
        assert "may have other." not in text
    assert COPY.t(Language.en, "pest.other") == "other pests"


async def test_the_too_button_on_a_refill_thanks_for_a_refill(runner: Runner) -> None:
    item = await runner.sheet("pothos_reservoir", TaskKind.refill)
    await runner.world.services.care.log_care(
        runner.actor("alex", Role.admin), item.plant_id, CareInput(kind=CareKind.refill)
    )
    await runner.tap(HELPER, "Refilled", emit=False)
    await runner.tap(HELPER, "I refilled it too")
    text = runner.text(HELPER)
    assert COPY.t(Language.en, "line.thanks_too_refill") in text
    assert "watering" not in text


async def test_a_superseded_refill_thanks_for_a_refill(runner: Runner) -> None:
    from plantnurse.domain.actor import SYSTEM

    item = await runner.sheet("pothos_reservoir", TaskKind.refill)
    await runner.world.services.tasks.supersede(SYSTEM, item.occurrence_id)
    await runner.tap(HELPER, "Refilled", emit=False)
    await runner.tap(HELPER, "I already refilled it")
    text = runner.text(HELPER)
    assert COPY.t(Language.en, "line.thanks_recorded_refill") in text
    assert "watering" not in text


async def test_a_watering_still_thanks_for_a_watering(runner: Runner) -> None:
    from plantnurse.domain.actor import SYSTEM

    item = await runner.sheet("monstera")
    await runner.world.services.tasks.supersede(SYSTEM, item.occurrence_id)
    await runner.tap(HELPER, "Watered", emit=False)
    await runner.tap(HELPER, "I already watered it")
    assert COPY.t(Language.en, "line.thanks_recorded") in runner.text(HELPER)


async def test_marking_the_same_waterings_again_after_an_undo_records_them_again(
    runner: Runner,
) -> None:
    items = await mixed(runner)
    await runner.tap(HELPER, "Mark 3 waterings done")
    await runner.tap(HELPER, "Yes, mark")
    assert len(waterings(runner)) == 3
    await runner.tap(HELPER, "Undo the batch")
    assert waterings(runner) == []
    tasks = runner.world.services.tasks
    assert (await tasks.get(items[0].occurrence_id)).state is TaskState.open
    await runner.tap(HELPER, "Mark 3 waterings done")
    await runner.tap(HELPER, "Yes, mark")
    assert "Marked 3 waterings done." in runner.text(HELPER)
    assert len(waterings(runner)) == 3
    assert (await tasks.get(items[0].occurrence_id)).state is TaskState.done


async def test_acknowledging_an_alert_whose_row_went_with_a_purged_plant_retires_the_copy(
    runner: Runner,
) -> None:
    now = runner.h.clock.now()
    nudge = await runner.create(
        UrgentAlertContent(
            key="frost:qa8",
            plant_ids=(runner.plant("basil"), runner.plant("fern")),
            payload=frost(now),
            raised_at=now,
        ),
        ["anna"],
        plant_id=runner.plant("basil"),
    )
    await runner.release()
    mid = runner.h.screen(HELPER).message_id
    runner.world.nudges.nudges.pop(nudge.id)  # the engine's cascade on the purged first plant
    await runner.tap(HELPER, "Acknowledge")
    copy = next(m for m in runner.h.session.messages(HELPER) if m.message_id == mid)
    assert not [
        b for row in copy.rows for b in row
    ]  # the copy is retired, not left with its button
    assert "Frost" not in copy.text


@pytest.mark.parametrize(
    "make", [lambda: TimeoutError("slow"), lambda: aiohttp.ClientConnectionError("reset")]
)
async def test_a_download_that_fails_on_the_network_is_reported_and_the_wait_stays(
    runner: Runner, monkeypatch: pytest.MonkeyPatch, make: Any
) -> None:
    await runner.sheet("basil", TaskKind.photo_request)
    await runner.tap(HELPER, "Send photo")
    before = runner.text(HELPER)

    async def broken(*_a: Any, **_k: Any) -> bytes:
        raise make()

    monkeypatch.setattr(photo_mod, "fetch_file", broken)
    runner.h.session.photo(HELPER)
    await runner.h.pump()
    text = runner.text(HELPER)
    assert text != before
    assert "I could not fetch that photo" in text
    assert not runner.world.services.store.attachments

"""QA round 7 (b): album parts, long evidence, sheet language, refill wording, advice text, photo wait."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any, cast

from plantnurse.bot.nudges.constants import NOTICE_RESERVE
from plantnurse.bot.nudges.copy import COPY
from plantnurse.bot.nudges.render import make_ctx
from plantnurse.bot.nudges.runtime import PhotoResult
from plantnurse.bot.nudges.sheets import already_watered, render_sheet, stale_changed
from plantnurse.bot.plants.copy import COPY as PLANTS
from plantnurse.bot.ui.constants import WORKING_LINE
from plantnurse.bot.ui.text import MESSAGE_LIMIT, rendered_length
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    CareKind,
    DecisionAction,
    GrowingMedium,
    Language,
    Role,
    TaskKind,
    TaskOrigin,
    TaskState,
)
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.services import AdviceChanged, CareInput, NewOccurrence
from tests.bot.nudges.conftest import ADMIN, HELPER, Runner
from tests.bot.nudges.test_photo import bridge_comparison
from tests.bot.nudges.test_ukrainian import runtime, to_ukrainian

EN, UK = Language.en, Language.uk


def fail_on(runner: Runner, nth: int) -> None:
    """The photo service refuses its nth add (1-based) as not a photo."""
    photos = runner.world.services.photos
    real, calls = photos.add, [0]

    async def add(*args: Any, **kwargs: Any) -> Any:
        calls[0] += 1
        if calls[0] == nth:
            raise ValidationFailed("photo", "not_an_image")
        return await real(*args, **kwargs)

    photos.add = add


async def send_album(runner: Runner, n: int) -> None:
    runner.h.session.album(HELPER, n)  # queued for the bot as they are made
    await runner.h.pump()
    await runner.emit()


def waits(runner: Runner) -> dict[int, Any]:
    return runtime(runner).mem.waits


async def test_an_album_whose_later_part_fails_still_counts_the_saved_part(runner: Runner) -> None:
    bridge_comparison(runner)
    item = await runner.sheet("basil", TaskKind.photo_request)
    await runner.tap(HELPER, "Send photo")
    fail_on(runner, 2)
    await send_album(runner, 3)
    saved = [a for a in runner.world.services.store.attachments.values()]
    assert len(saved) == 2  # parts 1 and 3; part 2 failed and did not stop part 3
    assert (await runner.world.services.tasks.get(item.occurrence_id)).state is TaskState.done
    assert HELPER not in waits(runner) and not waits(runner)
    text = runner.text(HELPER)
    assert PLANTS.t(EN, "line.not_a_photo") in text  # the member is told which went wrong
    assert any("Retake" in label for label in runner.labels(HELPER))  # the comparison outcome


async def test_an_album_with_no_saved_part_keeps_waiting_and_says_why(runner: Runner) -> None:
    item = await runner.sheet("basil", TaskKind.photo_request)
    await runner.tap(HELPER, "Send photo")
    fail_on(runner, 1)
    await send_album(runner, 1)
    assert not runner.world.services.store.attachments
    assert len(waits(runner)) == 1
    assert PLANTS.t(EN, "line.not_a_photo") in runner.text(HELPER)
    assert (await runner.world.services.tasks.get(item.occurrence_id)).state is TaskState.open


async def test_the_working_line_on_a_ukrainian_sheet_is_ukrainian(runner: Runner) -> None:
    await to_ukrainian(runner, "anna")
    gate = asyncio.Event()
    bridge_comparison(runner, gate)
    await runner.sheet("basil", TaskKind.photo_request)
    await runner.tap(HELPER, COPY.t(UK, "btn.send_photo").lstrip("📷 "))
    runner.h.session.photo(HELPER)
    for _ in range(40):
        await asyncio.sleep(0.02)
    runner.h.clock.advance(timedelta(seconds=2))
    await asyncio.sleep(0.1)
    text = runner.text(HELPER)
    assert "Працюю…" in text and WORKING_LINE not in text
    gate.set()
    await runner.h.pump()


async def test_a_sheet_with_very_long_comparison_text_fits_one_message(runner: Runner) -> None:
    item = await runner.item("basil", TaskKind.photo_request)
    await runner.world.services.tasks.cancel(
        runner.actor("alex", Role.admin), item.occurrence_id, reason="test"
    )
    rt = runtime(runner)
    for outcome in ("worse", "inconclusive"):
        rt.mem.photos[(HELPER, item.occurrence_id)] = PhotoResult(
            outcome, "Leaf & stem " * 400, "Retake <now> " * 400
        )
        c = await make_ctx(rt, runner.actor("anna"))
        view = await render_sheet(c, HELPER, item.occurrence_id, surface="page", notice="n" * 100)
        assert rendered_length(view.text) <= MESSAGE_LIMIT - NOTICE_RESERVE + 100
        assert "Leaf" in view.text
        if outcome == "inconclusive":
            assert "Retake" in view.text and "…" in view.text


async def test_the_stale_notice_for_clay_pebbles_names_the_reservoir_not_the_soil() -> None:
    changed = AdviceChanged(current_action=DecisionAction.check_first, evidence=())
    medium = GrowingMedium.clay_pebbles_reservoir
    assert "reservoir" in stale_changed(changed, EN, medium).text
    assert "soil" not in stale_changed(changed, EN, medium).text
    assert "резервуар" in stale_changed(changed, UK, medium).text
    assert "ґрунт" not in stale_changed(changed, UK, medium).text
    assert "soil" in stale_changed(changed, EN, GrowingMedium.soil).text  # others unchanged


async def test_a_refill_sheet_words_the_forced_and_the_too_buttons_as_refills(
    runner: Runner,
) -> None:
    item = await runner.sheet("pothos_reservoir", TaskKind.refill)
    occ = await runner.world.services.tasks.get(item.occurrence_id)
    assert already_watered(occ, 1, EN).label == COPY.t(EN, "btn.already_refilled")
    assert "refilled" in already_watered(occ, 1, EN).label
    assert "долито" in already_watered(occ, 1, UK).label
    await runner.world.services.care.log_care(
        runner.actor("alex", Role.admin), item.plant_id, CareInput(kind=CareKind.refill)
    )
    await runner.tap(HELPER, "Refilled", emit=False)
    labels = runner.labels(HELPER)
    assert any("I refilled it too" in x for x in labels)
    assert not any("watered" in x for x in labels)


async def advice_occurrence(runner: Runner, kind: TaskKind, text: str) -> Any:
    occ = await runner.world.services.tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=runner.plant("basil"),
            kind=kind,
            origin=TaskOrigin.seasonal_advice,
            due_on=runner.h.world.services.store.today(),
            earliest_on=runner.h.world.services.store.today(),
            latest_on=runner.h.world.services.store.today(),
            idempotency_key=f"q7b:{kind.value}",
            payload={"text": "From March this spot gets brighter light."},
        ),
    )
    return occ


async def test_a_seasonal_tip_sheet_shows_its_sentence_in_the_readers_language(
    runner: Runner,
) -> None:
    await to_ukrainian(runner, "anna")
    translations = cast(Any, runner.h.ai).translations
    sentence = "From March this spot gets brighter light."
    translations.stored[(UK, sentence)] = "З березня це місце отримує більше світла."
    for kind in (TaskKind.seasonal_advice, TaskKind.risk_fix):
        occ = await advice_occurrence(runner, kind, sentence)
        rt = runtime(runner)
        english = await make_ctx(rt, runner.actor("alex", Role.admin))
        ukrainian = await make_ctx(rt, runner.actor("anna"))
        assert sentence in (await render_sheet(english, ADMIN, occ.id, surface="page")).text
        shown = (await render_sheet(ukrainian, HELPER, occ.id, surface="page")).text
        assert "З березня це місце отримує більше світла." in shown


async def test_the_send_the_photo_line_goes_when_the_wait_has_run_out(runner: Runner) -> None:
    item = await runner.sheet("basil", TaskKind.photo_request)
    await runner.tap(HELPER, "Send photo")
    line = COPY.t(EN, "line.send_photo")
    rt = runtime(runner)
    c = await make_ctx(rt, runner.actor("anna"))
    assert line in (await render_sheet(c, HELPER, item.occurrence_id, surface="page")).text
    runner.h.clock.advance(timedelta(minutes=20))
    assert line not in (await render_sheet(c, HELPER, item.occurrence_id, surface="page")).text

"""Cadence questions in the care message (care-rules.md 7.11): asked once, answered through the Engine."""

from __future__ import annotations

from typing import Any

import pytest

from plantnurse.bot.ui.text import MESSAGE_LIMIT, rendered_length
from plantnurse.domain.enums import ActorKind, ChoreCadence, Role, TaskKind, TaskState
from plantnurse.domain.errors import NotFound, PermissionDenied, ValidationFailed
from plantnurse.domain.nudges import CadenceQuestion
from plantnurse.domain.services import PlantFactsUpdate
from tests.bot.nudges.conftest import ADMIN, HELPER, Runner
from tests.bot.nudges.test_paging import long_items, pages_of
from tests.bot.plants.test_chores import open_screen

ASK = "Rotate (Fern) was left 3 times. Keep it, do it half as often, or stop it for this plant?"


def question(runner: Runner, plant: str, kind: TaskKind = TaskKind.rotate) -> CadenceQuestion:
    return CadenceQuestion(plant_id=runner.plant(plant), kind=kind)


async def send(runner: Runner, *questions: CadenceQuestion, items: int = 1) -> Any:
    found = [await runner.item(k) for k in ("fern", "aloe", "basil")[:items]]
    content = await runner.care_content(found, cadence_questions=questions)
    nudge = await runner.create(content, ["alex", "anna"])
    await runner.release()
    return nudge


def cadences(runner: Runner) -> dict[Any, ChoreCadence]:
    return dict(runner.world.engine.cadences)


async def test_the_question_comes_after_the_walk_with_three_buttons(runner: Runner) -> None:
    await send(runner, question(runner, "fern"))
    text = runner.text(HELPER)
    assert ASK in text
    assert text.index("Fern</b>") < text.index(ASK)  # after the room walk
    labels = runner.labels(HELPER)
    assert {"Keep", "Half as often", "Stop for this plant"} <= set(labels)
    for button in runner.h.buttons(HELPER):
        assert button.callback_data is None or len(button.callback_data.encode()) <= 64


@pytest.mark.parametrize(
    ("label", "cadence", "said"),
    [
        ("Half as often", ChoreCadence.half, "Rotate (Fern): half as often."),
        ("Stop for this plant", ChoreCadence.stopped, "Rotate (Fern): stopped for this plant."),
        ("Keep", None, "Rotate (Fern): keeping it."),
    ],
)
async def test_an_answer_goes_to_the_engine_and_replaces_the_buttons_in_every_copy(
    runner: Runner, label: str, cadence: ChoreCadence | None, said: str
) -> None:
    await send(runner, question(runner, "fern"))
    await runner.tap(HELPER, label)
    assert said in runner.text(HELPER) and ASK not in runner.text(HELPER)
    assert not {"Keep", "Half as often", "Stop for this plant"} & set(runner.labels(HELPER))
    assert said in runner.text(ADMIN)  # the other member's copy shows it too
    expected = {} if cadence is None else {(runner.plant("fern"), TaskKind.rotate): cadence}
    assert cadences(runner) == expected


async def test_stop_withdraws_the_open_chore(runner: Runner) -> None:
    chore = await runner.item("fern", TaskKind.rotate)
    content = await runner.care_content([chore], cadence_questions=(question(runner, "fern"),))
    await runner.create(content, ["anna"])
    await runner.release()
    await runner.tap(HELPER, "Stop for this plant")
    assert (
        await runner.world.services.tasks.get(chore.occurrence_id)
    ).state is TaskState.superseded


async def test_a_repeat_or_stale_tap_changes_nothing_and_says_so(runner: Runner) -> None:
    await send(runner, question(runner, "fern"))
    before = {b.text: b.callback_data for b in runner.h.buttons(HELPER)}
    message = runner.h.screen(HELPER).message_id
    await runner.tap(HELPER, "Half as often")
    await runner.tap_data(HELPER, message, before["Half as often"] or "")  # a repeat
    assert "already answered" in runner.text(HELPER)
    await runner.tap_data(
        ADMIN, runner.h.screen(ADMIN).message_id, before["Stop for this plant"] or ""
    )
    assert "already answered" in runner.text(ADMIN) and "half as often" in runner.text(ADMIN)
    assert cadences(runner) == {(runner.plant("fern"), TaskKind.rotate): ChoreCadence.half}


async def test_two_questions_are_told_apart_and_answered_one_by_one(runner: Runner) -> None:
    await send(
        runner,
        question(runner, "fern"),
        question(runner, "aloe", TaskKind.clean_leaves),
        items=2,
    )
    text = runner.text(HELPER)
    assert "Q1 " in text and "Q2 " in text and text.count("was left 3 times") == 2
    assert "Clean leaves (Aloe)" in text or "Clean leaves (" in text
    await runner.tap(HELPER, "Q2 Stop for this plant")
    text = runner.text(HELPER)
    assert text.count("was left 3 times") == 1 and "stopped for this plant." in text
    assert any(label.startswith("Q1 ") for label in runner.labels(HELPER))
    assert not any(label.startswith("Q2 ") for label in runner.labels(HELPER))
    await runner.tap(HELPER, "Q1 Half as often")
    assert "was left 3 times" not in runner.text(HELPER)
    assert len(cadences(runner)) == 2


async def test_paging_holds_with_questions_and_they_sit_on_the_last_page(runner: Runner) -> None:
    items = await long_items(runner, 28)
    content = await runner.care_content(
        items,
        cadence_questions=(question(runner, "fern"), question(runner, "aloe", TaskKind.mist)),
    )
    await runner.create(content, ["anna"])
    await runner.release()
    pages = pages_of(runner, HELPER)
    assert len(pages) > 1
    assert all(rendered_length(p.text) <= MESSAGE_LIMIT for p in pages)
    assert [p for p in pages if "was left 3 times" in p.text] == [pages[-1]]
    assert pages[-1].text.count("was left 3 times") == 2
    await runner.tap(HELPER, "Q1 Keep")  # the answered form still fits
    await runner.tap(HELPER, "Q2 Stop for this plant")
    assert all(rendered_length(p.text) <= MESSAGE_LIMIT for p in pages_of(runner, HELPER))


@pytest.mark.parametrize(
    ("error", "line"),
    [
        (PermissionDenied("set_chore_cadence", ActorKind.system), "You cannot do that here."),
        (NotFound("plant", 1), "That plant is no longer here."),
        (ValidationFailed("kind", "not_a_chore"), "That chore cannot be changed."),
    ],
)
async def test_a_refused_call_shows_a_plain_line_and_the_question_stays(
    runner: Runner, error: Exception, line: str
) -> None:
    await send(runner, question(runner, "fern"))

    async def refuse(*_a: Any, **_k: Any) -> None:
        raise error

    runner.world.engine.set_chore_cadence = refuse
    await runner.tap(HELPER, "Half as often")
    assert line in runner.text(HELPER) and ASK in runner.text(HELPER)
    assert "Traceback" not in runner.text(HELPER)


async def test_a_question_about_an_archived_plant_is_left_out(runner: Runner) -> None:
    item = await runner.item("aloe")
    await runner.world.services.inventory.archive(
        runner.actor("alex", Role.admin), runner.plant("fern")
    )
    content = await runner.care_content([item], cadence_questions=(question(runner, "fern"),))
    await runner.create(content, ["anna"])
    await runner.release()
    assert "was left 3 times" not in runner.text(HELPER)
    assert "Keep" not in runner.labels(HELPER)


async def test_questions_that_do_not_fit_get_a_page_of_their_own(
    runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def huge(*_a: Any, **_k: Any) -> int:
        return MESSAGE_LIMIT - 400  # as if the questions were long: no item page has room for them

    monkeypatch.setattr("plantnurse.bot.nudges.sink.questions_size", huge)
    items = await long_items(runner, 6)
    content = await runner.care_content(items, cadence_questions=(question(runner, "fern"),))
    nudge = await runner.create(content, ["anna"])
    await runner.release()
    stored = await runner.world.nudges.pages(nudge.id)
    assert stored[-1].occurrence_ids == () and ASK in pages_of(runner, HELPER)[-1].text
    assert sorted(o for p in stored for o in p.occurrence_ids) == sorted(
        i.occurrence_id for i in items
    )


async def test_a_nickname_with_markup_is_escaped_on_every_chores_surface(runner: Runner) -> None:
    raw, safe = "A<b>&Co", "A&lt;b&gt;&amp;Co"
    admin = runner.actor("alex", Role.admin)
    await runner.world.services.inventory.update_facts(
        admin, runner.plant("fern"), PlantFactsUpdate(nickname=raw)
    )
    await runner.world.engine.set_chore_cadence(
        admin, runner.plant("fern"), TaskKind.rotate, ChoreCadence.stopped
    )
    await send(runner, question(runner, "fern"))
    assert f"Rotate ({safe}) was left 3 times." in runner.text(HELPER)
    await runner.tap(HELPER, "Half as often")  # the answered line is escaped too
    assert f"Rotate ({safe}): half as often." in runner.text(HELPER)
    for code in ("cc", "pco"):  # the card, then Edit, Chores
        await open_screen(runner.h, code, runner.plant("fern"))
        text = runner.text(ADMIN)
        assert safe in text and raw not in text
        assert code != "cc" or "Chores changed: rotate half as often" in text


async def test_a_plant_that_vanished_before_the_tap_shows_the_plain_line(runner: Runner) -> None:
    await send(runner, question(runner, "fern"))

    async def gone(*_a: Any, **_k: Any) -> None:
        raise NotFound("plant", 1)

    runner.world.services.inventory.plant = gone
    await runner.tap(HELPER, "Keep")
    assert "That plant is no longer here." in runner.text(HELPER)
    assert cadences(runner) == {}

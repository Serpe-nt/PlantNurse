"""QA round 6: a first photo, the spend wording, bulk and More, answered cadence questions, notice and label languages."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from typing import Any

from plantnurse.bot.nudges.copy import COPY
from plantnurse.bot.nudges.pages import keep_notice, rerender_pages, show_list
from plantnurse.bot.nudges.sheets import stale_changed
from plantnurse.domain.enums import (
    ChoreCadence,
    DecisionAction,
    GrowingMedium,
    Language,
    PlantStatus,
    Role,
    TaskKind,
    TaskState,
)
from plantnurse.domain.ids import OccurrenceId
from plantnurse.domain.nudges import (
    CadenceQuestion,
    CareMessageContent,
    MoreLink,
    OverdueTroublePayload,
    RoomGroup,
    UrgentAlertContent,
)
from plantnurse.domain.services import AdviceChanged, PlantFactsUpdate
from tests.bot.nudges.conftest import ADMIN, HELPER, Runner
from tests.bot.nudges.test_cadence import ASK, cadences, send
from tests.bot.nudges.test_more import sent
from tests.bot.nudges.test_photo import bridge_comparison
from tests.bot.nudges.test_ukrainian import runtime, to_ukrainian

EN, UK = Language.en, Language.uk


async def test_a_first_photo_says_there_was_nothing_to_compare_in_both_languages(
    runner: Runner,
) -> None:
    bridge_comparison(runner)
    await to_ukrainian(runner, "anna")
    await runner.sheet("basil", TaskKind.photo_request)
    await runner.tap(HELPER, "Надіслати фото")
    runner.h.session.photo(HELPER)
    runner.h.clock.advance(timedelta(seconds=2))
    await runner.h.pump()
    await runner.emit()
    text = runner.text(HELPER)
    assert COPY.t(UK, "photo.first") in text
    assert COPY.t(UK, "photo.inconclusive") not in text
    assert any("ще раз" in label for label in runner.labels(HELPER))  # Retake stays


def test_the_spend_notice_does_not_say_over_when_the_figures_read_the_same() -> None:
    en = COPY.t(EN, "admin.spend", month="2026-12", spend="10.00", threshold="10.00")
    uk = COPY.t(UK, "admin.spend", month="2026-12", spend="10.00", threshold="10.00")
    assert "over" not in en and "reached" in en
    assert "понад" not in uk and "сягнули" in uk


async def test_the_bulk_button_and_its_preview_cover_only_the_waterings_on_the_page(
    runner: Runner,
) -> None:
    shown = [
        await runner.item("aloe"),
        await runner.item("sansevieria"),
        await runner.item("monstera", TaskKind.rotate),
    ]
    behind = await runner.item("monstera", TaskKind.water)
    group = RoomGroup(
        room_id=shown[0].room_id,
        items=tuple(shown),
        more=(MoreLink(plant_id=behind.plant_id, items=(behind,)),),
    )
    content = CareMessageContent(
        local_date=runner.world.services.store.today(),
        weather=None,
        trouble=(),
        rooms=(group,),
        photo_requests=(),
    )
    await runner.create(content, ["alex", "anna"])
    await runner.release()
    await runner.tap(HELPER, "Mark 2 waterings done")
    preview = runner.text(HELPER)
    assert "Mark 2 waterings done?" in preview and "Monstera" not in preview
    await runner.tap(HELPER, "Yes, mark")
    tasks = runner.world.services.tasks
    assert (
        await tasks.get(behind.occurrence_id)
    ).state is TaskState.open  # never shown, not marked
    assert (await tasks.get(shown[0].occurrence_id)).state is TaskState.done


async def test_a_stale_cadence_button_does_not_override_an_answer_given_on_the_chores_screen(
    runner: Runner,
) -> None:
    await send(runner, CadenceQuestion(plant_id=runner.plant("fern"), kind=TaskKind.rotate))
    assert ASK in runner.text(HELPER)
    engine: Any = runner.world.engine
    await engine.set_chore_cadence(
        runner.actor("alex", Role.admin),
        runner.plant("fern"),
        TaskKind.rotate,
        ChoreCadence.stopped,
    )
    await runner.tap(HELPER, "Keep")  # the old button, still on the copy
    assert "already answered" in runner.text(HELPER) and "stopped for this plant" in runner.text(
        HELPER
    )
    assert cadences(runner) == {(runner.plant("fern"), TaskKind.rotate): ChoreCadence.stopped}
    assert not {"Keep", "Half as often"} & set(runner.labels(HELPER))  # the buttons are gone


async def test_a_keep_given_on_the_chores_screen_also_refuses_a_stale_cadence_button(
    runner: Runner,
) -> None:
    await send(runner, CadenceQuestion(plant_id=runner.plant("fern"), kind=TaskKind.rotate))
    engine: Any = runner.world.engine
    await engine.set_chore_cadence(
        runner.actor("alex", Role.admin), runner.plant("fern"), TaskKind.rotate, ChoreCadence.normal
    )
    await runner.tap(HELPER, "Half as often")  # the old button, still on the copy
    assert "already answered" in runner.text(HELPER) and "keeping it" in runner.text(HELPER)
    assert cadences(runner) == {}  # nothing was changed
    assert not {"Keep", "Half as often"} & set(runner.labels(HELPER))


async def test_a_page_notice_is_dropped_when_its_reader_has_changed_language(
    runner: Runner,
) -> None:
    rt = runtime(runner)
    page: Any = SimpleNamespace(chat_id=1, message_id=2)
    anna = runner.actor("anna")
    assert await keep_notice(rt, page, anna, "That button is out of date.") is not None
    assert await keep_notice(rt, page, anna, None) == "That button is out of date."  # same language
    await to_ukrainian(runner, "anna")
    assert await keep_notice(rt, page, anna, None) is None  # not shown in the wrong language
    assert await keep_notice(rt, page, anna, None) is None


async def test_two_cadence_questions_are_labelled_without_latin_letters_for_a_ukrainian_reader(
    runner: Runner,
) -> None:
    await to_ukrainian(runner, "anna")
    await send(
        runner,
        CadenceQuestion(plant_id=runner.plant("fern"), kind=TaskKind.rotate),
        CadenceQuestion(plant_id=runner.plant("aloe"), kind=TaskKind.clean_leaves),
        items=2,
    )
    text = runner.text(HELPER)
    assert "П1 " in text and "П2 " in text and "Q1" not in text
    assert any(label.startswith("П1 ") for label in runner.labels(HELPER))
    assert not any("Q1" in label or "Q2" in label for label in runner.labels(HELPER))
    assert "Q1 " in runner.text(ADMIN)  # English readers keep theirs


async def set_medium(runner: Runner, plant: str, medium: GrowingMedium) -> None:
    await runner.world.services.inventory.update_facts(
        runner.actor("alex", Role.admin), runner.plant(plant), PlantFactsUpdate(medium=medium)
    )


async def test_a_bark_plants_check_says_bark_in_the_sheet_the_list_and_the_stale_line(
    runner: Runner,
) -> None:
    await set_medium(runner, "fern", GrowingMedium.bark)
    await runner.sheet("fern", TaskKind.check)
    first = runner.text(HELPER).split("\n")[0]
    assert "Check the bark" in first and "soil" not in first
    stale = stale_changed(AdviceChanged(current_action=DecisionAction.check_first, evidence=()), EN)
    bark = stale_changed(
        AdviceChanged(current_action=DecisionAction.check_first, evidence=()),
        EN,
        GrowingMedium.bark,
    )
    assert "Check the soil first" in stale.text and "Check the bark first" in bark.text


async def test_a_bark_plants_check_line_on_the_page_says_bark_and_a_soil_plants_does_not(
    runner: Runner,
) -> None:
    await set_medium(runner, "fern", GrowingMedium.bark)
    items = [await runner.item("fern", TaskKind.check), await runner.item("aloe", TaskKind.check)]
    await runner.create(await runner.care_content(items), ["alex", "anna"])
    await runner.release()
    lines = runner.text(HELPER).split("\n")
    fern = next(line for line in lines if "Fern" in line)
    aloe = next(line for line in lines if "Aloe" in line)
    assert "check the bark first" in fern and "soil" not in fern
    assert "check the soil first" in aloe and "bark" not in aloe  # soil is unchanged


async def test_a_bark_plants_check_in_ukrainian_says_bark(runner: Runner) -> None:
    await to_ukrainian(runner, "anna")
    await set_medium(runner, "fern", GrowingMedium.bark)
    await runner.sheet("fern", TaskKind.check)
    first = runner.text(HELPER).split("\n")[0]
    assert "Перевірити кору" in first and "ґрунт" not in first
    assert COPY.t(UK, "phrase.check_bark", short="x") == "спершу перевірити кору: x"
    assert COPY.t(UK, "phrase.check", short="x") == "спершу перевірити ґрунт: x"


async def test_a_notice_kept_from_the_open_list_goes_when_a_purge_closes_it(
    runner: Runner,
) -> None:
    await sent(runner)
    await runner.tap(HELPER, "More for Monstera")
    await runner.tap(HELPER, "Clean the leaves")
    await runner.tap(HELPER, "Done")
    await runner.tap(HELPER, "Undo clean the leaves")
    assert "Undone." in runner.text(HELPER)
    await runner.world.services.inventory.purge(
        runner.actor("alex", Role.admin), runner.plant("monstera")
    )
    pages = [(p, frozenset[OccurrenceId]()) for p in runner.world.nudges.pages_rows]
    await runner.pumped(rerender_pages(runtime(runner), pages))  # the redraw a change causes
    await runner.emit()
    text = runner.text(HELPER)
    assert "Undone." not in text and "More for" not in text
    assert "← Back" not in runner.labels(HELPER)


async def overdue_alert(runner: Runner, plant: str) -> None:
    item = await runner.item(plant, TaskKind.check, days_late=2)
    now = runner.h.clock.now()
    await runner.create(
        UrgentAlertContent(
            key=f"overdue_trouble:q6:{plant}",
            plant_ids=(runner.plant(plant),),
            payload=OverdueTroublePayload(
                occurrence_id=item.occurrence_id,
                task_kind=TaskKind.check,
                original_latest_on=now.date(),
                status=PlantStatus.stressed,
            ),
            raised_at=now,
        ),
        ["anna"],
        plant_id=runner.plant(plant),
    )
    await runner.release()


async def test_an_overdue_alert_button_names_the_bark_and_a_soil_plants_is_unchanged(
    runner: Runner,
) -> None:
    await set_medium(runner, "fern", GrowingMedium.bark)
    await overdue_alert(runner, "fern")
    assert "Check the bark · open the task" in runner.labels(HELPER)
    await overdue_alert(runner, "aloe")
    assert "Check the soil · open the task" in runner.labels(HELPER)


async def test_the_undo_button_of_a_done_bark_check_says_bark(runner: Runner) -> None:
    check = await runner.item("orchid", TaskKind.check)  # an orchid grows in bark
    shown = await runner.item("aloe")
    group = RoomGroup(
        room_id=shown.room_id,
        items=(shown,),
        more=(MoreLink(plant_id=check.plant_id, items=(check,)),),
    )
    content = CareMessageContent(
        local_date=runner.world.services.store.today(),
        weather=None,
        trouble=(),
        rooms=(group,),
        photo_requests=(),
    )
    await runner.create(content, ["anna"])
    await runner.release()
    await runner.tap(HELPER, "More for Orchid")
    assert "👆 Check the bark" in runner.labels(HELPER)
    await runner.tap(HELPER, "Check the bark")
    wording = await runner.world.advisor.check_wording(check.plant_id)
    assert wording is not None
    await runner.tap(HELPER, wording.answers[0].label)
    await runner.tap(HELPER, "Back to the list")
    assert "↩ Undo check the bark" in runner.labels(HELPER)


async def test_a_check_without_wording_names_the_medium_in_both_languages(
    runner: Runner,
) -> None:
    async def none(*_a: Any, **_k: Any) -> None:
        return None

    runner.world.advisor.check_wording = none
    await set_medium(runner, "fern", GrowingMedium.bark)
    await to_ukrainian(runner, "anna")
    items = [await runner.item("fern", TaskKind.check), await runner.item("aloe", TaskKind.check)]
    await runner.create(await runner.care_content(items), ["alex", "anna"])
    await runner.release()
    for uid, bark, soil in (
        (ADMIN, "check the bark first: bark", "check the soil first: soil"),
        (HELPER, "спершу перевірити кору: кора", "спершу перевірити ґрунт: ґрунт"),
    ):
        lines = runner.text(uid).split("\n")
        assert bark in next(line for line in lines if "Fern" in line)
        assert soil in next(line for line in lines if "Aloe" in line)


async def test_the_ukrainian_page_line_and_stale_line_of_a_bark_check_say_bark(
    runner: Runner,
) -> None:
    await to_ukrainian(runner, "anna")
    await set_medium(runner, "fern", GrowingMedium.bark)
    await runner.create(
        await runner.care_content([await runner.item("fern", TaskKind.check)]), ["anna"]
    )
    await runner.release()
    line = next(x for x in runner.text(HELPER).split("\n") if "Fern" in x)
    assert "перевірити кору" in line and "ґрунт" not in line
    changed = AdviceChanged(current_action=DecisionAction.check_first, evidence=())
    stale = stale_changed(changed, UK, GrowingMedium.bark).text
    assert "перевірити кору" in stale and "ґрунт" not in stale
    assert "перевірити ґрунт" in stale_changed(changed, UK).text  # soil is unchanged


async def test_a_fresh_notice_survives_the_purge_that_closes_the_list(runner: Runner) -> None:
    await sent(runner)
    await runner.tap(HELPER, "More for Monstera")
    await runner.tap(HELPER, "Clean the leaves")
    await runner.tap(HELPER, "Done")
    await runner.tap(HELPER, "Undo clean the leaves")  # leaves "Undone." kept on the page
    await runner.world.services.inventory.purge(
        runner.actor("alex", Role.admin), runner.plant("monstera")
    )
    page = next(p for p in runner.world.nudges.pages_rows if p.member_id == runner.member("anna"))
    await runner.pumped(
        show_list(runtime(runner), page, runner.actor("anna"), notice="Fresh news.")
    )
    await runner.emit()
    text = runner.text(HELPER)
    assert "Fresh news." in text and "Undone." not in text
    assert "More for" not in text and "← Back" not in runner.labels(HELPER)

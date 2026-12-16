"""QA round 6: the card's Next mark follows the advice; Ukrainian Today dates; bark checks are not soil checks."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from plantnurse.bot.ui.copy import action_word, task_in_sentence, task_word
from plantnurse.bot.ui.theme import ACTION_MARK
from plantnurse.domain.actor import SYSTEM, member_actor
from plantnurse.domain.enums import DecisionAction, GrowingMedium, Language, TaskKind, TaskOrigin
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import NewOccurrence, PlantFactsUpdate
from tests.bot.conftest import ADMIN, Harness
from tests.bot.framework.test_navigation import PKG


async def start(h: Harness) -> None:
    h.session.text(ADMIN, "/start")
    await h.pump()


@pytest.mark.parametrize("action", list(DecisionAction))
async def test_the_cards_next_line_wears_the_mark_of_its_advice(
    make_harness: Any, action: DecisionAction
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    real = h.world.engine.guarded_advice

    async def forced(plant_id: Any, *, lang: Language = Language.en) -> Any:
        return (await real(plant_id)).model_copy(update={"action": action})

    h.world.engine.guarded_advice = forced  # type: ignore[method-assign]
    await start(h)
    await h.tap_and_pump(ADMIN, "Plants")
    await h.tap_and_pump(ADMIN, "Fern")
    text = h.screen(ADMIN).text
    assert f"{ACTION_MARK[action]} <b>Next:</b>" in text
    if action is not DecisionAction.water:
        assert "💧 <b>Next:</b>" not in text


async def test_an_overdue_task_in_ukrainian_puts_the_date_in_the_genitive(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    member = await h.world.services.users.member_by_telegram_id(ADMIN)
    assert member is not None
    await h.world.services.users.set_language(member_actor(member.id, member.role), Language.uk)
    await h.make_due("aloe", days_late=2)
    late = h.clock.now().astimezone(ZoneInfo("Europe/Berlin")).date() - timedelta(days=2)
    await start(h)
    await h.tap_and_pump(ADMIN, "Сьогодні")
    text = h.screen(ADMIN).text
    assert f"прострочено з {late.day} " in text
    assert "прострочено з " + late.strftime("%a") not in text  # no weekday abbreviation after "з"


async def test_english_overdue_keeps_the_weekday_date(make_harness: Any) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    await h.make_due("aloe", days_late=2)
    late = h.clock.now().astimezone(ZoneInfo("Europe/Berlin")).date() - timedelta(days=2)
    await start(h)
    await h.tap_and_pump(ADMIN, "Today")
    assert f"overdue since {late:%a} {late.day} {late:%b}" in h.screen(ADMIN).text


@pytest.mark.parametrize("lang", list(Language))
def test_a_bark_check_does_not_say_soil(lang: Language) -> None:
    soil = {Language.en: "soil", Language.uk: "ґрунт"}[lang]
    bark = GrowingMedium.bark
    assert soil in task_word(lang, TaskKind.check)  # soil and unknown keep the soil words
    assert soil in task_word(lang, TaskKind.check, GrowingMedium.unknown)
    for text in (
        task_word(lang, TaskKind.check, bark),
        task_in_sentence(lang, TaskKind.check, bark),
        action_word(lang, DecisionAction.check_first, bark),
    ):
        assert soil not in text.lower()
    assert task_word(lang, TaskKind.water, bark) == task_word(lang, TaskKind.water)


async def test_a_bark_plants_check_reads_bark_on_today_in_both_languages(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    admin = await h.world.admin()
    await h.world.services.inventory.update_facts(
        admin, PlantId(h.ids["fern"]), PlantFactsUpdate(medium=GrowingMedium.bark)
    )
    await h.make_due("fern", TaskKind.check)
    await start(h)
    await h.tap_and_pump(ADMIN, "Today")
    text = h.screen(ADMIN).text
    assert "Check the bark" in text and "Check the soil" not in text
    member = await h.world.services.users.member_by_telegram_id(ADMIN)
    assert member is not None
    await h.world.services.users.set_language(member_actor(member.id, member.role), Language.uk)
    await h.tap_and_pump(ADMIN, "📅")  # the old screen's button; the redraw is in Ukrainian
    assert "Перевірити кору" in h.screen(ADMIN).text


async def test_the_upcoming_and_plants_lists_say_bark_for_a_bark_plants_next_check(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    admin = await h.world.admin()
    await h.world.services.inventory.update_facts(
        admin, PlantId(h.ids["fern"]), PlantFactsUpdate(medium=GrowingMedium.bark)
    )
    tomorrow = h.clock.now().astimezone(ZoneInfo("Europe/Berlin")).date() + timedelta(days=1)
    await h.world.services.tasks.create(  # not due today: it is the plant's next action
        SYSTEM,
        NewOccurrence(
            plant_id=PlantId(h.ids["fern"]),
            kind=TaskKind.check,
            origin=TaskOrigin.recurrence,
            due_on=tomorrow,
            earliest_on=tomorrow,
            latest_on=tomorrow,
            idempotency_key="test:fern:bark-check",
        ),
    )
    member = await h.world.services.users.member_by_telegram_id(ADMIN)
    assert member is not None
    for lang, bark, soil, today, plants in (
        (Language.en, "Check the bark", "Check the soil", "Today", "Plants"),
        (Language.uk, "Перевірити кору", "Перевірити ґрунт", "Сьогодні", "Рослини"),
    ):
        await h.world.services.users.set_language(member_actor(member.id, member.role), lang)
        await start(h)
        await h.tap_and_pump(ADMIN, today)
        assert f"Fern: {bark}" in h.screen(ADMIN).text and soil not in h.screen(ADMIN).text
        await h.tap_and_pump(ADMIN, "🏠")
        await h.tap_and_pump(ADMIN, plants)
        assert bark in h.screen(ADMIN).text and soil not in h.screen(ADMIN).text

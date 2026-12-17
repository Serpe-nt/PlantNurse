"""QA round 8, batch A2-2: suggested chores count from today; the card's next date is the task's date."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from plantnurse.domain.actor import SYSTEM, member_actor
from plantnurse.domain.engine import ExtraTask
from plantnurse.domain.enums import Language, TaskKind, TaskOrigin
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import NewOccurrence
from plantnurse.i18n import fmt_date
from tests.bot.conftest import ADMIN, Harness
from tests.bot.screens.test_health_lines import card


async def with_decision(h: Harness, due_in_days: int, made_days_ago: int) -> None:
    plant = PlantId(h.ids["fern"])
    decision = await h.world.engine.evaluate_now(plant)
    made = decision.local_date - timedelta(days=made_days_ago)

    async def current(plant_id: Any, today: Any) -> Any:
        return decision.model_copy(
            update={
                "local_date": made,
                "extra_tasks": (
                    ExtraTask(kind=TaskKind.rotate, due_in_days=due_in_days, note="x"),
                ),
            }
        )

    h.world.engine.decisions.current = current  # type: ignore[method-assign,assignment]


@pytest.mark.parametrize(
    ("lang", "due", "ago", "expected", "absent"),
    [
        (Language.en, 0, 0, "rotate today.", "0 days"),  # B22: due today
        (Language.uk, 0, 0, "сьогодні.", "0 днів"),
        (Language.en, 3, 2, "rotate in 1 day.", "in 3 days"),  # B24: counted from today
        (Language.en, 3, 5, "rotate today.", "in 3 days"),  # the date has passed
    ],
)
async def test_a_suggested_chore_counts_from_today(
    make_harness: Any, lang: Language, due: int, ago: int, expected: str, absent: str
) -> None:
    h: Harness = await make_harness()
    member = await h.world.services.users.member_by_telegram_id(ADMIN)
    assert member is not None
    await h.world.services.users.set_language(member_actor(member.id, member.role), lang)
    await with_decision(h, due, ago)
    h.session.text(ADMIN, "/start")
    await h.pump()
    await h.tap_and_pump(ADMIN, {Language.en: "Plants", Language.uk: "Рослини"}[lang])
    await h.tap_and_pump(ADMIN, "Fern")
    text = h.screen(ADMIN).text
    assert expected in text and absent not in text, text


async def test_the_card_next_date_is_the_open_tasks_date(harness: Harness) -> None:  # B23
    h = harness
    plant = PlantId(h.ids["fern"])
    advised = (await h.world.engine.guarded_advice(plant)).next_on
    today = h.clock.now().astimezone(ZoneInfo("Europe/Berlin")).date()
    due = today + timedelta(days=5)
    assert advised != due
    await h.world.services.tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=plant,
            kind=TaskKind.water,
            origin=TaskOrigin.recurrence,
            due_on=due,
            earliest_on=due,
            latest_on=due,
            idempotency_key="qa8:fern:water",
        ),
    )
    text = await card(h, "Fern")
    line = next(x for x in text.splitlines() if "Next:" in x)
    assert fmt_date(Language.en, due) in line and "(estimate)" not in line, line

"""QA round 3 choices: a cadence question nobody answered is asked again (care-rules.md 7.11).

One plant's rotate chore is ignored until it lapses: the question is delivered to both members and left
unanswered. The chore is ignored until it lapses again and the question comes in a later delivered care
message. A member answers Keep through the bot; the chore lapses a third time and no question appears.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date, timedelta

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    DeliveryState,
    NudgeKind,
    NudgeState,
    TaskKind,
    TaskOrigin,
    TaskResponse,
)
from plantnurse.domain.ids import OperationId, PlantId
from plantnurse.domain.nudges import CadenceQuestion, CareMessageContent, NudgeStore
from plantnurse.domain.services import CompletionInput, NewOccurrence
from plantnurse.engine.care_windows.cadence import Cadences
from tests.e2e.care_nudges.helpers_1 import run_day, trim_jobs
from tests.e2e.care_nudges.helpers_2 import world
from tests.e2e.harness import Harness

DAY = timedelta(days=1)
PLANT = "monstera"
ROTATE_INTERVAL = 14
OTHER_CHORES = (
    TaskKind.clean_leaves,
    TaskKind.pest_check,
    TaskKind.repot_check,
    TaskKind.mist,
    TaskKind.feed,
    TaskKind.humidity_care,
)


async def do_other_chores(h: Harness, day: date) -> None:
    """The household keeps up every other chore, so only the rotate chore is ignored."""
    who = await h.actor_of(h.alex)
    for occ in await h.services.tasks.open_all():
        if occ.kind in OTHER_CHORES and occ.due_on <= day:
            plant = await h.services.inventory.plant(occ.plant_id)
            await h.services.tasks.complete(
                who,
                occ.id,
                plant.care_state_revision,
                CompletionInput(
                    response=TaskResponse.nothing_found
                    if occ.kind in (TaskKind.pest_check, TaskKind.repot_check)
                    else TaskResponse.done
                ),
                operation_id=OperationId(f"qa3-reask:{occ.id}"),
            )


async def question_of(h: Harness, day: date, plant: PlantId) -> tuple[CadenceQuestion, int] | None:
    """The rotate question a delivered care message of this day carried (and its place), checking that
    both members got that message."""
    store = h.container.get(NudgeStore)
    for nudge in await store.nudges_on(day, NudgeKind.care_message):
        if nudge.state is not NudgeState.released or not isinstance(
            nudge.content, CareMessageContent
        ):
            continue
        for place, q in enumerate(nudge.content.cadence_questions):
            if q.plant_id == plant and q.kind is TaskKind.rotate:
                deliveries = await store.deliveries(nudge.id)
                assert sorted(d.member_id for d in deliveries) == sorted(
                    [h.ids["alex"], h.ids["anna"]]
                )
                assert all(d.state is DeliveryState.sent for d in deliveries), day
                return q, place
    return None


async def run_until_asked(
    h: Harness, plant: PlantId, first: date, last: date
) -> tuple[date, CadenceQuestion, int] | None:
    """Run each day of the range: the first day a delivered message asks the rotate question."""
    day = first
    while day <= last:
        await run_day(h, day)
        found = await question_of(h, day, plant)
        await do_other_chores(h, day)
        h.clock.advance(timedelta(seconds=30))  # past the render queue window
        await h.settle()
        if found is not None:
            return day, found[0], found[1]
        day += DAY
    return None


async def test_a_question_nobody_answered_is_asked_again_until_a_member_answers(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with world(e2e_factory, (PLANT,)) as h:
        trim_jobs(h, "care.monthly_report", "weather.sync", "light.yesterday", "care.daily")
        cadences = Cadences(h.container)
        plant = PlantId(h.ids[PLANT])
        start = h.clock.now().astimezone(h.local(0).tzinfo).date()
        rotate = await h.services.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=plant,
                kind=TaskKind.rotate,
                origin=TaskOrigin.recurrence,
                due_on=start - 3 * DAY,
                earliest_on=start - 4 * DAY,
                latest_on=start - 2 * DAY,
                idempotency_key="qa3-reask:rotate",
            ),
        )

        # 1: the chore lapses; the question reaches both members and nobody answers
        first = await run_until_asked(h, plant, start + DAY, start + 10 * DAY)
        assert first is not None, "the chore never lapsed"
        day_1, question, _ = first
        assert not await cadences.chosen(plant, TaskKind.rotate)
        assert question.kind is TaskKind.rotate
        moved_1 = (await h.services.tasks.get(rotate.id)).due_on
        assert moved_1 > day_1  # the lapse re-dated it a full interval on

        # 2: ignored again until it lapses again: the question is in a later delivered message
        second = await run_until_asked(h, plant, day_1 + DAY, day_1 + (ROTATE_INTERVAL + 12) * DAY)
        assert second is not None, "the question was not asked again"
        day_2, _, place = second
        assert day_2 > day_1 + (ROTATE_INTERVAL - 1) * DAY
        assert not await cadences.chosen(plant, TaskKind.rotate)
        moved_2 = (await h.services.tasks.get(rotate.id)).due_on
        assert moved_2 > moved_1

        # 3: Keep through the bot, on the page of that message
        label = "Keep" if place == 0 and await _alone(h, day_2) else f"Q{place + 1} Keep"
        for page in await h.care_message_pages(h.alex, day_2):
            if any(b.text == label for b in h.alex.buttons(page)):
                await h.alex.tap(page, label)
                break
        else:
            raise AssertionError("no page shows the question")
        assert await cadences.chosen(plant, TaskKind.rotate)
        assert (plant, TaskKind.rotate) not in await cadences.pending()
        assert await h.container.get(Engine).chore_cadences(plant) == {}  # Keep: normal

        # 4: it lapses a third time and nothing is asked
        for _ in range(ROTATE_INTERVAL + 12):
            day_2 += DAY
            await run_day(h, day_2)
            assert await question_of(h, day_2, plant) is None, day_2
            await do_other_chores(h, day_2)
            h.clock.advance(timedelta(seconds=30))
            await h.settle()
        assert (await h.services.tasks.get(rotate.id)).due_on > moved_2  # it lapsed again
        assert (plant, TaskKind.rotate) not in await cadences.pending()
        h.assert_private_only()


async def _alone(h: Harness, day: date) -> bool:
    store = h.container.get(NudgeStore)
    for nudge in await store.nudges_on(day, NudgeKind.care_message):
        if isinstance(nudge.content, CareMessageContent):
            return len(nudge.content.cadence_questions) == 1
    return False

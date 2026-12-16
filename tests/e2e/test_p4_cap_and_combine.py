"""P4: one plant with seven items due on one day shows three and a More button; neighbouring care days combine.

Real engine, services and bot sink. The first test is the owner's case (nudges.md section 3 rule 11); the second
is the combined care day (care-rules.md section 7 rule 2): two average plants (a pot and a reservoir) due a day apart get one care message.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date, timedelta

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    DecisionAction,
    NudgeState,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.ids import OperationId, PlantId
from plantnurse.domain.nudges import CareMessageContent
from plantnurse.domain.services import CompletionInput, NewOccurrence
from tests.e2e.care_nudges.helpers_1 import (
    canonical_species,
    run_day,
    set_aside_questions,
    trim_jobs,
)
from tests.e2e.care_nudges.helpers_2 import seed_healthy, world
from tests.e2e.harness import Harness
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import decision_output
from tests.fakes.household import seed_cycles

DAY1, DAY2 = date(2026, 12, 1), date(2026, 12, 2)
DAY = timedelta(days=1)
CHORES = (
    TaskKind.rotate,
    TaskKind.clean_leaves,
    TaskKind.pest_check,
    TaskKind.repot_check,
)


async def test_one_plant_with_seven_items_due_shows_three_and_a_more_button(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with e2e_factory(load=False) as h:
        alex, anna = h.alex, h.anna
        await canonical_species(h, ["Monstera"])
        h.ai.script(
            "daily_decision",
            ok(decision_output(action=DecisionAction.water, review_in_days=1)),
            repeat=True,
        )
        ids = await h.load_household(only=["monstera"])
        monstera = PlantId(ids["monstera"])
        await seed_cycles(h.services, "monstera", 3, 7, h.clock.now() - 7 * DAY, clock=h.clock)
        await h.advance_to(h.local(DAY2, 6, 30))
        await set_aside_questions(h, chores=True)
        made: dict[TaskKind, int] = {}
        for kind, origin in (
            (TaskKind.check, TaskOrigin.recurrence),
            *((c, TaskOrigin.recurrence) for c in CHORES),
            (TaskKind.humidity_care, TaskOrigin.decision),
        ):
            occ = await h.services.tasks.create(
                SYSTEM,
                NewOccurrence(
                    plant_id=monstera,
                    kind=kind,
                    origin=origin,
                    due_on=DAY2,
                    earliest_on=DAY2 - 5 * DAY,
                    latest_on=DAY2,
                    idempotency_key=f"e2e:p4:{kind.value}",
                ),
            )
            made[kind] = int(occ.id)
        await h.advance_to(h.local(DAY2, 8, 5))
        await h.settle()

        # 1. the delivered care message: three items for the plant, one More link for the rest -------------
        (message,) = await h.care_messages(DAY2)
        assert message.state is NudgeState.released and isinstance(
            message.content, CareMessageContent
        )
        (group,) = message.content.rooms
        assert len(group.items) == 3 and all(i.plant_id == monstera for i in group.items)
        (link,) = group.more
        assert link.plant_id == monstera and len(link.items) == 4
        named = {int(i.occurrence_id) for i in (*group.items, *link.items)}
        water = [
            o for o in await h.services.tasks.open_for_plant(monstera) if o.kind is TaskKind.water
        ]
        assert named == {
            *made.values(),
            *(int(o.id) for o in water),
        }  # each item named exactly once
        for member in (alex, anna):
            pages = await h.care_message_pages(member, DAY2)
            assert len(pages) == 1
            assert "4 more" in member.text_of(pages[0])
            assert [b.text for b in member.buttons(pages[0]) if "More for" in b.text] == [
                "📋 More for Monstera (4)"
            ]

        # 2. completing an item from the More list redraws the page -------------------------------------------
        page = (await h.care_message_pages(alex, DAY2))[0]
        await alex.tap(page, "More for Monstera")
        assert "More for Monstera" in alex.text_of(page).split("\n")[0]
        behind = {int(i.occurrence_id): i for i in link.items}
        clean = behind[made[TaskKind.clean_leaves]]
        await alex.tap(page, "Clean the leaves")
        await alex.tap(page, "Done")
        assert (await h.services.tasks.get(clean.occurrence_id)).state is TaskState.done
        assert "done by Alex" in alex.text_of(page)
        h.clock.advance(timedelta(seconds=30))  # past the render queue's coalescing window
        await h.settle()
        again = (await h.care_message_pages(anna, DAY2))[0]  # the other copy moved too
        assert any("More for Monstera (3)" in b.text for b in anna.buttons(again))
        h.assert_private_only()


async def test_two_average_plants_due_a_day_apart_get_one_care_message(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with world(e2e_factory, ["monstera", "pothos_reservoir"]) as h:
        trim_jobs(h, "care.monthly_report", "weather.sync", "light.yesterday", "care.daily")
        await seed_healthy(h, "monstera", interval=7, last_days_ago=5)  # ready in two days
        await seed_healthy(h, "pothos_reservoir", interval=7, last_days_ago=4)  # ready in three
        start = h.clock.now().astimezone(h.local(0).tzinfo).date()
        await h.advance_to(h.local(start + DAY, 6, 30))
        await set_aside_questions(h, chores=True)
        days_with_message: list[date] = []
        for n in range(1, 8):
            day = start + n * DAY
            await run_day(h, day)
            messages = [m for m in await h.care_messages(day) if m.state is NudgeState.released]
            if not messages:
                continue
            content = messages[0].content
            assert isinstance(content, CareMessageContent)
            plants = {
                i.plant_id
                for g in content.rooms
                for i in g.items
                if i.kind in (TaskKind.water, TaskKind.refill)
            }
            if not plants:  # a message for something else
                continue
            days_with_message.append(day)
            assert plants == {PlantId(h.ids["monstera"]), PlantId(h.ids["pothos_reservoir"])}, day
            who = await h.actor_of(
                h.alex
            )  # both are watered that day: the second plant's own care day never comes
            for key in ("monstera", "pothos_reservoir"):
                plant = await h.services.inventory.plant(PlantId(h.ids[key]))
                for occ in await h.services.tasks.open_for_plant(plant.id):
                    if occ.kind in (TaskKind.water, TaskKind.refill):
                        await h.services.tasks.complete(
                            who,
                            occ.id,
                            plant.care_state_revision,
                            CompletionInput(response=TaskResponse.watered),
                            operation_id=OperationId(f"e2e:p4:{occ.id}"),
                        )
            h.clock.advance(timedelta(seconds=30))
            await h.settle()
        assert len(days_with_message) == 1, days_with_message

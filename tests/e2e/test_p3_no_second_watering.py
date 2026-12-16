"""P3: a watering done mid-batch leaves no watering item for that plant on the Today list or in the
evening reminder that day (care-rules.md 10, `decision` row: no item from a decision older than the
watering).

Each plant was evaluated minutes before the watering, so its re-evaluation waits for the 30-minute
collapse window (engine.md section 3 rule 8): until then only the older decision is there.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date, timedelta

from plantnurse.domain.enums import DecisionAction, NudgeKind, TaskKind
from plantnurse.domain.ids import PlantId
from plantnurse.domain.nudges import EveningReminderContent, NudgeStore
from plantnurse.engine.care_windows import reconcile_occurrences
from plantnurse.engine.evaluation.reeval import ReevalQueue
from tests.e2e.care_nudges.helpers_1 import canonical_species, set_aside_questions
from tests.e2e.harness import Harness
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import decision_output
from tests.fakes.household import seed_cycles

DAY1, DAY2 = date(2026, 12, 1), date(2026, 12, 2)
KEYS = ("monstera", "sansevieria", "aloe")
NAMES = ("Monstera", "Sansevieria", "Aloe")


async def waterings(h: Harness, key: str) -> list[TaskKind]:
    return [
        o.kind
        for o in await h.services.tasks.open_for_plant(PlantId(h.ids[key]))
        if o.kind in (TaskKind.water, TaskKind.refill)
    ]


async def test_a_watering_done_mid_batch_leaves_no_item_on_the_today_list_or_in_the_evening_reminder(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with e2e_factory(load=False) as h:
        alex = h.alex
        await canonical_species(h, ["Monstera", "Dracaena", "Aloe"])
        h.ai.script(
            "daily_decision",
            ok(decision_output(action=DecisionAction.water, review_in_days=1)),
            repeat=True,
        )
        await h.load_household(only=list(KEYS))
        end = h.clock.now()
        await seed_cycles(h.services, "monstera", 3, 7, end - timedelta(days=7), clock=h.clock)
        await seed_cycles(h.services, "sansevieria", 3, 14, end - timedelta(days=14), clock=h.clock)
        await seed_cycles(h.services, "aloe", 3, 14, end - timedelta(days=14), clock=h.clock)
        await h.advance_to(h.local(DAY2, 6, 30))
        await set_aside_questions(h, chores=True)
        await h.advance_to(h.local(DAY2, 8, 5))
        await h.settle()
        for key in KEYS:
            assert await waterings(h, key) == [TaskKind.water], key
        assert len(await h.care_messages(DAY2)) == 1

        # each plant was evaluated a few minutes ago, then Alex marks the three done in one batch
        queue = ReevalQueue(h.container)
        for key in KEYS:
            await queue.mark_started(PlantId(h.ids[key]), h.clock.now())
        page = (await h.care_message_pages(alex, DAY2))[0]
        await alex.tap(page, "Mark 3 waterings done")
        await alex.tap(page, "Yes, mark 3 done")
        h.clock.advance(timedelta(seconds=30))  # past the render queue's coalescing window
        await h.settle()

        # the care-window sync that follows any other change of the household (the planner's reconcile)
        await reconcile_occurrences(h.container, DAY2)
        await h.settle()
        for key in KEYS:
            assert await waterings(h, key) == [], key
        today = await alex.today()
        for name in NAMES:
            assert not [ln for ln in today.splitlines() if f"<b>{name}</b>" in ln and "Water" in ln]
        await h.advance_to(h.local(DAY2, 19, 5))
        for reminder in await h.container.get(NudgeStore).nudges_on(
            DAY2, NudgeKind.evening_reminder
        ):
            assert isinstance(reminder.content, EveningReminderContent)
            listed = {i.plant_id for g in reminder.content.rooms for i in g.items}
            assert not listed & {PlantId(h.ids[k]) for k in KEYS}
        for key in KEYS:
            assert await waterings(h, key) == [], key
        h.assert_private_only()

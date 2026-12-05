"""Scenario J: a mixed care message (C9, C21), answered partly in Telegram and partly in the Mini App (T52a).

Day 2 of the canonical household: a watering (monstera, sansevieria and aloe), checks (the critical calathea and
the stressed fern), a rotation and a pest check in one care message for both members.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date, timedelta
from typing import Any

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    CareKind,
    CheckKind,
    DecisionAction,
    NudgeKind,
    ReadingMeaning,
    ResolvedVia,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.ids import OperationId, PlantId
from plantnurse.domain.nudges import NudgeStore
from plantnurse.domain.services import NewOccurrence, Occurrence
from tests.e2e.care_nudges.helpers_1 import canonical_species, print_traffic, set_aside_questions
from tests.e2e.harness import Harness
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import decision_output
from tests.fakes.household import seed_cycles

DAY1, DAY2 = date(2026, 12, 1), date(2026, 12, 2)
WATER_ONES = ("Monstera", "Sansevieria", "Aloe")
CARED = ("monstera", "sansevieria", "aloe", "calathea", "fern")


def mentions(nickname: str) -> Callable[[dict[str, Any]], bool]:
    return lambda body: nickname in json.dumps(body)


async def open_item(h: Harness, plant: str, kind: TaskKind) -> Occurrence:
    found = [
        o
        for o in await h.services.tasks.open_for_plant(PlantId(h.ids[plant]))
        if o.kind is kind and o.includes(DAY2)  # a cancelled chore's successor lies further out
    ]
    assert len(found) == 1, (plant, kind, found)
    return found[0]


async def revision(h: Harness, plant: str) -> int:
    return (await h.services.inventory.plant(PlantId(h.ids[plant]))).care_state_revision


async def new_entries(
    h: Harness, after: int, keys: tuple[str, ...] = CARED
) -> Counter[tuple[str, str, str]]:
    """Non-voided care entries made after row id after: (plant, kind, origin) counted."""
    out: Counter[tuple[str, str, str]] = Counter()
    names = {v: k for k, v in h.ids.items()}
    for key in keys:
        for row in await h.care_rows(key):
            if row.id > after and row.voided_at is None:
                out[(names[row.plant_id], row.kind.value, row.origin.value)] += 1
    return out


async def test_j_mixed_care_message(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with e2e_factory(load=False) as h:
        alex, anna = h.alex, h.anna
        await canonical_species(h, ["Monstera", "Dracaena", "Goeppertia", "Nephrolepis", "Aloe"])
        for name in WATER_ONES:
            h.ai.script(
                "daily_decision",
                ok(decision_output(action=DecisionAction.water, review_in_days=1)),
                repeat=True,
                match=mentions(name),
            )
        h.ai.script(
            "daily_decision",
            ok(decision_output(action=DecisionAction.check_first, review_in_days=1)),
            repeat=True,
        )
        ids = await h.load_household(only=["monstera", "sansevieria", "aloe", "calathea", "fern"])
        end = h.clock.now()
        await seed_cycles(h.services, "monstera", 3, 7, end - timedelta(days=7), clock=h.clock)
        await seed_cycles(h.services, "sansevieria", 3, 14, end - timedelta(days=14), clock=h.clock)
        await seed_cycles(h.services, "aloe", 3, 14, end - timedelta(days=14), clock=h.clock)
        await h.advance_to(h.local(DAY2, 6, 30))  # the day's chores, questions and risks exist
        assert await set_aside_questions(h, chores=True) > 0
        for plant, kind, key in (
            ("monstera", TaskKind.rotate, "rotation"),
            ("calathea", TaskKind.pest_check, "pest-check"),
        ):
            await h.services.tasks.create(
                SYSTEM,
                NewOccurrence(
                    plant_id=PlantId(ids[plant]),
                    kind=kind,
                    origin=TaskOrigin.recurrence,
                    due_on=DAY2,
                    earliest_on=DAY2 - timedelta(days=5),
                    latest_on=DAY2 + timedelta(days=5),
                    idempotency_key=f"e2e:j:{key}",
                ),
            )
        await h.advance_to(h.local(DAY2, 8, 5))
        await h.settle()

        # 1. one care message, the same in both chats, holding all four kinds ----------------------
        messages = await h.care_messages(DAY2)
        assert len(messages) == 1 and messages[0].kind is NudgeKind.care_message
        for member in (alex, anna):
            text = "\n".join(p.text for p in await h.care_message_pages(member, DAY2))
            for line in (
                "Calathea</b> (critical) - check the soil first",
                "Fern</b> (stressed) - check the soil first",
                "Monstera</b> - water",
                "Sansevieria</b> - water",
                "Aloe</b> - water",
                "Monstera</b> - quarter turn",
                "Calathea</b> (critical) - check for pests",
            ):
                assert line in text, line
        assert "Mark 3 waterings done" in "\n".join(
            b.text for p in await h.care_message_pages(alex, DAY2) for b in alex.buttons(p)
        )
        baseline = max([r.id for k in CARED for r in await h.care_rows(k)])  # the seeded history
        rotation = await open_item(h, "monstera", TaskKind.rotate)
        fern_check = await open_item(h, "fern", TaskKind.check)
        watering = {
            k: await open_item(h, k, TaskKind.water) for k in ("monstera", "sansevieria", "aloe")
        }
        pest_check = await open_item(h, "calathea", TaskKind.pest_check)

        # 2. Alex, in Telegram: the calathea's check, answered dry ----------------------------------------
        page = (await h.care_message_pages(alex, DAY2))[0]
        await alex.tap_item(page, "Calathea", "check the soil")
        assert [b.text for b in alex.buttons(page)][:3] == ["Dry", "Still moist", "Wet"]  # top 2 cm
        await alex.tap(page, "Dry")
        readings = await h.services.care.readings(PlantId(ids["calathea"]))
        assert len(readings) == 1 and readings[0].check_kind is CheckKind.top_2cm
        assert readings[0].meaning is ReadingMeaning.ready and readings[0].member_id == ids["alex"]
        # a ready reading on the critical plant opens exactly one must-do watering for today
        calathea_water = await open_item(h, "calathea", TaskKind.water)
        assert calathea_water.origin is TaskOrigin.ready_reading
        assert calathea_water.earliest_on == calathea_water.latest_on == DAY2
        assert calathea_water.is_must_do(DAY2)
        await alex.tap(page, "Back to the list")

        # 3. the Mini App: Alex's pest check; a watering of the fern logged outside its check ---------------
        async with h.miniapp(alex) as api:
            done = await api.post(
                f"/api/occurrences/{pest_check.id}/complete",
                json={
                    "seen_care_revision": await revision(h, "calathea"),
                    "response": "nothing_found",
                    "operation_id": "web:alex-pest",
                },
            )
            assert done.status_code == 200 and done.json()["outcome"] == "completed"
            outside = await api.post(
                f"/api/plants/{ids['fern']}/care",
                json={"kind": "water", "operation_id": "web:alex-fern-water"},
            )
            assert outside.status_code == 200
            assert outside.json()["resolved_occurrence_ids"] == [fern_check.id]  # its open check
        fern_after = await h.services.tasks.get(fern_check.id)
        assert fern_after.state is TaskState.done and fern_after.resolved_via is ResolvedVia.care
        assert (await h.services.tasks.get(pest_check.id)).response is TaskResponse.nothing_found

        # 4. "Mark 3 waterings done": Anna handles one in the Mini App before Alex confirms --------------------
        await alex.tap(page, "Mark 3 waterings done")
        preview = alex.text_of(page)
        assert "Mark 3 waterings done?" in preview
        for name in ("Monstera", "Sansevieria", "Aloe"):
            assert f"• {name}" in preview
        stale_yes = next(b.callback_data for b in alex.buttons(page) if b.text.startswith("✅ Yes"))
        assert stale_yes is not None
        async with h.miniapp(anna) as api:
            handled = await api.post(
                f"/api/occurrences/{watering['monstera'].id}/complete",
                json={
                    "seen_care_revision": await revision(h, "monstera"),
                    "response": "watered",
                    "operation_id": "web:anna-monstera",
                },
            )
            assert handled.status_code == 200 and handled.json()["outcome"] == "completed"
        await h.settle()
        # the page redrew: the preview is stale and gone, the monstera shows as done by Anna
        assert "Mark 3 waterings done?" not in alex.text_of(page)
        assert "Monstera</b> - done by Anna" in "\n".join(
            p.text for p in await h.care_message_pages(alex, DAY2)
        )
        before = await new_entries(h, baseline)
        assert before[("monstera", "water", "task")] == 1
        await alex.tap_data(page, stale_yes)  # the old confirmation button: nothing is recorded
        assert await new_entries(h, baseline) == before
        # asked again, the preview lists the two that are left
        await alex.tap(page, "Mark 2 waterings done")
        preview = alex.text_of(page)
        assert "Mark 2 waterings done?" in preview and "• Monstera" not in preview
        assert "• Sansevieria" in preview and "• Aloe" in preview
        await alex.tap(page, "Yes, mark 2 done")
        assert "Marked 2 waterings done." in alex.text_of(page)
        # the same confirmation at the service, with the handled ones in it: all three are skipped, nothing recorded
        again = await h.services.tasks.complete_bulk(
            await h.actor_of(alex),
            tuple(o.id for o in watering.values()),
            operation_id=OperationId("e2e:j:bulk-again"),
        )
        assert again.completed == () and {s.reason for s in again.skipped} == {"already_resolved"}
        assert len(again.skipped) == 3

        # 5. the exact records ------------------------------------------------------------------------------
        assert await new_entries(h, baseline) == Counter(
            {
                ("monstera", "water", "task"): 1,  # Anna, from the Mini App
                ("sansevieria", "water", "bulk"): 1,  # Alex, in bulk
                ("aloe", "water", "bulk"): 1,
                ("fern", "water", "app"): 1,  # Alex, outside any task
                ("calathea", "pest_check", "task"): 1,
            }
        )
        rows = {
            (k, r.kind.value): r.member_id
            for k in CARED
            for r in await h.care_rows(k)
            if r.id > baseline and r.voided_at is None
        }
        assert rows[("monstera", "water")] == ids["anna"]
        assert rows[("sansevieria", "water")] == rows[("fern", "water")] == ids["alex"]
        batches = {
            r.batch_id
            for k in ("sansevieria", "aloe")
            for r in await h.care_rows(k)
            if r.id > baseline
        }
        assert len(batches) == 1 and None not in batches  # one batch for the bulk
        assert (
            len(await h.services.care.readings(PlantId(ids["calathea"]))) == 1
        )  # one reading in all
        assert not [r for r in await h.care_rows("calathea", CareKind.water) if r.id > baseline]
        # the rotation stays open, in the chat and in the database
        assert (await h.services.tasks.get(rotation.id)).state is TaskState.open
        for member in (alex, anna):
            text = "\n".join(p.text for p in await h.care_message_pages(member, DAY2))
            assert "Monstera</b> - quarter turn" in text
            line = next(x for x in text.splitlines() if "quarter turn" in x)
            assert "done by" not in line
        # the calathea's must-do watering is still open and goes into the evening reminder
        assert (await h.services.tasks.get(calathea_water.id)).state is TaskState.open
        await h.advance_to(h.local(DAY2, 19, 5))
        reminders = await h.container.get(NudgeStore).nudges_on(DAY2, NudgeKind.evening_reminder)
        assert len(reminders) == 1
        for member in (alex, anna):
            assert "Calathea" in member.received()[-1].text
            assert (
                "Monstera" not in member.received()[-1].text
            )  # only what is still open and must-do
        h.assert_callbacks_answered_once()
        h.assert_private_only()
        print_traffic(h, "test_j_mixed_care_message")


async def test_j_bulk_confirmation_with_one_already_handled(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    """Alex's preview of three waterings is on screen; Anna handles the monstera; the bulk call that then
    runs with all three ids completes two (one batch) and skips the handled one."""
    async with e2e_factory(load=False) as h:
        alex = h.alex
        await canonical_species(h, ["Monstera", "Dracaena", "Goeppertia", "Aloe"])
        for name in WATER_ONES:
            h.ai.script(
                "daily_decision",
                ok(decision_output(action=DecisionAction.water, review_in_days=1)),
                repeat=True,
                match=mentions(name),
            )
        h.ai.script(  # the critical calathea makes the day a care day: its first check is a must-do
            "daily_decision",
            ok(decision_output(action=DecisionAction.check_first, review_in_days=1)),
            repeat=True,
        )
        await h.load_household(only=["monstera", "sansevieria", "aloe", "calathea"])
        end = h.clock.now()
        await seed_cycles(h.services, "monstera", 3, 7, end - timedelta(days=7), clock=h.clock)
        await seed_cycles(h.services, "sansevieria", 3, 14, end - timedelta(days=14), clock=h.clock)
        await seed_cycles(h.services, "aloe", 3, 14, end - timedelta(days=14), clock=h.clock)
        await h.advance_to(h.local(DAY2, 6, 30))
        await set_aside_questions(h, chores=True)
        await h.advance_to(h.local(DAY2, 8, 5))
        await h.settle()
        watering = {
            k: await open_item(h, k, TaskKind.water) for k in ("monstera", "sansevieria", "aloe")
        }
        baseline = max([r.id for k in CARED[:3] for r in await h.care_rows(k)])

        page = (await h.care_message_pages(alex, DAY2))[0]
        await alex.tap(page, "Mark 3 waterings done")
        assert "Mark 3 waterings done?" in alex.text_of(page)  # the preview with all three is shown
        async with h.miniapp(h.anna) as api:  # Anna's completion lands after the preview
            handled = await api.post(
                f"/api/occurrences/{watering['monstera'].id}/complete",
                json={
                    "seen_care_revision": await revision(h, "monstera"),
                    "response": "watered",
                    "operation_id": "web:anna-monstera-2",
                },
            )
            assert handled.status_code == 200 and handled.json()["outcome"] == "completed"
        mixed = await h.services.tasks.complete_bulk(  # the confirmation: all three ids go in
            await h.actor_of(alex),
            tuple(o.id for o in watering.values()),
            operation_id=OperationId("e2e:j:bulk-mixed"),
        )
        assert sorted(c.occurrence.id for c in mixed.completed) == sorted(
            [watering["sansevieria"].id, watering["aloe"].id]
        )
        assert [(s.occurrence_id, s.reason) for s in mixed.skipped] == [
            (watering["monstera"].id, "already_resolved")
        ]
        assert mixed.batch_id is not None
        await h.settle()
        assert await new_entries(h, baseline, CARED[:3]) == Counter(
            {
                ("monstera", "water", "task"): 1,  # Anna
                ("sansevieria", "water", "bulk"): 1,
                ("aloe", "water", "bulk"): 1,
            }
        )
        print_traffic(h, "test_j_bulk_confirmation_with_one_already_handled")

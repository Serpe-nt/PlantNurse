"""The first integration test (T42): one day and a restart, through the real application.

Two members (admin Alex, helper Anna) and three indoor plants of the canonical household: monstera (healthy,
soil, average; three completed watering cycles, so past calibration), fern (stressed, soil, moisture-loving)
and unknown_plant (species, medium and last watering unknown, new to the home). The real services, engine,
nudge planning, bot handlers, nudge delivery and Mini App API run through build_app; the fakes are the Claude
client, the Telegram transport, recorded Open-Meteo responses and the clock (see tests/e2e/harness.py).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date, timedelta
from typing import Any

import pytest
from aiogram.methods import SendMessage
from sqlalchemy import select

from plantnurse.config import DEFAULTS
from plantnurse.db.models.engine import DecisionRow, JobRunRow
from plantnurse.db.models.services import SoilReadingRow
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    CareKind,
    CareOrigin,
    DecisionAction,
    DecisionSource,
    LastWateringBand,
    NudgeKind,
    NudgeState,
    TaskKind,
    TaskOrigin,
)
from plantnurse.domain.ids import PlantId
from plantnurse.domain.nudges import NudgeStore
from plantnurse.domain.services import NewOccurrence, Tasks
from tests.e2e.harness import Harness
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import decision_output, species_output
from tests.fakes.household import seed_cycles

DAY1 = date(2026, 12, 1)
DAY2 = date(2026, 12, 2)
WATERING_RELATED = {TaskKind.water, TaskKind.refill, TaskKind.check, TaskKind.reservoir_check}


def mentions(nickname: str) -> Callable[[dict[str, Any]], bool]:
    return lambda body: nickname in json.dumps(body)


def script_ai(h: Harness) -> None:
    """What the AI says on day 1: species profiles come from the reviewed seed, the monstera is due, the
    fern and the unknown plant are to be checked first, and every plant is to be reviewed the next day."""
    h.ai.script("species_profile", ok(species_output()), repeat=True)
    water = ok(decision_output(action=DecisionAction.water, review_in_days=1))
    check = ok(decision_output(action=DecisionAction.check_first, review_in_days=1))
    h.ai.script("daily_decision", water, repeat=True, match=mentions("Monstera"))
    h.ai.script("daily_decision", check, repeat=True, match=mentions("Fern"))
    h.ai.script("daily_decision", check, repeat=True, match=mentions("Plant 9"))


async def history(h: Harness) -> dict[str, dict[CareKind, int]]:
    """The care history from the database: non-voided entries per plant, for the kinds this test logs."""
    out: dict[str, dict[CareKind, int]] = {}
    for plant in ("monstera", "fern", "unknown_plant"):
        rows = [r for r in await h.care_rows(plant) if r.voided_at is None]
        kinds = {CareKind.water, CareKind.rotate} if plant == "monstera" else set()
        out[plant] = {k: len([r for r in rows if r.kind is k]) for k in kinds}
        assert len(rows) == sum(out[plant].values()), f"{plant} has care entries of other kinds"
    return out


async def count_waterings(h: Harness, plant: str) -> int:
    rows = await h.care_rows(plant, CareKind.water)
    return len([r for r in rows if r.voided_at is None])


async def test_first_integration(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]], request: pytest.FixtureRequest
) -> None:
    async with e2e_factory(load=False) as h:
        alex, anna = h.alex, h.anna
        tasks, care = h.services.tasks, h.services.care
        script_ai(h)
        ids = await h.load_household(only=["monstera", "fern", "unknown_plant"])
        monstera, fern, unknown = (PlantId(ids[k]) for k in ("monstera", "fern", "unknown_plant"))
        await seed_cycles(
            h.services, "monstera", 3, 7, h.clock.now() - timedelta(days=7), clock=h.clock
        )
        seeded_waterings = await count_waterings(h, "monstera")
        assert seeded_waterings == 4  # three completed cycles and the one that is running

        # 1. No invented care -----------------------------------------------------------------
        await h.advance_to(h.local(DAY1, 6, 0))  # the morning evaluation of day 1
        open_items = await tasks.open_for_plant(unknown)
        related = [o for o in open_items if o.kind in WATERING_RELATED]
        assert len(related) == 1, f"exactly one observation requested: {related}"
        assert all(o.kind is TaskKind.check for o in related), "never a watering, only a check"
        assert min(related, key=lambda o: o.due_on).origin is TaskOrigin.first_check
        assert await h.care_rows("unknown_plant") == []  # no care entry of any kind
        assert (await care.care_cycle(unknown)).started_by is None  # and no care cycle
        assert await care.last_watering(unknown) is None
        assert await care.last_watering(unknown, include_intake=True) is None
        advice = await h.container.get(Engine).guarded_advice(unknown)
        assert advice.action is DecisionAction.check_first and advice.check_kind is not None
        # its card, in the chat and in the Mini App
        await alex.send_text("/home")
        await alex.tap(alex.screen(), "Plants")
        await alex.tap(alex.screen(), "Plant 9")
        await alex.tap(alex.screen(), "Not now")  # the first open asks a question; the card follows
        card = alex.text_of(alex.screen())
        assert "Species not identified" in card and "Light: needs the species" in card
        assert "Watered" not in card
        async with h.miniapp(alex) as api:
            detail = (await api.get(f"/api/plants/{unknown}")).json()
        assert detail["facts"]["species_key"] is None and detail["facts"]["species_name"] is None
        assert detail["facts"]["medium"] == "unknown"
        assert detail["advice"]["advice"]["action"] == "check_first"
        assert detail["advice"]["advice"]["holds"][0]["reason"].startswith(
            "Check before any watering"
        )
        # both chats: nothing sent to anyone yet, and the day's Today screen names no watering for it
        assert await h.care_messages() == []
        assert not [m for m in anna.received()]
        today = await anna.today()  # the Today screen: first checks and questions, never a watering
        assert "Water · <b>Plant 9</b>" not in today and "Water · <b>Fern</b>" not in today
        assert "Check for pests · <b>Plant 9</b>" in today
        assert await history(h) == {
            "monstera": {CareKind.water: 4, CareKind.rotate: 0},
            "fern": {},
            "unknown_plant": {},
        }

        # 2. A care message ----------------------------------------------------------------------
        await h.advance_to(h.local(DAY1, 7, 30))
        async with h.miniapp(alex) as api:  # a ready reading opens a must-do watering for today
            reading = await api.post(
                f"/api/plants/{monstera}/readings",
                json={"check_kind": "finger_depth", "level": "dry", "operation_id": "web:alex-dry"},
            )
        assert reading.status_code == 200 and reading.json()["meaning"] == "ready"
        await tasks.create(  # a rotation due the same day
            SYSTEM,
            NewOccurrence(
                plant_id=monstera,
                kind=TaskKind.rotate,
                origin=TaskOrigin.recurrence,
                due_on=DAY1,
                earliest_on=DAY1 - timedelta(days=7),
                latest_on=DAY1,
                idempotency_key="e2e:rotate:monstera:day1",
            ),
        )
        await h.advance_to(h.local(DAY1, 7, 59))
        planned = await h.care_messages()  # planned for 08:00, nothing sent before it
        assert [n.state for n in planned] == [NudgeState.planned]
        assert await h.care_message_pages(alex) == [] and await h.care_message_pages(anna) == []
        await h.advance_to(h.local(DAY1, 8, 0))
        sent = await h.care_messages()
        assert len(sent) == 1 and sent[0].kind is NudgeKind.care_message
        store = h.container.get(NudgeStore)
        deliveries = await store.deliveries(sent[0].id)
        assert sorted(d.member_id for d in deliveries) == [ids["alex"], ids["anna"]]
        assert all(d.sent_at is not None for d in deliveries)
        for member in (alex, anna):
            pages = await h.care_message_pages(member)
            assert pages, f"{member.name} has the care message"
            text = "\n".join(p.text for p in pages)
            assert "Monstera</b> - water" in text and "Monstera</b> - quarter turn" in text
        assert {alex.telegram_id, anna.telegram_id} == h.chats_called()  # no other chat was called
        h.assert_private_only()
        today = await alex.today()
        assert "Water · <b>Monstera</b>" in today and "Rotate · <b>Monstera</b>" in today
        assert [m.text for m in await h.care_message_pages(alex)] == [
            m.text for m in await h.care_message_pages(anna)
        ]  # the same message in both chats
        assert (await history(h))["monstera"] == {CareKind.water: 4, CareKind.rotate: 0}

        # 3. Conflicting evidence ------------------------------------------------------------------
        page = (await h.care_message_pages(alex))[0]
        await alex.tap_item(page, "Monstera", "water")
        sheet = alex.text_of(page)
        assert "Monstera</b> · Water" in sheet and "Soil reported dry" in sheet
        watered_button = next(b for b in alex.buttons(page) if b.text == "💧 Watered")
        assert watered_button.callback_data is not None
        stale_callback = watered_button.callback_data
        async with h.miniapp(anna) as api:  # Anna says: still moist
            moist = await api.post(
                f"/api/plants/{monstera}/readings",
                json={
                    "check_kind": "finger_depth",
                    "level": "moist",
                    "operation_id": "web:anna-moist",
                },
            )
        assert moist.status_code == 200 and moist.json()["meaning"] == "not_ready"
        await h.settle()
        before = [r.id for r in await h.care_rows("monstera")]
        await alex.tap_data(page, stale_callback)  # the old Watered button
        sheet = alex.text_of(page)
        assert "The advice has changed: No watering needed" in sheet
        assert "Soil reported moist today at 08:00 by Anna" in sheet  # her reading, named as a fact
        assert "I already watered it" in [b.text.removeprefix("💧 ") for b in alex.buttons(page)]
        assert [r.id for r in await h.care_rows("monstera")] == before  # nothing recorded by itself
        assert await count_waterings(h, "monstera") == seeded_waterings
        await alex.tap(page, "Back to the list")
        for member in (alex, anna):  # the rotation is still open in both copies
            list_text = "\n".join(p.text for p in await h.care_message_pages(member))
            assert "Monstera</b> - quarter turn" in list_text and "done by" not in list_text

        # 4. Replay ------------------------------------------------------------------------------
        page = (await h.care_message_pages(alex))[0]
        await alex.tap_item(page, "Monstera", "quarter turn")
        update = await alex.tap(page, "Done")
        await alex.repeat(update)  # Telegram delivers the same callback again
        await alex.tap(page, "Back to the list")
        rotations = [
            r for r in await h.care_rows("monstera", CareKind.rotate) if r.voided_at is None
        ]
        assert len(rotations) == 1 and rotations[0].member_id == ids["alex"]
        assert rotations[0].origin is CareOrigin.task
        assert await count_waterings(h, "monstera") == seeded_waterings  # zero new waterings
        for member in (alex, anna):
            list_text = "\n".join(p.text for p in await h.care_message_pages(member))
            assert "Monstera</b> - done by Alex" in list_text
        h.assert_callbacks_answered_once()
        today = await anna.today()
        # the rotation is done and Anna's "moist" made Alex's ready reading stale (care-rules 4: the latest
        # reading wins; 10: an item that no longer applies is superseded): the must-do watering is gone
        assert "Rotate · <b>Monstera</b>" not in today and "Water · <b>Monstera</b>" not in today
        assert (await history(h))["monstera"] == {CareKind.water: 4, CareKind.rotate: 1}

        # 5. Restart at 11:30 with the AI unavailable ---------------------------------------------------
        await h.advance_to(h.local(DAY1, 21, 0))  # the evening of day 1 (reminder at 19:00 sent)
        h.ai.unavailable()
        mark = len(h.session.calls)  # every Telegram call from here on belongs to the restart
        await h.restart(crash=True, at=h.local(DAY2, 11, 30))
        evaluation_runs = await h.query(
            select(JobRunRow).where(JobRunRow.run_key == f"engine.evaluate:{DAY2}")
        )
        assert len(evaluation_runs) == 1 and evaluation_runs[0].outcome.value == "ok"
        decisions = await h.query(select(DecisionRow).where(DecisionRow.local_date == DAY2))
        assert sorted(d.plant_id for d in decisions) == sorted(
            [monstera, fern, unknown]
        )  # one each
        assert {d.source for d in decisions} == {DecisionSource.fallback}
        by_plant = {d.plant_id: d for d in decisions}
        assert by_plant[unknown].action is DecisionAction.check_first
        assert by_plant[fern].action is DecisionAction.check_first
        if (
            by_plant[monstera].action is DecisionAction.water
        ):  # allowed only where the guards allow it
            advice = await h.container.get(Engine).guarded_advice(monstera)
            assert not any(hold.kind == "water" for hold in advice.holds)
        await h.advance_by(timedelta(seconds=DEFAULTS.tick_seconds))  # the scheduler's next tick
        day2 = await h.care_messages(DAY2)
        assert len(day2) == 1, "day 2 is a care day: one care message, released at once"
        for member in (alex, anna):
            assert len(await h.care_message_pages(member, DAY2)) >= 1
        deliveries = await h.container.get(NudgeStore).deliveries(day2[0].id)
        assert len(deliveries) == 2 and all(d.sent_at is not None for d in deliveries)
        released = h.local(DAY2, 11, 30) + timedelta(seconds=DEFAULTS.tick_seconds)
        assert all(d.sent_at is not None and d.sent_at <= released for d in deliveries)  # at once
        for member in (alex, anna):  # on the transport: the pages of that one message, nothing else
            sends = [
                c
                for c in h.session.calls[mark:]
                if isinstance(c, SendMessage) and getattr(c, "chat_id", None) == member.telegram_id
            ]
            pages = await h.care_message_pages(member, DAY2)
            assert len(sends) == len(pages) >= 1
            assert [s.text for s in sends] == [
                p.text for p in pages
            ]  # what was sent is what Alex and Anna hold
        rotations = [
            r for r in await h.care_rows("monstera", CareKind.rotate) if r.voided_at is None
        ]
        assert len(rotations) == 1
        anna_readings = await h.query(
            select(SoilReadingRow).where(
                SoilReadingRow.plant_id == monstera, SoilReadingRow.member_id == ids["anna"]
            )
        )
        assert len(anna_readings) == 1
        assert await count_waterings(h, "monstera") == seeded_waterings
        # Anna's "moist" on day 1 (not ready) superseded the ready-reading must-do and put the next
        # watering at the reading's day plus next_check_in_days (care-rules 7.3): Thursday 3 Dec, a plain
        # decision item whose window opens on Wednesday (average class: a day early), so it is listed
        # as coming up, not overdue, and nothing escalates
        waterings = [
            o
            for o in await h.container.get(Tasks).open_for_plant(monstera)
            if o.kind is TaskKind.water
        ]
        assert [(o.origin, o.due_on) for o in waterings] == [
            (TaskOrigin.decision, DAY2 + timedelta(days=1))
        ]
        for plant in ("fern", "unknown_plant"):
            assert await h.care_rows(plant) == []
        for member in (alex, anna):
            today = await member.today()
            # a decision item inside its window but before its due day (Thu 3 Dec) is off the Today list
            # (care-rules 7.2, Occurrence.on_today_list); care messages still carry it
            assert "Wed 2 Dec" in today and "Water · <b>Monstera</b>" not in today
            assert (
                "Check the soil · <b>Fern</b>" in today
                and "Check the soil · <b>Plant 9</b>" in today
            )
            assert "Water · <b>Fern</b>" not in today and "Water · <b>Plant 9</b>" not in today
        assert await history(h) == {
            "monstera": {CareKind.water: 4, CareKind.rotate: 1},
            "fern": {},
            "unknown_plant": {},
        }

        # 6. Logs ------------------------------------------------------------------------------------
        h.assert_logs_clean_of_members()
        h.assert_private_only()
        h.assert_callbacks_answered_once()
        request.node.user_properties.append(("packages", str(h.report())))
        print("TRAFFIC", hashlib.sha256(json.dumps(h.traffic()).encode()).hexdigest())


DAY3 = date(2026, 12, 3)


async def test_stale_watered_on_a_decision_item(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    """Step 3 on the natural path: the item is the engine's own decision (origin decision, no reading), in the
    care message of the day it reaches its latest day (the third morning, with no care before it)."""
    async with e2e_factory(load=False) as h:
        alex, anna = h.alex, h.anna
        tasks, care = h.services.tasks, h.services.care
        h.ai.script("species_profile", ok(species_output()), repeat=True)
        h.ai.script(
            "daily_decision",
            ok(decision_output(action=DecisionAction.water, review_in_days=1)),
            repeat=True,
        )
        ids = await h.load_household(only=["monstera"])
        monstera = PlantId(ids["monstera"])
        await seed_cycles(
            h.services, "monstera", 3, 7, h.clock.now() - timedelta(days=7), clock=h.clock
        )
        seeded = await count_waterings(h, "monstera")
        await h.advance_to(h.local(DAY3, 7, 0))
        await tasks.create(  # a rotation due the same day
            SYSTEM,
            NewOccurrence(
                plant_id=monstera,
                kind=TaskKind.rotate,
                origin=TaskOrigin.recurrence,
                due_on=DAY3,
                earliest_on=DAY3 - timedelta(days=7),
                latest_on=DAY3,
                idempotency_key="e2e:rotate:monstera:day3",
            ),
        )
        await h.advance_to(h.local(DAY3, 8, 0))
        water = next(o for o in await tasks.open_for_plant(monstera) if o.kind is TaskKind.water)
        assert water.origin is TaskOrigin.decision  # the engine's own decision, not a reading
        assert await h.care_rows("monstera", CareKind.rotate) == []
        page = (await h.care_message_pages(alex))[0]
        assert "Monstera</b> - water" in page.text and "Monstera</b> - quarter turn" in page.text

        await alex.tap_item(page, "Monstera", "water")  # Alex opens the sheet
        watered = next(b for b in alex.buttons(page) if b.text == "💧 Watered")
        assert watered.callback_data is not None
        async with h.miniapp(anna) as api:  # Anna says: still moist
            moist = await api.post(
                f"/api/plants/{monstera}/readings",
                json={
                    "check_kind": "finger_depth",
                    "level": "moist",
                    "operation_id": "web:anna-moist",
                },
            )
        assert moist.status_code == 200 and moist.json()["meaning"] == "not_ready"
        await h.settle()
        assert water.id not in {o.id for o in await tasks.open_for_plant(monstera)}  # superseded
        before = [r.id for r in await h.care_rows("monstera")]

        await alex.tap_data(page, watered.callback_data)  # the old Watered button
        sheet = alex.text_of(page)
        assert "The advice has changed: No watering needed" in sheet  # the current position...
        assert "Soil reported moist today" in sheet and "by Anna" in sheet  # ...with its evidence
        again = next(
            b for b in alex.buttons(page) if b.text.removeprefix("💧 ") == "I already watered it"
        )
        assert again.callback_data is not None
        assert [r.id for r in await h.care_rows("monstera")] == before  # nothing recorded by itself

        await alex.tap_data(page, again.callback_data)  # real care is never refused
        assert await count_waterings(h, "monstera") == seeded + 1
        waterings = await h.care_rows("monstera", CareKind.water)
        assert waterings[-1].member_id == ids["alex"] and waterings[-1].voided_at is None
        list_text = "\n".join(
            p.text for p in await h.care_message_pages(anna)
        )  # the sheet is closed
        assert (
            "Monstera</b> - quarter turn" in list_text
            and "done by" not in list_text.split("quarter turn")[1]
        )
        assert [
            r for r in await h.care_rows("monstera", CareKind.rotate)
        ] == []  # the rotation stays open
        assert TaskKind.rotate in {o.kind for o in await tasks.open_for_plant(monstera)}
        h.assert_callbacks_answered_once()
        assert (await care.last_watering(monstera)) is not None


async def test_a_watering_reported_at_intake_is_approximate_and_starts_nothing(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    """Step 1, variant: the last watering is "about a week ago", said at intake."""
    async with e2e_factory(load=False) as h:
        ids = await h.load_household(only=["unknown_plant"])
        unknown = PlantId(ids["unknown_plant"])
        entry = await h.services.care.log_intake_watering(
            await h.admin_actor(), unknown, LastWateringBand.about_week
        )
        assert entry is not None and entry.approximate and entry.origin is CareOrigin.intake
        await h.advance_to(h.local(DAY1, 6, 0))
        rows = await h.care_rows("unknown_plant")
        assert len(rows) == 1 and rows[0].approximate and rows[0].origin is CareOrigin.intake
        assert rows[0].kind is CareKind.water and rows[0].voided_at is None
        assert (await h.services.care.care_cycle(unknown)).started_by is None  # no care cycle
        assert await h.services.care.last_watering(unknown) is None  # an intake watering is not one
        assert (await h.services.care.last_watering(unknown, include_intake=True)) is not None
        related = [
            o for o in await h.services.tasks.open_for_plant(unknown) if o.kind in WATERING_RELATED
        ]
        assert len(related) == 1, f"exactly one observation requested: {related}"
        assert all(o.kind is TaskKind.check for o in related)
        assert min(related, key=lambda o: o.due_on).origin is TaskOrigin.first_check
        advice = await h.container.get(Engine).guarded_advice(unknown)
        assert advice.action is DecisionAction.check_first
        assert len(await h.care_rows("unknown_plant")) == 1  # the day's work added no care

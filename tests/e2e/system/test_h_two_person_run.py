"""H. The two-person run (release item 9): Tuesday morning, stale buttons, undo, follow-ups, a removed member,
late results."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import date, timedelta

from aiogram.methods import EditMessageText
from sqlalchemy import select

from plantnurse.bot.chat.callbacks import AskCb
from plantnurse.bot.flows.members import REMOVED_STUB
from plantnurse.db.models.ai import AnalysisRow, ConversationRow, DossierRow
from plantnurse.db.models.bot import FsmStateRow
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.ai import GuardCheckOutput, WeeklyReviewOutput
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    CareKind,
    CareOrigin,
    ClaimState,
    DecisionAction,
    ObservationKind,
    ReviewTrend,
    Route,
    TaskKind,
    TaskOrigin,
    TaskState,
)
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import (
    FollowUpSpec,
    MessageMap,
    NewOccurrence,
    Occurrence,
    UndoTarget,
    WeeklyReview,
)
from tests.e2e.harness import ALEX_ID, ANNA_ID, Harness, Member
from tests.e2e.system.helpers_1 import active_plant_of, report_traffic, requests_of
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import decision_output, diagnose_output, summarise_output
from tests.fakes.household import seed_cycles
from tests.fakes.telegram import RecordedMessage

KEEP = GuardCheckOutput(contradicts_water_hold=False, contradicts_feed_hold=False)


def script_ai(h: Harness, *, decisions: bool = True, follow_up_days: int | None = None) -> None:
    if decisions:
        check = ok(decision_output(action=DecisionAction.check_first, review_in_days=1))
        h.ai.script("daily_decision", check, repeat=True)
    h.ai.script("guard_check", ok(KEEP), repeat=True)
    h.ai.script("summarise", ok(summarise_output()), repeat=True)
    diagnosis = diagnose_output()
    if follow_up_days is not None:  # the factory's content hardcodes 7 days
        spec = FollowUpSpec(
            due_in_days=follow_up_days,
            observation=ObservationKind.better,
            what_to_look_for="New compact growth",
        )
        diagnosis = diagnosis.model_copy(
            update={"content": diagnosis.content.model_copy(update={"follow_up": spec})}
        )
    h.ai.script("diagnose", ok(diagnosis), repeat=True)
    h.ai.script("chat", ok("Curling tips usually mean dry air."), repeat=True)


async def test_tuesday_morning(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with e2e_factory(load=False) as h:
        alex, anna = h.alex, h.anna
        script_ai(h)
        await h.load_household(only=["basil", "fern", "calathea"])
        basil, fern, calathea = (PlantId(h.ids[k]) for k in ("basil", "fern", "calathea"))
        await alex.send_text("/home")
        home = alex.screen()
        await alex.tap_data(home, AskCb(plant_id=basil).pack())
        assert await active_plant_of(h, "alex") == basil
        # The fern's diagnosis card: its own message, mapped to the fern; the active plant stays the basil.
        await alex.tap(home, "Triage")
        await alex.tap(alex.screen(), "Fern")
        await alex.tap(alex.screen(), "Next")
        await alex.tap(alex.screen(), "Cannot check now")
        await alex.tap(alex.screen(), "Diagnose now")
        (card,) = [m for m in alex.received() if "· diagnosis" in m.text]
        assert await h.container.get(MessageMap).lookup(ALEX_ID, card.message_id) == fern
        await alex.reply_to(card, "The tips are curling a little")
        answer = next(m for m in alex.received() if m.text.startswith("About Fern:"))
        assert "Fern" in str(requests_of(h, "chat")[-1].body["messages"][0])
        assert await active_plant_of(h, "alex") == basil
        await alex.tap(answer, "Save to notes")
        notes = await h.services.notes.list(fern)
        assert [n.text for n in notes] == ["Curling tips usually mean dry air."]
        assert await active_plant_of(h, "alex") == basil

        # Alex's ready reading for the critical calathea, in Telegram.
        await alex.send_text("/home")
        await alex.tap(alex.screen(), "Plants")
        await alex.tap(alex.screen(), "Calathea")
        await alex.tap(alex.screen(), "Not now")
        await alex.tap(alex.screen(), "Check soil")
        await alex.tap(alex.screen(), "Dry")
        # (the fern gets its ready reading through the Mini App, to have a second watering item)
        async with h.miniapp(alex) as api:
            ready = await api.post(
                f"/api/plants/{fern}/readings",
                json={"check_kind": "top_2cm", "level": "dry", "operation_id": "web:alex-fern-dry"},
            )
        assert ready.status_code == 200 and ready.json()["meaning"] == "ready"
        await h.advance_to(h.local(0, 8, 0))
        pages = await h.care_message_pages(alex)
        text = "\n".join(p.text for p in pages)
        assert "Calathea</b> (critical) - water" in text and "Fern</b> (stressed) - water" in text
        page = pages[0]
        await alex.tap_item(page, "Calathea", "water")
        sheet = alex.text_of(page)
        assert "Calathea</b> (critical) · Water" in sheet
        watered = next(b for b in alex.buttons(page) if b.text == "💧 Watered")
        assert watered.callback_data is not None
        old_sheet_button = watered.callback_data
        async with h.miniapp(anna) as api:
            items = (await api.get(f"/api/plants/{calathea}")).json()["items"]
            item = next(i for i in items if i["kind"] == "water")
            done = await api.post(
                f"/api/occurrences/{item['occurrence_id']}/complete",
                json={
                    "seen_care_revision": item["care_state_revision"],
                    "response": "watered",
                    "operation_id": "web:anna-calathea-watered",
                },
            )
        assert done.status_code == 200 and done.json()["outcome"] == "completed"
        await h.settle()
        # Alex taps the old action sheet: it shows who watered it and offers a second watering, nothing more.
        await alex.tap_data(page, old_sheet_button)
        sheet = alex.text_of(page)
        assert "Anna watered it at 08:00." in sheet and "I watered it too" in [
            b.text.removeprefix("💧 ") for b in alex.buttons(page)
        ]
        waterings = [
            r for r in await h.care_rows("calathea", CareKind.water) if r.voided_at is None
        ]
        assert (
            len(waterings) == 1 and waterings[0].member_id == h.ids["anna"]
        )  # nothing watered twice
        assert waterings[0].origin is CareOrigin.task

        # A second real watering is still possible, and is recorded as a second watering.
        await alex.tap(page, "I watered it too")
        waterings = [
            r for r in await h.care_rows("calathea", CareKind.water) if r.voided_at is None
        ]
        assert [r.member_id for r in waterings] == [h.ids["anna"], h.ids["alex"]]

        # An old button after newer evidence: Alex has the fern's sheet open, Anna reads "still moist".
        await alex.tap_item(page, "Fern", "water")
        old_fern_button = next(
            b for b in alex.buttons(page) if b.text == "💧 Watered"
        ).callback_data
        assert old_fern_button is not None
        async with h.miniapp(anna) as api:
            moist = await api.post(
                f"/api/plants/{fern}/readings",
                json={
                    "check_kind": "top_2cm",
                    "level": "still_moist",
                    "operation_id": "web:anna-fern-moist",
                },
            )
        assert moist.json()["meaning"] == "not_ready"
        await h.settle()
        fern_waterings = len(await h.care_rows("fern", CareKind.water))
        await alex.tap_data(page, old_fern_button)
        sheet = alex.text_of(page)
        assert "The advice has changed" in sheet
        assert (
            len(await h.care_rows("fern", CareKind.water)) == fern_waterings == 0
        )  # nothing recorded yet
        offered = [b.text.removeprefix("💧 ") for b in alex.buttons(page)]
        assert "I already watered it" in offered
        await alex.tap(page, "I already watered it")
        kept = [r for r in await h.care_rows("fern", CareKind.water) if r.voided_at is None]
        # the not-ready reading made the engine supersede the fern's watering, so this is not a
        # completion: the watering is a direct Care.log_care with origin app (care-rules 5.3)
        assert [(r.member_id, r.origin) for r in kept] == [(h.ids["alex"], CareOrigin.app)]
        h.assert_callbacks_answered_once()
        h.assert_private_only()
        h.assert_logs_clean_of_members()
        report_traffic(h)


async def test_undo(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with e2e_factory(load=False) as h:
        anna = h.anna
        script_ai(h, decisions=False)
        water = ok(decision_output(action=DecisionAction.water, review_in_days=1))
        check = ok(decision_output(action=DecisionAction.check_first, review_in_days=1))
        h.ai.script("daily_decision", check, repeat=True, match=lambda b: "Fern" in json.dumps(b))
        h.ai.script("daily_decision", water, repeat=True)
        await h.load_household(only=["monstera", "sansevieria", "fern"])
        monstera, fern = PlantId(h.ids["monstera"]), PlantId(h.ids["fern"])
        for key, days in (("monstera", 20), ("sansevieria", 20)):
            await seed_cycles(
                h.services, key, 3, 7, h.clock.now() - timedelta(days=days), clock=h.clock
            )
        await h.services.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=monstera,
                kind=TaskKind.rotate,
                origin=TaskOrigin.recurrence,
                due_on=h.local(0).date(),
                earliest_on=h.local(-7).date(),
                latest_on=h.local(0).date(),
                idempotency_key="e2e:rotate:monstera",
            ),
        )
        today = h.local(0).date()
        await h.services.tasks.create(  # a first check of the fern, due today
            SYSTEM,
            NewOccurrence(
                plant_id=fern,
                kind=TaskKind.check,
                origin=TaskOrigin.first_check,
                due_on=today,
                earliest_on=today,
                latest_on=today,
                idempotency_key="e2e:check:fern",
            ),
        )
        await h.advance_to(h.local(0, 8, 0))
        engine = h.container.get(Engine)

        def page_of(member: Member) -> Awaitable[RecordedMessage]:
            async def first() -> RecordedMessage:
                return (await h.care_message_pages(member))[0]

            return first()

        async def open_one(plant: PlantId, kind: TaskKind) -> Occurrence:
            return next(o for o in await h.services.tasks.open_for_plant(plant) if o.kind is kind)

        async def next_in_chain(done: Occurrence, due: date) -> Occurrence:
            """What the engine creates when a chore or watering is completed: an occurrence with it as predecessor."""
            return await h.services.tasks.create(
                SYSTEM,
                NewOccurrence(
                    plant_id=done.plant_id,
                    kind=done.kind,
                    origin=TaskOrigin.recurrence,
                    due_on=due,
                    earliest_on=due,
                    latest_on=due,
                    idempotency_key=f"e2e:next:{done.id}",
                    predecessor_id=done.id,
                ),
            )

        def assert_successor_cancelled(occurrence: Occurrence) -> None:
            assert occurrence.state is TaskState.cancelled and occurrence.cancelled_by is None
            assert occurrence.cancel_reason

        page = await page_of(anna)

        # 1. A chore completed by mistake and undone: voided, reopened with its original window, replay idle.
        rotate = await open_one(monstera, TaskKind.rotate)
        await anna.tap_item(page, "Monstera", "quarter turn")
        done = await anna.tap(page, "Done")
        (entry,) = [
            r for r in await h.care_rows("monstera", CareKind.rotate) if r.voided_at is None
        ]
        assert (await h.services.tasks.get(rotate.id)).state is TaskState.done
        successor = await next_in_chain(rotate, today + timedelta(days=14))
        await anna.tap(page, "Undo")
        assert_successor_cancelled(await h.services.tasks.get(successor.id))
        (entry_row,) = await h.care_rows("monstera", CareKind.rotate)
        assert entry_row.voided_at is not None and entry_row.id == entry.id  # voided, not deleted
        reopened = await h.services.tasks.get(rotate.id)
        assert reopened.state is TaskState.open and reopened.resolved_at is None
        assert (reopened.earliest_on, reopened.latest_on) == (rotate.earliest_on, rotate.latest_on)
        async with h.miniapp(anna) as api:  # a second undo does nothing
            again = await api.post("/api/undo", json={"kind": "care", "id": int(entry.id)})
        assert again.status_code == 200 and again.json()["result"] == "already_undone"
        await anna.repeat(done)  # the original completion callback delivered again
        assert [
            r.voided_at is not None for r in await h.care_rows("monstera", CareKind.rotate)
        ] == [True]
        assert (await h.services.tasks.get(rotate.id)).state is TaskState.open

        # 2. A reading entered by mistake: a ready reading on the fern's check opens a watering; the undo
        # voids the reading, reopens the check with its window and cancels the watering it opened.
        check_task = await open_one(fern, TaskKind.check)
        before = await engine.guarded_advice(fern)
        assert before.action is DecisionAction.check_first
        await anna.tap_item(page, "Fern", "check the soil")
        await anna.tap(page, "Dry")
        assert (await engine.guarded_advice(fern)).action is DecisionAction.water
        reading = (await h.services.care.readings(fern))[0]
        await anna.tap(page, "Undo")
        voided = (await h.services.care.readings(fern, include_voided=True))[0]
        assert voided.voided_at is not None
        assert (await engine.guarded_advice(fern)).action is DecisionAction.check_first
        assert (await h.services.tasks.get(check_task.id)).state is TaskState.open
        assert not [
            o for o in await h.services.tasks.open_for_plant(fern) if o.kind is TaskKind.water
        ]
        assert reading.id == voided.id

        # 3. A watering by mistake moves what is learned; the undo moves it back (derived, never kept).
        est_before = await engine.estimate(monstera)
        await anna.tap(page, "Back to the list")
        watering = await open_one(monstera, TaskKind.water)
        await anna.tap_item(page, "Monstera", "water")
        await anna.tap(page, "Watered")
        assert (await h.services.tasks.get(watering.id)).state is TaskState.done
        est_after = await engine.estimate(monstera)
        assert est_after != est_before
        follow = await next_in_chain(watering, today + timedelta(days=7))
        await anna.tap(page, "Undo")
        assert await engine.estimate(monstera) == est_before
        assert_successor_cancelled(await h.services.tasks.get(follow.id))
        assert (await h.services.tasks.get(watering.id)).state is TaskState.open

        # 4. Bulk: one batch, one undo for the whole batch; the old undo window ends after ten minutes.
        await anna.tap(page, "Mark 2 waterings done")
        bulk_at = h.clock.now()
        await anna.tap(page, "Yes, mark 2 done")
        batch = set()
        for key in ("monstera", "sansevieria"):
            rows = await h.care_rows(key, CareKind.water)
            batch |= {r.batch_id for r in rows if r.voided_at is None and r.recorded_at >= bulk_at}
        assert len(batch) == 1 and None not in batch
        assert "↩ Undo the batch" in [b.text for b in anna.buttons(page)]
        await anna.tap(page, "Undo the batch")
        for key in ("monstera", "sansevieria"):
            rows = [r for r in await h.care_rows(key, CareKind.water) if r.recorded_at >= bulk_at]
            assert rows and all(r.voided_at is not None for r in rows)

        # 5. After ten minutes the undo is refused; the admin can still void the entry.
        await anna.tap_item(page, "Monstera", "water")
        await anna.tap(page, "Watered")
        (late,) = [
            r
            for r in await h.care_rows("monstera", CareKind.water)
            if r.voided_at is None and r.recorded_at >= bulk_at
        ]
        await h.advance_by(timedelta(minutes=11))
        await anna.tap(page, "Undo")  # the bot's button, still on the message
        assert "Too late to undo" in anna.text_of(page)
        (still,) = [r for r in await h.care_rows("monstera", CareKind.water) if r.id == late.id]
        assert still.voided_at is None  # the refusal changed nothing
        async with h.miniapp(anna) as api:
            refused = await api.post("/api/undo", json={"kind": "care", "id": int(late.id)})
        assert refused.status_code == 409 and refused.json()["error"] == "undo_expired"
        assert not await h.services.care.can_undo(
            await h.actor_of(anna), UndoTarget(kind="care", id=int(late.id))
        )
        result = await h.services.care.void(
            await h.admin_actor(), UndoTarget(kind="care", id=int(late.id))
        )
        assert result.undone
        (voided_late,) = [
            r for r in await h.care_rows("monstera", CareKind.water) if r.id == late.id
        ]
        assert voided_late.voided_at is not None and voided_late.member_id == h.ids["anna"]
        h.assert_callbacks_answered_once()
        h.assert_private_only()
        report_traffic(h)


async def test_a_follow_up_survives_a_crash(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with e2e_factory(load=False) as h:
        alex = h.alex
        script_ai(h, follow_up_days=2)
        await h.load_household(only=["fern", "calathea"])
        fern, calathea = PlantId(h.ids["fern"]), PlantId(h.ids["calathea"])
        assert h.local(0).strftime("%A") == "Tuesday"
        cards = {}
        for name in ("Fern", "Calathea"):
            await alex.send_text("/home")
            await alex.tap(alex.screen(), "Triage")
            await alex.tap(alex.screen(), name)
            await alex.tap(alex.screen(), "Next")
            await alex.tap(alex.screen(), "Cannot check now")
            await alex.tap(alex.screen(), "Diagnose now")
            cards[name] = [m for m in alex.received() if "· diagnosis" in m.text][-1]

        async def follow_ups(plant: PlantId) -> list[Occurrence]:
            rows = await h.services.tasks.open_for_plant(plant)
            return [o for o in rows if o.kind is TaskKind.follow_up]

        # Stored with the diagnosis on Tuesday: no accept step, due on Thursday. The second one is
        # cancelled from its card.
        (follow_up,) = await follow_ups(fern)
        assert (
            follow_up.origin is TaskOrigin.diagnosis_follow_up
            and follow_up.source_ref == "diagnosis:1"
        )
        assert (
            follow_up.due_on == h.local(2).date() and follow_up.due_on.strftime("%A") == "Thursday"
        )
        (cal_follow_up,) = await follow_ups(calathea)
        await alex.tap(cards["Calathea"], "Cancel the follow-up")
        assert await follow_ups(calathea) == []
        cancelled = await h.services.tasks.get(cal_follow_up.id)
        assert cancelled.state is TaskState.cancelled and cancelled.cancelled_by == h.ids["alex"]

        # The app dies on Wednesday night, and is back on Thursday morning.
        await h.restart(crash=True, at=h.local(1, 23, 30))
        assert [o.id for o in await follow_ups(fern)] == [follow_up.id]  # the same occurrence
        await h.advance_to(h.local(1, 8, 30))
        assert h.local(0).date() == follow_up.due_on
        rounds = [m for m in alex.received() if "Plant round" in m.text and "Thu 3 Dec" in m.text]
        assert len(rounds) == 1  # one care message that day
        assert rounds[0].text.count("follow-up: how is it now?") == 1
        assert "Fern</b> (stressed) - follow-up" in rounds[0].text
        assert "Calathea</b> (critical) - follow-up" not in rounds[0].text
        assert [o.id for o in await follow_ups(fern)] == [follow_up.id]
        assert (
            await h.services.tasks.get(cal_follow_up.id)
        ).state is TaskState.cancelled  # still cancelled
        h.assert_private_only()
        report_traffic(h)


@dataclass
class Removal:
    monstera: PlantId
    water: Occurrence
    keyboards: list[RecordedMessage]
    calls_before: int


async def remove_anna(h: Harness) -> Removal:
    """Anna holds a claim, a flow, a chat and bot messages with buttons; Alex removes her, chats deleted too."""
    alex, anna = h.alex, h.anna
    script_ai(h, decisions=False)
    water_decision = ok(decision_output(action=DecisionAction.water, review_in_days=1))
    h.ai.script("daily_decision", water_decision, repeat=True)
    await h.load_household(only=["monstera"])
    monstera = PlantId(h.ids["monstera"])
    await seed_cycles(
        h.services, "monstera", 3, 7, h.clock.now() - timedelta(days=20), clock=h.clock
    )
    today = h.local(0).date()
    for kind, origin, key in (
        (TaskKind.rotate, TaskOrigin.recurrence, "rotate"),
        (TaskKind.photo_request, TaskOrigin.photo_request, "photo"),
    ):
        await h.services.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=monstera,
                kind=kind,
                origin=origin,
                due_on=today,
                earliest_on=today,
                latest_on=today,
                idempotency_key=f"e2e:{key}",
            ),
        )
    await h.advance_to(h.local(0, 8, 0))
    page = (await h.care_message_pages(anna))[0]
    await anna.tap_item(page, "Monstera", "quarter turn")
    await anna.tap(page, "Done")
    await anna.tap_item(page, "Monstera", "water")
    await anna.tap(page, "I'll water this")
    water = next(
        o for o in await h.services.tasks.open_for_plant(monstera) if o.kind is TaskKind.water
    )
    assert water.claim is not None and water.claim.member_id == h.ids["anna"]
    await anna.send_text("/home")
    await anna.tap_data(anna.screen(), AskCb(plant_id=monstera).pack())
    await anna.send_text("is it fine?")
    await anna.send_photo()  # a flow waiting for her
    keyboards = [m for m in anna.received() if anna.buttons(m)]
    assert keyboards
    assert await h.query(select(FsmStateRow).where(FsmStateRow.chat_id == ANNA_ID))
    assert await h.query(select(ConversationRow).where(ConversationRow.member_id == h.ids["anna"]))
    calls_before = len(h.session.calls)
    await alex.send_text("/home")
    await alex.tap(alex.screen(), "Settings")
    await alex.tap(alex.screen(), "Members")
    await alex.tap(alex.screen(), "Remove Anna")
    await alex.tap(alex.screen(), "Remove Anna")  # asked twice
    await alex.tap(alex.screen(), "Delete their chats too")
    await h.settle()
    return Removal(monstera, water, keyboards, calls_before)


async def test_a_removed_member_leaves_nothing_behind(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with e2e_factory(load=False) as h:
        alex, anna = h.alex, h.anna
        r = await remove_anna(h)
        claim = (await h.services.tasks.get(r.water.id)).claim
        assert (
            claim is not None and claim.state is ClaimState.released
        )  # released, no longer holds the task
        left = await h.query(select(FsmStateRow).where(FsmStateRow.chat_id == ANNA_ID))
        assert [(x.destiny, x.data["keyboards"]) for x in left] == [
            ("out", [])
        ]  # only the send record is kept
        assert (
            await h.query(select(ConversationRow).where(ConversationRow.member_id == h.ids["anna"]))
            == []
        )
        (rotated,) = [
            x for x in await h.care_rows("monstera", CareKind.rotate) if x.voided_at is None
        ]
        assert rotated.member_id == h.ids["anna"]  # her name stays on care history
        async with h.miniapp(alex) as api:
            detail = (await api.get(f"/api/plants/{r.monstera}")).json()
        assert any(c["member"]["display_name"] == "Anna" for c in detail["recent_care"])
        # After removal Anna gets no Telegram call but one stub edit per message that had buttons.
        to_anna = [
            c for c in h.session.calls[r.calls_before :] if getattr(c, "chat_id", None) == ANNA_ID
        ]
        edits = [c for c in to_anna if isinstance(c, EditMessageText)]
        assert len(edits) == len(to_anna), to_anna  # nothing but edits
        assert Counter(c.message_id for c in edits) == dict.fromkeys(
            (m.message_id for m in r.keyboards), 1
        )
        assert all(c.text == REMOVED_STUB and c.reply_markup is None for c in edits)
        assert all(not anna.buttons(anna.current_by_id(m.message_id)) for m in r.keyboards)

        # By the evening reminder she still gets nothing, and the photo request is in Alex's care message.
        mark = len(h.session.calls)
        await h.advance_to(h.local(0, 20, 30))
        assert [c for c in h.session.calls[mark:] if getattr(c, "chat_id", None) == ANNA_ID] == []
        photo = [
            o
            for o in await h.services.tasks.open_for_plant(r.monstera)
            if o.kind is TaskKind.photo_request
        ]
        assert [o.state for o in photo] == [TaskState.open]
        assert any(
            "photo, same angle as last time" in p.text for p in await h.care_message_pages(alex)
        )
        h.assert_private_only()
        report_traffic(h)


async def test_a_late_review_is_kept_as_history_and_changes_nothing(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with e2e_factory(load=False) as h:
        script_ai(h)
        review = WeeklyReviewOutput(
            review=WeeklyReview(
                trend=ReviewTrend.declining,
                working="More light helped.",
                change="Water a little less.",
                status_suggestion=None,
            ),
            health_digest="Declining for two weeks.",
        )
        h.ai.script("weekly_review", ok(review), repeat=True)
        await h.load_household(only=["fern"])
        fern = PlantId(h.ids["fern"])
        gate = h.claude.hold("weekly_review")
        job = next(j for j in h.container.jobs.list() if j.name == "ai.weekly_review")
        now = h.clock.now()
        runs = [asyncio.ensure_future(job.fn(now)) for _ in range(2)]  # the job fires twice at once
        for _ in range(200):
            if gate.waiting:
                break
            await asyncio.sleep(0.01)
        assert (
            gate.waiting == 1
        )  # the second run waits for the first one's key, it makes no call of its own
        revision = (await h.services.inventory.plant(fern)).revision

        # Meanwhile the admin corrects the species: the plant moved on while the answer was out.
        await h.services.inventory.set_species(
            await h.admin_actor(), fern, None, "Boston fern", None, confirmed=True
        )
        assert (await h.services.inventory.plant(fern)).revision > revision
        gate.release()
        await asyncio.gather(*runs)
        await h.settle()

        assert h.ai.calls("weekly_review") == 1
        rows = await h.query(select(AnalysisRow).where(AnalysisRow.route == Route.weekly_review))
        assert len(rows) == 1 and rows[0].superseded and not rows[0].applied
        assert rows[0].plant_revision == revision
        assert await h.services.health.latest_review(fern) is None  # nothing reached the health log
        (dossier,) = await h.query(select(DossierRow).where(DossierRow.plant_id == fern))
        assert dossier.health_digest != review.health_digest  # its digest was not replaced
        assert "Boston fern" in dossier.text  # the correction is in
        report_traffic(h)

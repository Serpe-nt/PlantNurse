"""Scenario T: snooze, claims and escalation (C7, C14)."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from plantnurse.db.models.core import OutboxRow
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    CareKind,
    CheckKind,
    ClaimState,
    NudgeKind,
    PlantStatus,
    ReadingLevel,
    TaskKind,
    TaskOrigin,
    UrgentAlertKind,
)
from plantnurse.domain.errors import Refused
from plantnurse.domain.nudges import NudgeStore, UrgentAlertContent
from plantnurse.domain.services import NewOccurrence
from tests.e2e.care_nudges.helpers_2 import (
    jump_to,
    nudges,
    open_items,
    pid,
    read,
    seed_healthy,
    sent_on,
    show_traffic,
    world,
)
from tests.e2e.harness import Harness

Factory = Callable[..., AbstractAsyncContextManager[Harness]]
DAY2, DAY3, DAY4, DAY5 = date(2026, 12, 2), date(2026, 12, 3), date(2026, 12, 4), date(2026, 12, 5)


async def morning(h: Harness, day: date) -> None:
    await jump_to(h, h.local(day, 5, 59))
    await h.advance_to(h.local(day, 8, 5))


async def test_snooze_is_offered_only_where_the_rules_allow(e2e_factory: Factory) -> None:
    async with world(e2e_factory, ["monstera", "calathea"]) as h:
        engine = h.container.get(Engine)
        await seed_healthy(h, "monstera")  # its watering is due Tue 1 Dec, latest day Wed 2 Dec
        await h.advance_by(timedelta(hours=1))
        (watering,) = await open_items(h, "monstera", TaskKind.water)
        assert watering.latest_on == DAY2 and watering.original_latest_on == DAY2
        (check,) = await open_items(h, "calathea", TaskKind.check)
        follow_up = await h.services.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=pid(h, "monstera"),
                kind=TaskKind.follow_up,
                origin=TaskOrigin.diagnosis_follow_up,
                due_on=DAY2,
                earliest_on=DAY2,
                latest_on=DAY3,
                idempotency_key="e2e2:follow_up:monstera",
            ),
        )
        # the Engine's limit: none for a critical plant's item and for a follow-up; latest day + 1 for a
        # healthy average watering
        assert await engine.snooze_limit(check.id) is None
        assert await engine.snooze_limit(follow_up.id) is None
        assert await engine.snooze_limit(watering.id) == DAY3
        await morning(h, DAY2)
        page = (await h.care_message_pages(h.alex, DAY2))[0]
        text = h.alex.text_of(page)
        assert "Monstera</b> - water" in text and "Calathea</b>" in text
        await h.alex.tap_item(page, "Calathea", "check")
        assert not [b for b in h.alex.buttons(page) if "Snooze" in b.text]
        await h.alex.tap(page, "Back to the list")
        await h.alex.tap_item(page, "Monstera", "water")
        assert [b for b in h.alex.buttons(page) if "Snooze to tomorrow" in b.text]
        # snoozing it to tomorrow (one day past its latest day) works, and nothing goes further
        with pytest.raises(Refused) as late:
            await h.services.tasks.snooze(await h.actor_of(h.alex), watering.id, DAY4)
        assert late.value.code == "past_limit"
        with pytest.raises(Refused) as never:
            await h.services.tasks.snooze(await h.actor_of(h.alex), check.id, DAY3)
        assert never.value.code == "not_allowed"
        with pytest.raises(Refused):
            await h.services.tasks.snooze(await h.actor_of(h.alex), follow_up.id, DAY3)
        await h.alex.tap(page, "Snooze to tomorrow")
        snoozed = await h.services.tasks.get(watering.id)
        assert snoozed.id == watering.id and snoozed.state.value == "snoozed"
        assert snoozed.snoozed_until == DAY3 and snoozed.original_latest_on == DAY2
        assert (
            len([o for o in await open_items(h, "monstera", TaskKind.water)]) == 1
        )  # no second occurrence
        # the next day the limit is reached: no further snooze is offered
        await morning(h, DAY3)
        assert (
            await engine.snooze_limit(watering.id) is None
        )  # tomorrow is past the limit: not offered
        with pytest.raises(Refused):
            await h.services.tasks.snooze(await h.actor_of(h.alex), watering.id, DAY4)
        assert (await h.services.tasks.get(watering.id)).original_latest_on == DAY2
        await show_traffic(h, "t_snooze")


async def test_a_stressed_plants_must_do_item_becomes_an_urgent_alert_two_days_late(
    e2e_factory: Factory,
) -> None:
    async with world(e2e_factory, ["fern"]) as h:
        fern = pid(h, "fern")
        assert (await h.services.inventory.plant(fern)).status is PlantStatus.stressed
        await h.advance_by(timedelta(hours=1))
        (check,) = await open_items(h, "fern", TaskKind.check)
        assert check.original_latest_on == DAY2  # the zero-width window of a stressed plant
        store = h.container.get(NudgeStore)
        for day in (DAY2, DAY3):
            await morning(h, day)
            assert not await nudges(h, NudgeKind.urgent_alert, day), (
                "not yet: two days after the latest day"
            )
            assert len(await nudges(h, NudgeKind.care_message, day)) == 1
        await morning(h, DAY4)  # latest day Wed 2 Dec + 2 days
        (alert,) = await nudges(h, NudgeKind.urgent_alert, DAY4)
        content = alert.content
        assert isinstance(content, UrgentAlertContent)
        assert content.payload.kind is UrgentAlertKind.overdue_trouble
        assert (
            content.payload.occurrence_id == check.id and content.payload.original_latest_on == DAY2
        )
        assert content.payload.status is PlantStatus.stressed
        assert set(await sent_on(h, NudgeKind.urgent_alert, DAY4)) == {
            h.alex.telegram_id,
            h.anna.telegram_id,
        }
        assert all(d.sent_at is not None for d in await store.deliveries(alert.id))
        await morning(h, DAY5)
        assert not await nudges(h, NudgeKind.urgent_alert, DAY5), "once per occurrence"
        assert (await h.services.tasks.get(check.id)).original_latest_on == DAY2
        await show_traffic(h, "t_escalation")


async def test_a_claim_shows_everywhere_expires_and_never_records_care(
    e2e_factory: Factory,
) -> None:
    async with world(e2e_factory, ["monstera"]) as h:
        alex, anna = h.alex, h.anna
        await seed_healthy(h, "monstera")
        await h.advance_by(timedelta(hours=1))
        (watering,) = await open_items(h, "monstera", TaskKind.water)
        waterings = len(await h.care_rows("monstera", CareKind.water))
        await morning(h, DAY2)
        page = (await h.care_message_pages(anna, DAY2))[0]
        await anna.tap_item(page, "Monstera", "water")
        await anna.tap(page, "I'll water this")
        for member in (alex, anna):  # "Anna is on it" in both chats
            (shown,) = await h.care_message_pages(member, DAY2)
            assert "Anna is on it" in member.text_of(shown)
        claimed = await h.services.tasks.get(watering.id)
        assert claimed.claim is not None and claimed.claim.state is ClaimState.active
        assert claimed.state.value == "open"
        assert len(await h.care_rows("monstera", CareKind.water)) == waterings, (
            "a claim records no care"
        )
        # two hours later the claim expires: only Anna is asked, Alex sees "claimed, not confirmed"
        await h.advance_to(h.local(DAY2, 10, 15))
        expired = await h.services.tasks.get(watering.id)
        assert expired.claim is not None and expired.claim.state is ClaimState.expired_unconfirmed
        (question,) = await nudges(h, NudgeKind.claim_question, DAY2)
        assert set(await sent_on(h, NudgeKind.claim_question, DAY2)) == {anna.telegram_id}
        assert any("Did you water" in m.text for m in anna.received())
        assert not any("Did you water" in m.text for m in alex.received())
        assert question.plant_id == pid(h, "monstera")
        (shown,) = await h.care_message_pages(alex, DAY2)
        assert "claimed by Anna, not confirmed" in alex.text_of(shown)
        # the claim expired once, and the outbox says so once
        events = await h.query(select(OutboxRow).where(OutboxRow.event_type == "claim_expired"))
        assert len(events) == 1
        await anna.tap(
            anna.received()[-1], "Not yet"
        )  # not watered: the item is free to be claimed again
        reopened = await h.services.tasks.get(watering.id)
        assert reopened.claim is None or reopened.claim.state is not ClaimState.active
        # a new claim at 18:30 is still active at 19:00: claimed must-do items stay in the reminder
        await jump_to(h, h.local(DAY2, 18, 29))
        await anna.tap_item(page, "Monstera", "water")
        await anna.tap(page, "I'll water this")
        claimed = await h.services.tasks.get(watering.id)
        assert claimed.claim is not None and claimed.claim.state is ClaimState.active
        await h.advance_to(h.local(DAY2, 19, 5))
        still = await h.services.tasks.get(watering.id)
        assert still.claim is not None and still.claim.state is ClaimState.active
        (reminder,) = await nudges(h, NudgeKind.evening_reminder, DAY2)
        assert set(await sent_on(h, NudgeKind.evening_reminder, DAY2)) == {
            alex.telegram_id,
            anna.telegram_id,
        }
        for member in (alex, anna):
            text = member.received()[-1].text
            assert "Monstera" in text and "Anna is on it" in text, reminder
        assert len(await h.care_rows("monstera", CareKind.water)) == waterings
        # a not-ready reading cancels the claim; still no care entry
        moist = await read(h, alex, "monstera", CheckKind.finger_depth, ReadingLevel.moist)
        assert moist.released_claim_ids == (watering.id,)
        released = await h.services.tasks.get(watering.id)
        assert released.claim is None or released.claim.state is ClaimState.released
        assert len(await h.care_rows("monstera", CareKind.water)) == waterings
        await show_traffic(h, "t_claims")

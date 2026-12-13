"""Scenario U: timing (quiet hours setting, a late care message and the evening reminder, the 20:00 cut-off)."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import UTC, date, time, timedelta

from aiogram.methods import SendMessage
from sqlalchemy import select

from plantnurse.db.models.engine import JobRunRow
from plantnurse.domain.enums import CheckKind, NudgeKind, NudgeState, ReadingLevel
from plantnurse.domain.errors import Refused
from plantnurse.domain.nudges import CareMessageContent, NudgeStore
from tests.e2e.care_nudges.helpers_2 import (
    chore_due,
    jump_to,
    nudges,
    pid,
    read,
    seed_healthy,
    sent_on,
    show_traffic,
    update_settings,
    world,
)
from tests.e2e.harness import Harness

Factory = Callable[..., AbstractAsyncContextManager[Harness]]
DAY1, DAY2, DAY3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)


async def sends_since(h: Harness, mark: int) -> list[SendMessage]:
    return [c for c in h.session.calls[mark:] if isinstance(c, SendMessage)]


async def test_a_late_care_message_is_not_followed_by_the_evening_reminder(
    e2e_factory: Factory,
) -> None:
    async with world(e2e_factory, ["monstera"]) as h:
        await seed_healthy(h, "monstera")
        # Settings refuse a care-message time inside quiet hours (22:00-07:00)
        for bad in (time(22, 30), time(6, 59)):
            try:
                await update_settings(h, care_round_time=bad)
            except Refused as refused:
                assert refused.code == "care_round_in_quiet_hours"
            else:
                raise AssertionError(f"{bad} was accepted")
        assert (await h.services.household.settings()).care_round_time == time(8, 0)

        # DAY1 is no care day: the monstera's window ends tomorrow. At 17:30 a ready reading opens a
        # must-do watering for today, so the care message is created and released at once.
        await jump_to(h, h.local(DAY1, 17, 25))
        await h.advance_to(h.local(DAY1, 17, 30))
        assert await nudges(h, NudgeKind.care_message, DAY1) == []
        mark = len(h.session.calls)
        recorded = await read(h, h.alex, "monstera", CheckKind.finger_depth, ReadingLevel.dry)
        assert recorded.opened_watering_id is not None
        await h.advance_by(timedelta(minutes=2))
        late = await nudges(h, NudgeKind.care_message, DAY1)
        assert len(late) == 1 and late[0].state is NudgeState.released
        sent = await sent_on(h, NudgeKind.care_message, DAY1)
        assert set(sent) == {h.alex.telegram_id, h.anna.telegram_id}
        assert all(
            h.local(DAY1, 17, 30).astimezone(UTC) <= t < h.local(DAY1, 17, 33).astimezone(UTC)
            for t in sent.values()
        )
        assert len(await sends_since(h, mark)) == 2  # one per member

        # 19:00 is 1.5 h later: inside the 3-hour gap, so nobody gets the reminder
        mark = len(h.session.calls)
        await h.advance_to(h.local(DAY1, 19, 5))
        ran = await h.query(
            select(JobRunRow).where(JobRunRow.run_key == f"engine.evening_reminder:{DAY1}")
        )
        assert len(ran) == 1, "the reminder job did run"
        assert await nudges(h, NudgeKind.evening_reminder, DAY1) == []
        assert await sends_since(h, mark) == []
        occurrence = await h.services.tasks.get(recorded.opened_watering_id)
        assert occurrence.is_must_do(DAY1) and occurrence.state.value == "open"

        # the control: the watering item is past its latest day by DAY2 and a healthy plant is reminded on the
        # latest day only, so a chore whose latest day is DAY2 is the item: 08:00 message, 19:00 is 11 h later
        await chore_due(h, "monstera", DAY2)
        await jump_to(h, h.local(DAY2, 5, 59))
        await h.advance_to(h.local(DAY2, 8, 5))
        morning = await nudges(h, NudgeKind.care_message, DAY2)
        assert len(morning) == 1 and morning[0].state is NudgeState.released
        morning_sent = await sent_on(h, NudgeKind.care_message, DAY2)
        assert all(t <= h.local(DAY2, 8, 1).astimezone(UTC) for t in morning_sent.values())
        await jump_to(h, h.local(DAY2, 18, 55))
        await h.advance_to(h.local(DAY2, 19, 5))
        reminders = await nudges(h, NudgeKind.evening_reminder, DAY2)
        assert len(reminders) == 1 and reminders[0].state is NudgeState.released
        assert set(await sent_on(h, NudgeKind.evening_reminder, DAY2)) == {
            h.alex.telegram_id,
            h.anna.telegram_id,
        }
        h.assert_private_only()
        await show_traffic(h, "u_late")


async def test_a_planned_message_that_misses_20_00_goes_out_the_next_morning(
    e2e_factory: Factory,
) -> None:
    async with world(e2e_factory, ["monstera"]) as h:
        await seed_healthy(h, "monstera")
        rotation = await chore_due(h, "monstera", DAY2)  # DAY2 is a care day by this item alone
        await jump_to(h, h.local(DAY2, 5, 59))
        await h.advance_to(h.local(DAY2, 7, 30))
        planned = await nudges(h, NudgeKind.care_message, DAY2)
        assert len(planned) == 1 and planned[0].state is NudgeState.planned
        assert planned[0].release_at == h.local(DAY2, 8, 0).astimezone(UTC)
        # the process is down from before 08:00 until 20:30, after the delivery cut-off
        mark = len(h.session.calls)
        await h.restart(crash=True, at=h.local(DAY2, 20, 30))
        assert await h.query(
            select(JobRunRow).where(JobRunRow.run_key == f"engine.evening_reminder:{DAY2}")
        )
        cancelled = await nudges(h, NudgeKind.care_message, DAY2)
        assert [n.state for n in cancelled] == [NudgeState.cancelled]
        assert await sends_since(h, mark) == [], "nothing routine goes out after 20:00"
        assert await sent_on(h, NudgeKind.care_message, DAY2) == {}
        assert await nudges(h, NudgeKind.evening_reminder, DAY2) == []
        # the next morning it is sent, with the items the cancelled message held
        await jump_to(h, h.local(DAY3, 5, 59))
        await h.advance_to(h.local(DAY3, 8, 5))
        nxt = await nudges(h, NudgeKind.care_message, DAY3)
        assert len(nxt) == 1 and nxt[0].state is NudgeState.released
        content = nxt[0].content
        assert isinstance(content, CareMessageContent)
        held = {i.occurrence_id for g in (*content.trouble, *content.rooms) for i in g.items}
        assert rotation.id in held
        sent = await sent_on(h, NudgeKind.care_message, DAY3)
        assert set(sent) == {h.alex.telegram_id, h.anna.telegram_id}
        store = h.container.get(NudgeStore)
        assert all(d.sent_at is not None for d in await store.deliveries(nxt[0].id))
        assert pid(h, "monstera") == (await h.services.tasks.get(rotation.id)).plant_id
        await show_traffic(h, "u_cutoff")

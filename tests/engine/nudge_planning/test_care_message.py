"""The care message: care days, one a day, the evaluation prerequisite, release and the evening gap."""

from __future__ import annotations

from datetime import timedelta

from plantnurse.container import JobRunner
from plantnurse.domain.care_advisor import ReportNotice
from plantnurse.domain.enums import DeliveryState, NudgeKind, NudgeState, TaskKind
from plantnurse.domain.nudges import CareMessageContent, EveningReminderContent, Nudge
from plantnurse.domain.services import Household, SettingsUpdate
from tests.engine.nudge_planning.conftest import NudgeWorld
from tests.engine.support import past_calibration


def items_of(content: object) -> list[int]:
    assert isinstance(content, CareMessageContent)
    return [int(i.occurrence_id) for g in (*content.trouble, *content.rooms) for i in g.items]


async def test_a_day_with_nothing_at_its_latest_day_makes_no_message(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    await past_calibration(nw.w)  # its watering is due today with a window to tomorrow
    await nw.settle()
    await nw.set_clock_time(8)
    await nw.set_clock_time(19)
    assert await nw.care_message() is None and nw.sink.handed == []


async def test_an_item_at_its_latest_day_gives_every_member_one_message_at_the_care_round(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w)
    await nw.settle()  # 06:00: evaluated
    occ = await nw.occurrence(plant, TaskKind.water, latest=nw.w.today)
    await nw.w.drain()
    await nw.set_clock_time(7, 30)
    message = await nw.care_message()
    assert message is not None and message.state is NudgeState.planned
    assert (
        message.release_at == nw.local(nw.w.today, 8)
        and message.idempotency_key == "care_message:2026-12-01"
    )
    assert nw.sink.handed == []  # nothing before the care round
    await nw.set_clock_time(8)
    admin, anna = await nw.members()
    assert [(d.member_id, n.id) for n, d in nw.sink.handed] == [
        (admin, message.id),
        (anna, message.id),
    ]
    assert occ in items_of(message.content)
    released = await nw.store.get(message.id)
    assert released.state is NudgeState.released
    states = [d.state for d in await nw.store.deliveries(message.id)]
    assert states == [DeliveryState.sent, DeliveryState.sent]
    await nw.set_clock_time(8, 30)
    assert len(nw.sink.handed) == 2  # a sent delivery is never sent again


async def test_a_preferred_care_day_with_items_inside_their_windows_makes_a_message(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    await past_calibration(nw.w)
    await nw.settle()
    assert await nw.care_message() is None  # nothing is at its latest day
    household = nw.w.container.get(Household)
    await household.update_settings(
        nw.w.admin, SettingsUpdate(preferred_care_days=(2,))
    )  # a Tuesday
    await nw.w.drain()
    message = await nw.care_message()
    assert message is not None and len(items_of(message.content)) >= 1


async def test_planning_twice_for_the_same_event_creates_one_nudge_and_one_delivery_each(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w)
    await nw.settle()
    await nw.occurrence(plant, TaskKind.water, latest=nw.w.today)
    await nw.w.drain()
    runner = nw.w.container.get(JobRunner)
    await runner.run_now("engine.plan", nw.clock.now())
    await nw.w.container.jobs.get("engine.plan").fn(nw.clock.now())
    await nw.w.drain()
    messages = await nw.nudges(NudgeKind.care_message)
    assert len(messages) == 1
    assert len(await nw.store.deliveries(messages[0].id)) == 2


async def test_no_care_message_is_planned_before_that_dates_evaluation_completed(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w)
    nw.at(5, 30)
    await nw.occurrence(plant, TaskKind.water, latest=nw.w.today)
    await nw.w.drain()
    assert await nw.care_message() is None  # the morning evaluation has not run
    await nw.set_clock_time(6)  # it runs, evaluation_completed is written, planning follows
    message = await nw.care_message()
    assert message is not None and message.release_at == nw.local(nw.w.today, 8)


async def test_a_must_do_item_after_the_message_went_out_waits_for_the_evening_reminder(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    first, second = await past_calibration(nw.w), await past_calibration(nw.w)
    await nw.settle()
    await nw.occurrence(first, TaskKind.water, latest=nw.w.today)
    await nw.w.drain()
    await nw.set_clock_time(8)
    assert len(nw.sink.handed) == 2
    await nw.set_clock_time(15)
    late = await nw.occurrence(second, TaskKind.water, latest=nw.w.today)
    await nw.w.drain()
    await nw.set_clock_time(15, 5)
    assert len(await nw.nudges(NudgeKind.care_message)) == 1 and len(nw.sink.handed) == 2
    await nw.set_clock_time(19)
    (reminder,) = await nw.nudges(NudgeKind.evening_reminder)
    assert isinstance(reminder.content, EveningReminderContent)
    assert late in [int(i.occurrence_id) for g in reminder.content.rooms for i in g.items]
    assert len(await nw.delivered(NudgeKind.evening_reminder)) == 2


async def test_a_must_do_item_on_a_day_without_a_message_makes_that_days_message_at_once(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w)
    await nw.settle()
    await nw.set_clock_time(8)
    await nw.set_clock_time(15)
    assert nw.sink.handed == []
    await nw.occurrence(plant, TaskKind.water, latest=nw.w.today)  # a ready reading would do this
    await nw.w.drain()
    await nw.set_clock_time(15, 1)
    (message,) = await nw.nudges(NudgeKind.care_message)
    assert message.release_at == nw.local(nw.w.today, 15)
    assert [n.kind for n, _ in nw.sink.handed] == [NudgeKind.care_message] * 2


async def test_the_message_is_revised_while_planned_and_cancelled_when_nothing_is_left(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    one, two = await past_calibration(nw.w), await past_calibration(nw.w)
    await nw.settle()
    first = await nw.occurrence(one, TaskKind.water, latest=nw.w.today)
    await nw.w.drain()
    second = await nw.occurrence(two, TaskKind.water, latest=nw.w.today)
    await nw.w.drain()
    (message,) = await nw.nudges(NudgeKind.care_message)
    assert {first, second} <= set(items_of((await nw.store.get(message.id)).content))
    for occ in (first, second):
        await nw.w.tasks.cancel(nw.w.admin, occ, reason="test")
    await nw.w.drain()
    # the other water items of those plants are due today with a window to tomorrow: not at their latest
    assert (await nw.store.get(message.id)).state is NudgeState.cancelled
    await nw.set_clock_time(8)
    assert nw.sink.handed == []


async def test_the_monthly_report_line_rides_in_exactly_one_care_message_and_never_makes_a_care_day(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w)
    nw.quiet_decisions()
    nw.care.report = ReportNotice(month="2026-11", line="Your monthly plant report is ready.")
    await nw.day_at(nw.w.today, 6)
    await nw.day_at(nw.w.today, 19)
    assert (
        await nw.care_message() is None and nw.care.announced == []
    )  # a report alone is no care day
    tomorrow = nw.w.today + timedelta(days=1)
    await nw.occurrence(plant, TaskKind.water, latest=tomorrow)
    await nw.w.drain()
    await nw.day_at(tomorrow, 6)
    await nw.day_at(tomorrow, 8)
    message = await nw.care_message(tomorrow)
    assert isinstance(message, Nudge) and isinstance(message.content, CareMessageContent)
    assert message.content.report_line == "Your monthly plant report is ready."
    assert nw.care.announced == ["2026-11"]
    later = tomorrow + timedelta(days=1)
    await nw.occurrence(plant, TaskKind.water, latest=later)
    await nw.w.drain()
    await nw.day_at(later, 6)
    await nw.day_at(later, 8)
    again = await nw.care_message(later)
    assert again is not None and isinstance(again.content, CareMessageContent)
    assert again.content.report_line is None and nw.care.announced == ["2026-11"]

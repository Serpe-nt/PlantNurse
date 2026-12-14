"""A healthy plant's ignored item does not nag every day (QA Q16); a risk photo or fix never makes a
care message alone (QA Q17). Stressed plants stay daily."""

from __future__ import annotations

from datetime import date, timedelta

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import NudgeKind, PlantStatus, TaskKind, TaskOrigin
from plantnurse.domain.ids import OccurrenceId
from plantnurse.domain.services import NewOccurrence
from tests.engine.nudge_planning.conftest import NudgeWorld, occurrences_of_content
from tests.engine.support import past_calibration


async def only(nw: NudgeWorld, *keep: OccurrenceId) -> None:
    """Cancel every other open item (chores and questions the engine made), so the walk sees these."""
    for occ in await nw.w.tasks.open_all():
        if occ.id not in keep:
            await nw.w.tasks.cancel(SYSTEM, occ.id, reason="test")
    await nw.w.drain()


async def walk(nw: NudgeWorld, first: date, days: int) -> tuple[list[int], list[int]]:
    """Offsets from `first` of the days with a care message and with an evening reminder."""
    messages: list[int] = []
    reminders: list[int] = []
    for n in range(days):
        day = first + timedelta(days=n)
        await nw.set_clock_time(8, day=day)
        if await nw.care_message(day) is not None:
            messages.append(n)
        await nw.set_clock_time(19, day=day)
        if await nw.nudges(NudgeKind.evening_reminder, day):
            reminders.append(n)
    return messages, reminders


async def test_a_healthy_plants_watering_ignored_for_12_days_nags_on_l_l1_l2_then_every_third_day(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w, sensitivity=None)
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    water = await nw.occurrence(plant, TaskKind.water, latest=first)
    await only(nw, water)
    messages, reminders = await walk(nw, first, 12)
    assert messages == [0, 1, 2, 5, 8, 11]
    assert reminders == [0]


async def test_a_stressed_plants_ignored_item_stays_daily_and_escalates(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w, sensitivity=None, status=PlantStatus.stressed)
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    water = await nw.occurrence(plant, TaskKind.water, latest=first)
    await only(nw, water)
    messages, reminders = await walk(nw, first, 5)
    assert messages == [0, 1, 2, 3, 4]
    assert reminders == [0, 1, 2, 3, 4]
    assert await nw.nudges(
        NudgeKind.urgent_alert, first + timedelta(days=2)
    )  # escalation unchanged


async def test_a_household_with_only_a_risk_photo_or_fix_gets_no_message_and_the_item_rides_along(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w, sensitivity=None)
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    photo = await nw.w.tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=plant,
            kind=TaskKind.photo_request,
            origin=TaskOrigin.photo_request,
            due_on=first,
            earliest_on=first,
            latest_on=first,
            idempotency_key="nudge-test:risk-photo",
            source_ref=f"risk_photo:{plant}",
        ),
    )
    fix = await nw.occurrence(plant, TaskKind.risk_fix, origin=TaskOrigin.risk_fix)
    await only(nw, photo.id, fix)
    messages, reminders = await walk(nw, first, 2)
    assert messages == []  # its latest day and the day after: nothing goes out
    assert reminders == []  # and no evening reminder for an item that rides along (E2)
    # a real item turns up on day 2: the risk items ride along in that day's message
    third = first + timedelta(days=2)
    water = await nw.occurrence(plant, TaskKind.water, due=third, latest=third)
    await nw.w.drain()
    await nw.set_clock_time(8, day=third)
    message = await nw.care_message(third)
    assert message is not None
    assert {photo.id, fix, water} <= set(occurrences_of_content(message))

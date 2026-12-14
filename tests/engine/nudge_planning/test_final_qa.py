"""Final QA round (2026-12-13), findings E1 to E4: one shared back-off phase, no reminder for an item
that rides along, intake questions riding along (two to a message), an item created already overdue."""

from __future__ import annotations

from datetime import timedelta

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import TaskKind, TaskOrigin
from plantnurse.domain.services import NewOccurrence
from tests.engine.nudge_planning.conftest import NudgeWorld, occurrences_of_content
from tests.engine.nudge_planning.test_backoff import only, walk
from tests.engine.support import past_calibration


async def test_e1_three_staggered_ignored_items_do_not_make_every_day_a_care_day(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plants = [await past_calibration(nw.w, sensitivity=None) for _ in range(3)]
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    ids = [
        await nw.occurrence(
            p, TaskKind.water, due=first + timedelta(days=i), latest=first + timedelta(days=i)
        )
        for i, p in enumerate(plants)
    ]
    await only(nw, *ids)
    messages, reminders = await walk(nw, first, 20)
    # their own three days each (0-4), then one phase from the earliest start: 5, 8, 11, ...
    assert messages == [0, 1, 2, 3, 4, 5, 8, 11, 14, 17]
    assert reminders == [0, 1, 2]  # each item's start day only


async def test_e2_a_risk_photo_and_fix_alone_get_no_evening_reminder(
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
    messages, reminders = await walk(nw, first, 4)
    assert messages == [] and reminders == []


async def test_e3_intake_questions_ride_along_two_to_a_care_message(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plants = [await past_calibration(nw.w, sensitivity=None) for _ in range(6)]
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    day = timedelta(days=1)
    # five questions, due: p1 and p2 a day early, then p0, p3, p4 on the day
    dues = {0: first, 1: first - day, 2: first - day, 3: first, 4: first}
    questions = {
        i: await nw.occurrence(
            plants[i], TaskKind.intake_question, due=due, origin=TaskOrigin.intake_question
        )
        for i, due in dues.items()
    }
    water = await nw.occurrence(plants[5], TaskKind.water, latest=first)
    await only(nw, water, *questions.values())
    # the questions alone make no care day; the watering does: day 0, 1, 2
    asked: list[set[int]] = []
    for n in range(3):
        d = first + n * day
        await nw.set_clock_time(8, day=d)
        message = await nw.care_message(d)
        assert message is not None
        ids = set(occurrences_of_content(message))
        asked.append({i for i, q in questions.items() if q in ids})
        assert water in ids
        for i in asked[-1]:  # answered: the next message offers the next ones
            await nw.w.tasks.cancel(SYSTEM, questions[i], reason="answered")
        await nw.w.drain()
        await nw.set_clock_time(19, day=d)
    assert asked == [{1, 2}, {0, 3}, {4}]  # earliest due first, then plant ID


async def test_e3_intake_questions_alone_never_send_a_message(nudge_world: NudgeWorld) -> None:
    nw = nudge_world
    plants = [await past_calibration(nw.w, sensitivity=None) for _ in range(4)]
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    questions = [
        await nw.occurrence(p, TaskKind.intake_question, origin=TaskOrigin.intake_question)
        for p in plants
    ]
    await only(nw, *questions)
    messages, reminders = await walk(nw, first, 10)
    assert messages == [] and reminders == []


async def test_e4_an_item_created_already_overdue_is_announced_from_its_creation_day(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w, sensitivity=None)
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    water = await nw.occurrence(
        plant, TaskKind.water, due=first - timedelta(days=5), latest=first - timedelta(days=4)
    )
    await only(nw, water)
    messages, reminders = await walk(nw, first, 7)
    assert messages == [0, 1, 2, 5]
    assert reminders == [0]

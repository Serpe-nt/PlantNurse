"""Lapse and cadence questions (care-rules.md 7.11, QA round 3): items left in 3 released care messages
lapse; the first lapse of a plant's chore kind asks one cadence question."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from plantnurse.container import JobRunner
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    CHORE_KINDS,
    ChoreCadence,
    NudgeState,
    PlantStatus,
    TaskKind,
    TaskOrigin,
)
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.nudges import CareMessageContent
from plantnurse.domain.services import NewOccurrence, Occurrence
from plantnurse.engine.care_windows.cadence import Cadences
from plantnurse.engine.care_windows.lapse import can_lapse
from plantnurse.engine.nudge_planning.content import occurrence_plants
from tests.engine.nudge_planning.conftest import NudgeWorld, occurrences_of_content
from tests.engine.nudge_planning.test_backoff import only
from tests.engine.support import AVG, past_calibration
from tests.fakes import factories

DAYS = 40
DAY = timedelta(days=1)


async def only_holding(nw: NudgeWorld, gardener: PlantId, *keep: OccurrenceId) -> None:
    """`only`, and the gardener's other chore kinds held far off, so recurrence makes none of its own."""
    await only(nw, *keep)
    kept = {(o.plant_id, o.kind) for o in [await nw.w.tasks.get(i) for i in keep]}
    far = nw.w.today + 300 * DAY
    for kind in sorted(CHORE_KINDS):
        if (gardener, kind) not in kept:
            await nw.occurrence(
                gardener, kind, due=far, earliest=far, latest=far, origin=TaskOrigin.recurrence
            )
    await nw.w.drain()


async def test_a_40_day_walk_each_ignored_item_lapses_after_3_messages(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    driver = await past_calibration(nw.w, sensitivity=None, status=PlantStatus.stressed)
    gardener = await past_calibration(nw.w, sensitivity=AVG)  # a class: its chores apply
    askers = [await past_calibration(nw.w, sensitivity=None) for _ in range(4)]
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    day = timedelta(days=1)
    water = await nw.occurrence(driver, TaskKind.water, latest=first)  # a care day every day
    chores = {
        kind: await nw.occurrence(
            gardener,
            kind,
            due=first,
            earliest=first - day,
            latest=first,
            origin=TaskOrigin.recurrence,
        )
        for kind in (TaskKind.rotate, TaskKind.clean_leaves, TaskKind.pest_check)
    }
    questions = [
        await nw.occurrence(
            p,
            TaskKind.intake_question,
            due=first,
            earliest=first,
            latest=first + 6 * day,
            origin=TaskOrigin.intake_question,
        )
        for p in askers
    ]
    fix = await nw.occurrence(
        gardener,
        TaskKind.risk_fix,
        due=first,
        earliest=first,
        latest=first + 6 * day,
        origin=TaskOrigin.risk_fix,
    )
    photo = (
        await nw.w.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=gardener,
                kind=TaskKind.photo_request,
                origin=TaskOrigin.photo_request,
                due_on=first,
                earliest_on=first,
                latest_on=first + 6 * day,
                idempotency_key="lapse-test:risk-photo",
                source_ref=f"risk_photo:{gardener}",
            ),
        )
    ).id
    tracked: list[OccurrenceId] = [water, *chores.values(), *questions, fix, photo]
    await only_holding(nw, gardener, *tracked)

    listed: dict[OccurrenceId, list[int]] = {i: [] for i in tracked}  # named by the message
    seen: dict[OccurrenceId, list[int]] = {
        i: [] for i in tracked
    }  # shown, not behind a More button
    asked: list[tuple[int, TaskKind, int]] = []
    for n in range(DAYS):
        d: date = first + n * day
        await nw.set_clock_time(8, day=d)
        message = await nw.care_message(d)
        assert message is not None and message.state is NudgeState.released, n
        assert isinstance(message.content, CareMessageContent)
        ids = set(occurrences_of_content(message))
        shown = {o for o, _ in occurrence_plants(message.content, shown_only=True)}
        assert sum(1 for q in questions if q in ids) <= 2, n  # two intake questions at most
        for i in tracked:
            if i in ids:
                listed[i].append(n)
            if i in shown:
                seen[i].append(n)
        asked += [(int(q.plant_id), q.kind, n) for q in message.content.cadence_questions]
        await nw.set_clock_time(19, day=d)

    print("L1 walk, days each item was listed:")
    for name, occ in [*((k.value, i) for k, i in chores.items()), ("fix", fix), ("photo", photo)]:
        print(f"  {name}: {listed[occ]}")
    for n, q in enumerate(questions):
        print(f"  intake {n}: {listed[q]}")
    print("  cadence questions (plant, kind, day):", sorted(asked))
    for kind, occ in chores.items():
        assert listed[occ][:3] == [0, 1, 2] and 3 not in listed[occ], (
            kind
        )  # lapsed at the 4th planning
    rotate_days = listed[chores[TaskKind.rotate]]
    assert 8 <= rotate_days[3] <= 17  # its window, an interval (14 days) on
    # the second lapse counts from the due day (17), not the window's start: listed 10 to 19, gone on 20
    assert {17, 18, 19} <= set(rotate_days) and 20 not in rotate_days
    # one cadence question per plant and kind, on the day of the first lapse
    mine = [a for a in asked if a[0] == int(gardener) and a[1] in chores]
    assert any(a[2] > 5 for a in mine)  # nobody answered: asked again when a chore lapses again
    asked_of_chores = [a for a in mine if a[2] <= 5]
    # at most two questions in a message, oldest first: the third kind waits for the next one
    assert sorted(asked_of_chores) == [
        (int(gardener), TaskKind.clean_leaves, 3),
        (int(gardener), TaskKind.pest_check, 3),
        (int(gardener), TaskKind.rotate, 4),
    ]
    # intake questions rotate: the first two lapse after 3 messages, the next two get their turn
    assert [listed[q][:3] for q in questions] == [[0, 1, 2], [0, 1, 2], [3, 4, 5], [3, 4, 5]]
    assert all(listed[q] for q in questions)
    # the gardener's three chores fill its three places: the risk fix and the risk photo ride behind a More
    # button (nudges.md 3 rule 11) and are not an ignored round until the chores lapse and they are shown
    assert seen[fix][:3] == [3, 4, 5] and 6 not in seen[fix]  # lapsed after 3 shown messages
    assert min(i for i in seen[fix] if i > 5) >= 30  # the risk fix returns 30 days later
    assert seen[photo] == [3, 4, 5]  # withdrawn, the next monthly one is care's
    assert listed[water] == list(range(DAYS))  # waterings never lapse


async def test_a_pending_cadence_question_waits_for_the_next_care_message(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    carer = await past_calibration(nw.w, sensitivity=None)
    gardener = await past_calibration(nw.w, sensitivity=AVG)  # a class: its chores apply
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    day = timedelta(days=1)
    water = await nw.occurrence(carer, TaskKind.water, latest=first)  # care days 0, 1, 2, 5, 8
    rotate = await nw.occurrence(
        gardener,
        TaskKind.rotate,
        due=first,
        earliest=first,
        latest=first,
        origin=TaskOrigin.recurrence,
    )
    await only_holding(nw, gardener, water, rotate)
    carried: dict[int, tuple[tuple[int, TaskKind], ...]] = {}
    for n in range(9):
        d = first + n * day
        await nw.set_clock_time(8, day=d)
        message = await nw.care_message(d)
        if message is not None:
            assert isinstance(message.content, CareMessageContent)
            carried[n] = tuple((int(q.plant_id), q.kind) for q in message.content.cadence_questions)
        await nw.set_clock_time(19, day=d)
    assert sorted(carried) == [0, 1, 2, 5, 8]  # the lapse made no care day
    assert carried == {
        0: (),
        1: (),
        2: (),
        5: ((int(gardener), TaskKind.rotate),),  # lapsed on day 3, asked at the next message
        8: (),  # asked once
    }


async def test_upcoming_agrees_with_the_lapse_and_caps_intake_questions(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    gardener = await past_calibration(nw.w, sensitivity=AVG)  # a class: its chores apply
    askers = [await past_calibration(nw.w, sensitivity=None) for _ in range(5)]
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    day = timedelta(days=1)
    rotate = await nw.occurrence(
        gardener,
        TaskKind.rotate,
        due=first,
        earliest=first,
        latest=first,
        origin=TaskOrigin.recurrence,
    )
    questions = [
        await nw.occurrence(
            p,
            TaskKind.intake_question,
            due=first,
            earliest=first,
            latest=first + 6 * day,
            origin=TaskOrigin.intake_question,
        )
        for p in askers
    ]
    await only_holding(nw, gardener, rotate, *questions)
    for n in range(3):  # the chore is listed in three released care messages
        await nw.set_clock_time(8, day=first + n * day)
        await nw.set_clock_time(19, day=first + n * day)
    nw.at(7, day=first + 3 * day)  # before planning lapses it
    upcoming = await nw.w.engine.upcoming(first + 3 * day, 10)
    assert not any(d.is_care_day for d in upcoming.days)  # the lapsing chore makes no care day
    # a care day with five intake questions open lists two of them
    water = await nw.occurrence(askers[0], TaskKind.water, latest=first + 4 * day)
    upcoming = await nw.w.engine.upcoming(first + 3 * day, 3)
    listed = set(upcoming.days[1].occurrence_ids)
    assert water in listed and sum(1 for q in questions if q in listed) == 2


def _item(kind: TaskKind, origin: TaskOrigin, source_ref: str | None = None) -> Occurrence:
    return factories.occurrence(1, 1, kind=kind, origin=origin).model_copy(
        update={"source_ref": source_ref}
    )


@pytest.mark.parametrize(
    ("item", "lapses"),
    [
        (_item(TaskKind.check, TaskOrigin.decision), False),
        (_item(TaskKind.reservoir_check, TaskOrigin.decision), False),
        (_item(TaskKind.water, TaskOrigin.decision), False),
        (_item(TaskKind.water_change, TaskOrigin.recurrence), False),
        (_item(TaskKind.flush, TaskOrigin.recurrence), False),
        (_item(TaskKind.follow_up, TaskOrigin.diagnosis_follow_up), False),
        (_item(TaskKind.photo_request, TaskOrigin.photo_request, "episode:7"), False),
        (_item(TaskKind.pest_check, TaskOrigin.pest_protocol), False),
        (_item(TaskKind.pest_treatment, TaskOrigin.pest_protocol), False),
        (_item(TaskKind.rotate, TaskOrigin.recurrence), True),
        (_item(TaskKind.pest_check, TaskOrigin.recurrence), True),
        (_item(TaskKind.intake_question, TaskOrigin.intake_question), True),
        (_item(TaskKind.risk_fix, TaskOrigin.risk_fix), True),
        (_item(TaskKind.photo_request, TaskOrigin.photo_request, "risk_photo:1"), True),
    ],
)
def test_only_chores_questions_risk_fixes_and_risk_photos_can_lapse(
    item: Occurrence, lapses: bool
) -> None:
    assert can_lapse(item) is lapses


async def _gardener_world(nw: NudgeWorld) -> tuple[PlantId, PlantId, OccurrenceId, date]:
    """A healthy plant's watering (care days 0, 1, 2, 5, 8) and another plant to hold chores."""
    carer = await past_calibration(nw.w, sensitivity=None)
    gardener = await past_calibration(nw.w, sensitivity=AVG)  # a class: its chores apply
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    water = await nw.occurrence(carer, TaskKind.water, latest=first)
    return carer, gardener, water, first


async def _three_rounds(nw: NudgeWorld, first: date) -> None:
    for n in range(3):
        await nw.set_clock_time(8, day=first + n * DAY)
        await nw.set_clock_time(19, day=first + n * DAY)


async def _chore(nw: NudgeWorld, plant: PlantId, kind: TaskKind, first: date) -> OccurrenceId:
    return await nw.occurrence(
        plant, kind, due=first, earliest=first, latest=first, origin=TaskOrigin.recurrence
    )


async def test_a_half_as_often_chore_lapses_by_the_doubled_interval(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    _, gardener, water, first = await _gardener_world(nw)
    await nw.w.engine.set_chore_cadence(nw.w.admin, gardener, TaskKind.rotate, ChoreCadence.half)
    rotate = await _chore(nw, gardener, TaskKind.rotate, first)
    await only_holding(nw, gardener, water, rotate)
    await _three_rounds(nw, first)
    await nw.set_clock_time(8, day=first + 3 * DAY)
    assert (await nw.w.tasks.get(rotate)).due_on == first + (3 + 28) * DAY  # 14 days doubled


async def test_planning_twice_on_the_day_lapses_once_and_asks_one_question(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    _, gardener, water, first = await _gardener_world(nw)
    rotate = await _chore(nw, gardener, TaskKind.rotate, first)
    await only_holding(nw, gardener, water, rotate)
    await _three_rounds(nw, first)
    d3 = first + 3 * DAY
    await nw.set_clock_time(8, day=d3)  # lapses it; no care day, so no message
    lapsed = await nw.w.tasks.get(rotate)
    assert lapsed.due_on == d3 + 14 * DAY and await nw.care_message(d3) is None
    runner = nw.w.container.get(JobRunner)
    for _ in range(2):
        await runner.run_now("engine.plan", nw.clock.now())
        await nw.w.drain()
    assert await nw.w.tasks.get(rotate) == lapsed  # not lapsed again
    assert list(await Cadences(nw.w.container).pending()) == [(gardener, TaskKind.rotate)]


@pytest.mark.parametrize("answer", list(ChoreCadence))
async def test_an_answer_to_the_cadence_question_clears_it(
    nudge_world: NudgeWorld, answer: ChoreCadence
) -> None:
    nw = nudge_world
    _, gardener, water, first = await _gardener_world(nw)
    rotate = await _chore(nw, gardener, TaskKind.rotate, first)
    await only_holding(nw, gardener, water, rotate)
    await _three_rounds(nw, first)
    await nw.set_clock_time(8, day=first + 3 * DAY)  # lapsed: the question is pending
    assert await Cadences(nw.w.container).pending()
    await nw.w.engine.set_chore_cadence(nw.w.admin, gardener, TaskKind.rotate, answer)
    assert await Cadences(nw.w.container).pending() == {}
    assert await Cadences(nw.w.container).asked(gardener, TaskKind.rotate)
    for n in (4, 5):  # the next care message (day 5) does not carry it
        d = first + n * DAY
        await nw.set_clock_time(8, day=d)
        message = await nw.care_message(d)
        if message is not None:
            assert isinstance(message.content, CareMessageContent)
            assert message.content.cadence_questions == ()
    assert await nw.care_message(first + 5 * DAY) is not None

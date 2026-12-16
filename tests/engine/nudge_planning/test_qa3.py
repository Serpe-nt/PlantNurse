"""QA round 3 on lapse: the cut-over day, delivered rounds only, the question cap, re-dates through
applicability, carried items in Upcoming, the pest watch and seasonal advice (care-rules.md 7.11)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from plantnurse.clock import ManualClock
from plantnurse.container import JobRunner
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.care_advisor import PestProtocolView
from plantnurse.domain.enums import (
    CHORE_KINDS,
    ChoreCadence,
    DeliveryReason,
    Language,
    NudgeKind,
    NudgeState,
    PestPhase,
    PestType,
    PlantStatus,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.ids import OccurrenceId, OperationId, PlantId, ProtocolId
from plantnurse.domain.nudges import CareMessageContent, DeliveryFailed
from plantnurse.domain.services import CompletionInput, NewOccurrence
from plantnurse.engine.care_windows import constants as cwk
from plantnurse.engine.care_windows.cadence import Cadences
from plantnurse.engine.nudge_planning.planner import Planner
from tests.engine.nudge_planning.conftest import NudgeWorld
from tests.engine.nudge_planning.test_backoff import only
from tests.engine.support import AVG, past_calibration

DAY = timedelta(days=1)


@pytest.fixture
def manual_clock(request: pytest.FixtureRequest) -> ManualClock:
    """06:00 in Berlin on the day the test asks for (default: the suites' own day)."""
    start = getattr(request, "param", datetime(2026, 12, 1, 5, 0, tzinfo=UTC))
    return ManualClock(start)


async def day_of_messages(nw: NudgeWorld, d: date) -> CareMessageContent | None:
    await nw.set_clock_time(8, day=d)
    message = await nw.care_message(d)
    await nw.set_clock_time(19, day=d)
    if message is None or message.state is not NudgeState.released:
        return None
    assert isinstance(message.content, CareMessageContent)
    return message.content


async def hold_other_chores(nw: NudgeWorld, plant: PlantId, keep: set[TaskKind]) -> None:
    """Every chore kind of the plant that is not kept, open far off: recurrence makes none of its own."""
    far = nw.w.today + 300 * DAY
    for kind in sorted(CHORE_KINDS - keep):
        await nw.occurrence(plant, kind, due=far, origin=TaskOrigin.recurrence)
    await nw.w.drain()


async def gardener_chores(
    nw: NudgeWorld, plants: list[PlantId], kinds: tuple[TaskKind, ...]
) -> dict[tuple[PlantId, TaskKind], OccurrenceId]:
    """Each gardener's chores of these kinds, due today and nothing else of its own."""
    first = nw.w.today
    made = {
        (p, kind): await nw.occurrence(
            p, kind, due=first, earliest=first - DAY, latest=first, origin=TaskOrigin.recurrence
        )
        for p in plants
        for kind in kinds
    }
    return made


# -- item 1: the first planning after the upgrade --------------------------------------------------


async def test_the_first_planning_after_the_upgrade_lapses_nothing(
    nudge_world: NudgeWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Old messages never count: a store full of released messages makes no burst of lapses."""
    nw = nudge_world

    async def before_the_rule(self: Planner, day: date, plants: object, open_items: list) -> list:  # type: ignore[type-arg]
        return open_items  # the code that shipped before: no lapse, no cut-over day

    monkeypatch.setattr(Planner, "_lapse", before_the_rule)
    driver = await past_calibration(nw.w, sensitivity=None, status=PlantStatus.stressed)
    for _ in range(11):
        await past_calibration(nw.w, sensitivity=AVG)
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    await nw.occurrence(driver, TaskKind.water, latest=first)
    cadences = Cadences(nw.w.container)
    for n in range(14):
        assert await day_of_messages(nw, first + n * DAY) is not None
    assert await cadences.lapse_since() is None
    chores_before = {o.id: o.due_on for o in await nw.w.tasks.open_all()}
    monkeypatch.undo()  # the upgrade

    day14 = first + 14 * DAY
    content = await day_of_messages(nw, day14)
    assert content is not None and content.cadence_questions == ()
    assert await cadences.lapse_since() == day14
    assert await cadences.pending() == {}
    assert all(
        o.due_on == chores_before[o.id]
        for o in await nw.w.tasks.open_all()
        if o.id in chores_before
    )  # nothing was re-dated
    for n in (15, 16):
        content = await day_of_messages(nw, first + n * DAY)
        assert content is not None and content.cadence_questions == ()
    # three delivered rounds from the cut-over day on: the first lapses come on day 17, two questions at most
    content = await day_of_messages(nw, first + 17 * DAY)
    assert content is not None and await cadences.pending()
    assert len(content.cadence_questions) <= cwk.CADENCE_QUESTIONS_PER_MESSAGE


# -- item 2: only delivered rounds count -----------------------------------------------------------


async def test_a_round_nobody_received_is_not_an_ignored_round(nudge_world: NudgeWorld) -> None:
    nw = nudge_world
    driver = await past_calibration(nw.w, sensitivity=None, status=PlantStatus.stressed)
    gardener = await past_calibration(nw.w, sensitivity=AVG)
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    water = await nw.occurrence(driver, TaskKind.water, latest=first)
    rotate = await nw.occurrence(
        gardener,
        TaskKind.rotate,
        due=first + 2 * DAY,
        earliest=first - DAY,
        latest=first + 9 * DAY,
        origin=TaskOrigin.recurrence,
    )
    await only(nw, water, rotate)
    await hold_other_chores(nw, gardener, {TaskKind.rotate})
    real = nw.sink.deliver
    down = {first + n * DAY for n in (0, 1, 2, 3, 7)}  # Telegram is unreachable on these days

    async def outage(nudge, delivery):  # type: ignore[no-untyped-def]
        if nudge.kind is NudgeKind.care_message and nudge.local_date in down:
            return DeliveryFailed(reason=DeliveryReason.rejected)
        return await real(nudge, delivery)

    nw.sink.deliver = outage  # type: ignore[method-assign]
    cadences = Cadences(nw.w.container)
    asked: dict[int, tuple[int, ...]] = {}
    for n in range(10):
        content = await day_of_messages(nw, first + n * DAY)
        assert content is not None
        asked[n] = tuple(int(q.plant_id) for q in content.cadence_questions)
        if n == 6:  # three delivered rounds from the due day (4, 5, 6) have not lapsed it yet
            assert (await nw.w.tasks.get(rotate)).due_on == first + 2 * DAY
            assert await cadences.pending() == {}
        if n == 7:  # the 8th planning lapses it and asks; that message reaches nobody
            assert (await nw.w.tasks.get(rotate)).due_on > first + 2 * DAY
            assert (gardener, TaskKind.rotate) in await cadences.pending()
        if n == 8:  # asked again, because the first carrying never arrived
            assert (gardener, TaskKind.rotate) in await cadences.pending()
        if n == 9:  # the second carrying was received: asked, never again
            assert await cadences.pending() == {}
            assert await cadences.asked(gardener, TaskKind.rotate)
    assert asked[7] == (int(gardener),) and asked[8] == (int(gardener),)
    assert asked[9] == ()
    assert all(not asked[n] for n in range(7))


# -- item 3: at most two questions in a message ----------------------------------------------------


async def test_a_care_message_carries_two_cadence_questions_oldest_first(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    driver = await past_calibration(nw.w, sensitivity=None, status=PlantStatus.stressed)
    plants = [await past_calibration(nw.w, sensitivity=AVG) for _ in range(2)]
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    water = await nw.occurrence(driver, TaskKind.water, latest=first)
    kinds = (TaskKind.rotate, TaskKind.clean_leaves, TaskKind.pest_check)
    chores = await gardener_chores(nw, plants, kinds)
    await only(nw, water, *chores.values())
    for p in plants:
        await hold_other_chores(nw, p, set(kinds))
    cadences = Cadences(nw.w.container)
    walk = []
    for n in range(8):
        content = await day_of_messages(nw, first + n * DAY)
        assert content is not None
        walk.append([(int(q.plant_id), q.kind.value) for q in content.cadence_questions])
    assert all(len(w) <= cwk.CADENCE_QUESTIONS_PER_MESSAGE for w in walk)
    assert walk[:3] == [[], [], []]
    flat = [q for w in walk[3:] for q in w]
    assert len(flat) == len(set(flat)) == 6  # six waiting, each asked once
    assert [len(w) for w in walk[3:6]] == [2, 2, 2]
    assert flat == sorted(flat)  # same day pending: by plant, then kind
    assert await cadences.pending() == {}


# -- item 4: re-dates go through applicability -----------------------------------------------------


@pytest.mark.parametrize(
    ("manual_clock", "stays_open"),
    [
        (datetime(2026, 9, 1, 4, 0, tzinfo=UTC), True),  # re-dated to 18 September: a feeding month
        (datetime(2026, 9, 20, 4, 0, tzinfo=UTC), False),  # 7 October: the plant rests
    ],
    indirect=["manual_clock"],
)
async def test_a_lapsed_feed_is_never_re_dated_into_the_resting_months(
    nudge_world: NudgeWorld, stays_open: bool
) -> None:
    nw = nudge_world
    driver = await past_calibration(nw.w, sensitivity=None, status=PlantStatus.stressed)
    gardener = await past_calibration(nw.w, sensitivity=AVG)
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    water = await nw.occurrence(driver, TaskKind.water, latest=first)
    feed = await nw.occurrence(
        gardener,
        TaskKind.feed,
        due=first,
        earliest=first - DAY,
        latest=first + 3 * DAY,
        origin=TaskOrigin.recurrence,
    )
    await only(nw, water, feed)
    await hold_other_chores(nw, gardener, {TaskKind.feed})
    for n in range(4):
        await day_of_messages(nw, first + n * DAY)
    after = await nw.w.tasks.get(feed)
    if stays_open:
        assert after.state is TaskState.open and after.due_on == first + 3 * DAY + 14 * DAY
    else:
        assert after.state is TaskState.superseded
        assert not [
            o
            for o in await nw.w.tasks.open_for_plant(gardener)
            if o.kind is TaskKind.feed and o.due_on.month >= 10 and o.due_on.year == first.year
        ]


# -- item 6: Upcoming sees the carried items -------------------------------------------------------


async def test_upcoming_calls_the_day_after_a_missed_cut_off_a_care_day(
    nudge_world: NudgeWorld,
) -> None:
    """A message that missed the cut-off is carried: planning makes the next morning a care day, and
    the same-morning Upcoming says so too."""
    nw = nudge_world
    plant = await past_calibration(nw.w, sensitivity=None)
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    water = await nw.occurrence(plant, TaskKind.water, latest=first)  # care days 0, 1, 2, 5, 8
    await only(nw, water)
    for n in range(5):
        await day_of_messages(nw, first + n * DAY)
    day5 = first + 5 * DAY
    await nw.set_clock_time(7, day=day5)  # planned, then the evening: past the cut-off, cancelled
    nw.at(20, 30, day=day5)
    await nw.settle()
    cut = await nw.care_message(day5)
    assert cut is not None and cut.state is NudgeState.cancelled
    day6 = first + 6 * DAY
    nw.at(5, 30, day=day6)
    upcoming = await nw.w.engine.upcoming(day6, 3)
    assert upcoming.days[0].is_care_day and water in set(upcoming.days[0].occurrence_ids)
    assert not upcoming.days[1].is_care_day  # day 7 is nobody's
    await nw.set_clock_time(8, day=day6)
    message = await nw.care_message(day6)  # reality: the carried item made the care day
    assert message is not None and message.state is NudgeState.released


# -- items 11 and 12: the pest watch lapses, seasonal advice rides along -------------------------


async def test_the_pest_watch_inspection_is_re_dated_a_full_interval_later_without_a_question(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    driver = await past_calibration(nw.w, sensitivity=None, status=PlantStatus.stressed)
    plant = await past_calibration(nw.w, sensitivity=AVG)
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    water = await nw.occurrence(driver, TaskKind.water, latest=first)
    watch = (
        await nw.w.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=plant,
                kind=TaskKind.pest_check,
                origin=TaskOrigin.pest_protocol,
                due_on=first,
                earliest_on=first - 5 * DAY,
                latest_on=first + 5 * DAY,
                idempotency_key="qa3:watch",
                source_ref="protocol:1",
            ),
        )
    ).id
    await only(nw, water, watch)
    await hold_other_chores(nw, plant, set())
    for n in range(4):
        await day_of_messages(nw, first + n * DAY)
    moved = await nw.w.tasks.get(watch)
    assert moved.state is TaskState.open and moved.due_on == first + 3 * DAY + 30 * DAY
    assert await Cadences(nw.w.container).pending() == {}  # a watch is no chore the member can set


async def test_seasonal_advice_never_makes_a_care_day_and_lapses(nudge_world: NudgeWorld) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w, sensitivity=None)
    other = await past_calibration(nw.w, sensitivity=None)
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    advice = (
        await nw.w.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=plant,
                kind=TaskKind.seasonal_advice,
                origin=TaskOrigin.seasonal_advice,
                due_on=first,
                earliest_on=first,
                latest_on=first + 6 * DAY,
                idempotency_key="qa3:seasonal",
                payload={
                    "month": "2027-01",
                    "band": "low",
                    "spring_scorch": False,
                    "text": "Dimmer.",
                },
            ),
        )
    ).id
    await only(nw, advice)
    for n in range(10):  # alone it makes no care day and no evening reminder
        assert await day_of_messages(nw, first + n * DAY) is None, n
        assert not await nw.nudges(NudgeKind.evening_reminder, first + n * DAY)
    # on a day some other item makes a care day it rides along, and three such messages lapse it
    water = await nw.occurrence(other, TaskKind.water, latest=first + 10 * DAY)
    seen = []
    for n in range(10, 16):
        content = await day_of_messages(nw, first + n * DAY)
        if content is not None:
            seen.append((n, advice in set(occurrences_of_content_of(content))))
    assert sum(1 for _, listed in seen if listed) == 3
    assert (await nw.w.tasks.get(advice)).state is TaskState.superseded
    assert (await nw.w.tasks.get(water)).state is TaskState.open


def occurrences_of_content_of(content: CareMessageContent) -> tuple[OccurrenceId, ...]:
    return tuple(
        i.occurrence_id for group in (*content.trouble, *content.rooms) for i in group.items
    )


# -- item 10: rounds count from the due day --------------------------------------------------------


async def test_rounds_before_the_due_day_do_not_count(nudge_world: NudgeWorld) -> None:
    nw = nudge_world
    driver = await past_calibration(nw.w, sensitivity=None, status=PlantStatus.stressed)
    gardener = await past_calibration(nw.w, sensitivity=AVG)
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    water = await nw.occurrence(driver, TaskKind.water, latest=first)
    rotate = await nw.occurrence(
        gardener,
        TaskKind.rotate,
        due=first + 5 * DAY,
        earliest=first,
        latest=first + 9 * DAY,
        origin=TaskOrigin.recurrence,
    )
    await only(nw, water, rotate)
    await hold_other_chores(nw, gardener, {TaskKind.rotate})
    listed = []
    for n in range(12):
        content = await day_of_messages(nw, first + n * DAY)
        assert content is not None
        if rotate in set(occurrences_of_content_of(content)):
            listed.append(n)
    # listed from the window's start (0); only 5, 6, 7 are rounds after the due day: lapsed on 8
    assert listed == [0, 1, 2, 3, 4, 5, 6, 7]


# -- the pest watch against a pest protocol's own inspection ---------------------------------------


def _protocol_view(plant: PlantId, protocol_id: int) -> PestProtocolView:
    return PestProtocolView(
        protocol_id=ProtocolId(protocol_id),
        plant_id=plant,
        pest_type=PestType.spider_mites,
        started_at=datetime(2026, 12, 1, 5, 0, tzinfo=UTC),
        phase=PestPhase.inspections,
        rounds_total=3,
        rounds_done=3,
        next_due_on=None,
        clean_inspections=0,
        key="pest.spider_mites",
        text="Spider mites: inspections.",
    )


async def _inspection(nw: NudgeWorld, plant: PlantId, protocol: int) -> OccurrenceId:
    first = nw.w.today
    return (
        await nw.w.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=plant,
                kind=TaskKind.pest_check,
                origin=TaskOrigin.pest_protocol,
                due_on=first,
                earliest_on=first - 5 * DAY,
                latest_on=first + 5 * DAY,
                idempotency_key=f"qa3:inspection:{protocol}",
                source_ref=f"protocol:{protocol}",
            ),
        )
    ).id


async def test_a_pest_protocols_own_inspection_never_lapses_but_a_watch_beside_it_does(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    driver = await past_calibration(nw.w, sensitivity=None, status=PlantStatus.stressed)
    treated = await past_calibration(nw.w, sensitivity=AVG)
    watched = await past_calibration(nw.w, sensitivity=AVG)
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    water = await nw.occurrence(driver, TaskKind.water, latest=first)
    own = await _inspection(nw, treated, 7)  # the active protocol's inspection
    watch = await _inspection(nw, watched, 9)  # a watch, while another protocol runs on its plant
    await only(nw, water, own, watch)
    for p in (treated, watched):
        await hold_other_chores(nw, p, {TaskKind.pest_check})
    views = {treated: _protocol_view(treated, 7), watched: _protocol_view(watched, 5)}

    async def active(plant_id: PlantId, *, lang: Language = Language.en) -> PestProtocolView | None:
        return views.get(plant_id)

    nw.care.active_pest_protocol = active  # type: ignore[method-assign]
    for n in range(8):
        await day_of_messages(nw, first + n * DAY)
    kept = await nw.w.tasks.get(own)
    assert kept.state is TaskState.open and kept.due_on == first  # listed every day, never re-dated
    moved = await nw.w.tasks.get(watch)
    assert moved.state is TaskState.open and moved.due_on > first + 5 * DAY


async def test_the_pest_watch_ignores_the_chore_cadence_of_pest_checks(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    driver = await past_calibration(nw.w, sensitivity=None, status=PlantStatus.stressed)
    plant = await past_calibration(nw.w, sensitivity=AVG)
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    water = await nw.occurrence(driver, TaskKind.water, latest=first)
    watch = await _inspection(nw, plant, 1)
    await only(nw, water, watch)
    await hold_other_chores(nw, plant, {TaskKind.pest_check})
    await nw.w.engine.set_chore_cadence(nw.w.admin, plant, TaskKind.pest_check, ChoreCadence.half)
    for n in range(4):
        await day_of_messages(nw, first + n * DAY)
    moved = await nw.w.tasks.get(watch)
    assert moved.due_on == first + 3 * DAY + 30 * DAY  # the normal interval, not the doubled one


# -- item 7: a watering done through a task ------------------------------------------------------


async def test_a_watering_done_through_a_task_leaves_no_new_water_item_and_no_reminder(
    nudge_world: NudgeWorld,
) -> None:
    """Yesterday's watering is still open when today's decision (water again) is made, so it stands in
    for it. Once it is done, the stale decision must not bring a second "water today" (QA3 item 7)."""
    nw = nudge_world
    plant = await past_calibration(nw.w)
    await nw.settle()
    first = nw.w.today
    await nw.evaluate()  # decision 1: water today
    await nw.set_clock_time(6, day=first + DAY)
    await nw.evaluate()  # decision 2: still dry, water today
    (open_water,) = [o for o in await nw.w.tasks.open_for_plant(plant) if o.kind is TaskKind.water]
    row = await nw.w.inventory.plant(plant)
    await nw.set_clock_time(9, day=first + DAY)
    await nw.w.tasks.complete(
        nw.w.admin,
        open_water.id,
        row.care_state_revision,
        CompletionInput(response=TaskResponse.watered),
        operation_id=OperationId("qa3:phantom"),
    )
    await nw.w.drain()
    await nw.w.container.get(JobRunner).run_now("engine.reevaluate", nw.clock.now())
    await nw.w.drain()
    assert [o for o in await nw.w.tasks.open_for_plant(plant) if o.kind is TaskKind.water] == []
    await nw.set_clock_time(19, day=first + DAY)
    for reminder in await nw.nudges(NudgeKind.evening_reminder, first + DAY):
        assert plant not in {i.plant_id for g in reminder.content.rooms for i in g.items}  # type: ignore[union-attr]

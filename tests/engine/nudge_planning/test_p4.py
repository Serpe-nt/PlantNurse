"""P4: the lapse counts only shown items, care days combine, and chores that no longer apply are withdrawn."""

from __future__ import annotations

from datetime import date, timedelta

from plantnurse.domain.enums import (
    DecisionAction,
    GrowingMedium,
    PlantStatus,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
    WateringSensitivity,
)
from plantnurse.domain.ids import OccurrenceId, OperationId, PlantId
from plantnurse.domain.services import CompletionInput
from tests.engine.conftest import proposal
from tests.engine.nudge_planning.conftest import NudgeWorld
from tests.engine.nudge_planning.test_backoff import only, walk
from tests.engine.nudge_planning.test_qa3 import day_of_messages, hold_other_chores
from tests.engine.support import AVG, past_calibration

DAY = timedelta(days=1)


# -- 2: the lapse counts only the items a message showed ---------------------------------------------


async def test_an_item_behind_a_more_button_is_not_an_ignored_round(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    driver = await past_calibration(nw.w, sensitivity=None, status=PlantStatus.stressed)
    gardener = await past_calibration(nw.w, sensitivity=AVG)
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    water = await nw.occurrence(driver, TaskKind.water, latest=first)  # a care day every day
    kinds = (TaskKind.rotate, TaskKind.clean_leaves, TaskKind.pest_check, TaskKind.repot_check)
    chores: dict[TaskKind, OccurrenceId] = {}
    for n, kind in enumerate(kinds):  # the last one has the latest day: it waits behind More
        chores[kind] = await nw.occurrence(
            gardener,
            kind,
            due=first - 3 * DAY + n * DAY,
            earliest=first - 4 * DAY + n * DAY,
            latest=first - 3 * DAY + n * DAY,
            origin=TaskOrigin.recurrence,
        )
    await only(nw, water, *chores.values())
    await hold_other_chores(nw, gardener, set(kinds))
    behind = chores[TaskKind.repot_check]
    before = (await nw.w.tasks.get(behind)).due_on
    for n in range(3):
        content = await day_of_messages(nw, first + n * DAY)
        assert content is not None
        links = [m for g in content.rooms for m in g.more if m.plant_id == gardener]
        assert [i.occurrence_id for link in links for i in link.items] == [behind], n
    await day_of_messages(
        nw, first + 3 * DAY
    )  # the fourth planning lapses the three that were shown
    for kind in kinds[:3]:  # shown three times: lapsed
        assert (await nw.w.tasks.get(chores[kind])).due_on > first + 3 * DAY, kind
    assert (await nw.w.tasks.get(behind)).due_on == before  # hidden three times: not ignored
    assert (await nw.w.tasks.get(behind)).state is TaskState.open


# -- 3: combined care days ---------------------------------------------------------------------------


def _skip_until(targets: dict[PlantId, date]):  # type: ignore[no-untyped-def]
    def reply(state):  # type: ignore[no-untyped-def]
        due = max(0, (targets[state.plant_id] - state.local_date).days)
        action = DecisionAction.skip if due else DecisionAction.water  # ready today: water
        return proposal(state, action=action, due_in_days=due, review_in_days=1)

    return reply


async def test_two_plants_due_a_day_apart_get_one_care_message(nudge_world: NudgeWorld) -> None:
    nw = nudge_world
    a = await past_calibration(nw.w, sensitivity=AVG)
    b = await past_calibration(nw.w, sensitivity=AVG)
    first = nw.w.today
    nw.w.advisor.reply = _skip_until({a: first + 3 * DAY, b: first + 4 * DAY})
    await nw.settle()
    await only(nw)
    for plant in (a, b):
        await hold_other_chores(nw, plant, set())
    messages, _ = await walk(nw, first, 5)
    # windows: a day early to a day late, so a's is days 2 to 4 and b's days 3 to 5: one message, on a's last day
    assert messages == [4]
    content = await nw.care_message(first + 4 * DAY)
    assert content is not None
    named = {i.plant_id for g in content.content.rooms for i in g.items}  # type: ignore[union-attr]
    assert named == {a, b}
    for plant in (a, b):  # both watered that evening: b has no care day of its own on day 5
        (item,) = [o for o in await nw.w.tasks.open_for_plant(plant) if o.kind is TaskKind.water]
        row = await nw.w.inventory.plant(plant)
        await nw.w.tasks.complete(
            nw.w.admin,
            item.id,
            row.care_state_revision,
            CompletionInput(response=TaskResponse.watered),
            operation_id=OperationId(f"p4:{item.id}"),
        )
    nw.quiet_decisions()
    await nw.w.drain()
    assert (await walk(nw, first + 5 * DAY, 3))[0] == []


async def test_upcoming_agrees_with_the_planning_of_combined_days(nudge_world: NudgeWorld) -> None:
    nw = nudge_world
    a = await past_calibration(nw.w, sensitivity=AVG)
    b = await past_calibration(nw.w, sensitivity=AVG)
    first = nw.w.today
    nw.w.advisor.reply = _skip_until({a: first + 3 * DAY, b: first + 4 * DAY})
    await nw.settle()
    await only(nw)
    for plant in (a, b):
        await hold_other_chores(nw, plant, set())
    await nw.day_at(first + 2 * DAY, 8)  # a's window has opened: its item exists, b's does not yet
    await nw.day_at(first + 3 * DAY, 8)  # b's window has opened too
    upcoming = await nw.w.engine.upcoming(nw.w.today, 3)
    days = {d.day: d for d in upcoming.days}
    assert not days[first + 3 * DAY].is_care_day  # the windows are open, nothing is at its end yet
    assert days[first + 4 * DAY].is_care_day and set(days[first + 4 * DAY].plant_ids) == {a, b}
    await nw.day_at(first + 4 * DAY, 8)  # and planning does what upcoming said
    content = await nw.care_message(first + 4 * DAY)
    assert content is not None
    assert {i.plant_id for g in content.content.rooms for i in g.items} == {a, b}  # type: ignore[union-attr]


async def test_a_plant_in_trouble_or_with_a_drought_tolerant_window_is_never_watered_early(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    sick = await past_calibration(nw.w, sensitivity=AVG, status=PlantStatus.stressed)
    drought = await past_calibration(nw.w, sensitivity=WateringSensitivity.drought_tolerant)
    first = nw.w.today
    nw.w.advisor.reply = _skip_until({sick: first + 2 * DAY, drought: first + 2 * DAY})
    await nw.settle()
    await nw.evaluate()
    await nw.w.drain()
    for plant in (sick, drought):
        # no decision item at all: not a watering, and not a check either
        assert [
            o for o in await nw.w.tasks.open_for_plant(plant) if o.origin is TaskOrigin.decision
        ] == []


async def test_a_decision_older_than_the_latest_watering_gives_no_early_item(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w, sensitivity=AVG)
    first = nw.w.today
    nw.w.advisor.reply = _skip_until({plant: first + DAY})
    await nw.settle()
    await nw.evaluate()
    await nw.w.drain()
    assert [o for o in await nw.w.tasks.open_for_plant(plant) if o.kind is TaskKind.water]
    nw.clock.advance(timedelta(minutes=5))
    now = nw.clock.now()
    await nw.w.watering(plant, happened_at=now, recorded_at=now)
    await nw.w.drain()
    assert [o for o in await nw.w.tasks.open_for_plant(plant) if o.kind is TaskKind.water] == []


async def test_an_early_item_is_on_the_care_message_but_not_on_the_today_list_until_its_due_day(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    a = await past_calibration(nw.w, sensitivity=AVG)
    first = nw.w.today
    nw.w.advisor.reply = _skip_until({a: first + 2 * DAY})
    await nw.settle()
    await only(nw)
    await hold_other_chores(nw, a, set())
    await nw.day_at(first + DAY, 8)  # the window has opened a day before the due day
    (item,) = [o for o in await nw.w.tasks.open_for_plant(a) if o.kind is TaskKind.water]
    assert (item.due_on, item.earliest_on) == (first + 2 * DAY, first + DAY)
    assert item.origin is TaskOrigin.decision and item.includes(first + DAY)
    assert not item.on_today_list(first + DAY) and item.on_today_list(first + 2 * DAY)


async def test_a_not_yet_skip_under_a_check_first_guard_gives_a_check_from_the_earliest_day(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    soil = await nw.w.new_plant(sensitivity=AVG)  # one watering: still calibrating, so check first
    reservoir = await nw.w.new_plant(sensitivity=AVG, medium=GrowingMedium.clay_pebbles_reservoir)
    now = nw.w.clock.now()
    for plant in (soil, reservoir):
        await nw.w.watering(plant, happened_at=now - 5 * DAY, recorded_at=now - 5 * DAY)
    first = nw.w.today
    nw.w.advisor.reply = _skip_until({soil: first + 3 * DAY, reservoir: first + 3 * DAY})
    await nw.settle()
    for plant in (soil, reservoir):
        assert (await nw.w.engine.guarded_advice(plant)).action is DecisionAction.check_first
    await nw.day_at(first + 2 * DAY, 8)  # the window of the due day opens a day early
    for plant, kind in ((soil, TaskKind.check), (reservoir, TaskKind.reservoir_check)):
        (item,) = [
            o for o in await nw.w.tasks.open_for_plant(plant) if o.origin is TaskOrigin.decision
        ]
        assert item.kind is kind
        assert (item.due_on, item.earliest_on) == (first + 3 * DAY, first + 2 * DAY)

"""The care-day rule (care-rules.md 7.1) as a pure function, and Upcoming on the real engine."""

from __future__ import annotations

from datetime import date, timedelta

from plantnurse.domain.enums import TaskKind, TaskOrigin, TaskState, WateringSensitivity
from plantnurse.domain.services import Household, SettingsUpdate
from plantnurse.engine.care_windows import care_days
from tests.engine.care_windows.conftest import WindowsArrange
from tests.engine.conftest import EngineWorld
from tests.fakes import factories

MONDAY = date(2026, 12, 7)
WEDNESDAY = {3}
EVERY_DAY = {1, 2, 3, 4, 5, 6, 7}


def offsets(days: tuple[date, ...]) -> list[int]:
    return [(d - MONDAY).days for d in days]


def test_twenty_healthy_plants_make_fewer_care_days_than_due_dates() -> None:
    # due on Wednesday to Sunday (offsets 2..6), four plants each; every window runs a day late
    items = [
        factories.occurrence(i, i, due_on=MONDAY + timedelta(days=2 + i % 5)) for i in range(20)
    ]
    result = care_days(items, (), MONDAY, 7)
    assert offsets(result) == [3, 4, 5, 6]  # the first latest day is Tuesday+2: Thursday
    assert len(result) < 5  # five distinct due dates


def test_a_day_with_nothing_at_its_latest_day_is_no_care_day() -> None:
    item = factories.occurrence(1, 1, due_on=MONDAY + timedelta(days=3))
    assert offsets(care_days([item], (), MONDAY, 10)) == [
        4,
        5,
        6,
        7,
        8,
        9,
    ]  # overdue stays a care day
    assert care_days([], (), MONDAY, 10) == ()


def test_a_preferred_day_pulls_an_average_watering_one_day_early() -> None:
    thursday = MONDAY + timedelta(days=3)
    average = factories.occurrence(1, 1, due_on=thursday)  # window Wednesday to Friday
    result = care_days([average], tuple(WEDNESDAY), MONDAY, 3)
    assert offsets(result) == [2]  # Wednesday is preferred and inside the window


def test_a_preferred_day_never_pulls_a_cactus_watering_before_its_due_day() -> None:
    thursday = MONDAY + timedelta(days=3)
    cactus = factories.occurrence(1, 1, due_on=thursday, earliest_days=0, latest_days=3)
    assert (
        care_days([cactus], tuple(WEDNESDAY), MONDAY, 3) == ()
    )  # the window starts on its due day
    wide = factories.occurrence(2, 2, due_on=thursday)  # a window that does reach Wednesday ...
    assert care_days([wide], (3,), MONDAY, 3, drought_waterings=frozenset({wide.id})) == ()
    assert offsets(care_days([wide], (3,), MONDAY, 3)) == [
        2
    ]  # ... counts unless it is a drought one


def test_a_chore_alone_is_never_a_care_day_before_its_latest_day() -> None:
    rotate = factories.occurrence(
        1,
        1,
        kind=TaskKind.rotate,
        origin=TaskOrigin.recurrence,
        due_on=MONDAY,
        earliest_days=-7,
        latest_days=7,
    )
    result = care_days([rotate], tuple(EVERY_DAY), MONDAY, 10)
    assert offsets(result) == [7, 8, 9]  # preferred days or not, only from its latest day (+7)


def test_a_check_and_a_reservoir_check_count_on_a_preferred_day() -> None:
    thursday = MONDAY + timedelta(days=3)
    for kind in (TaskKind.check, TaskKind.reservoir_check, TaskKind.refill):
        item = factories.occurrence(1, 1, kind=kind, due_on=thursday)
        assert offsets(care_days([item], (3,), MONDAY, 3)) == [2], kind


def test_a_snoozed_item_counts_from_its_snoozed_until() -> None:
    item = factories.occurrence(1, 1, due_on=MONDAY).model_copy(
        update={
            "state": TaskState.snoozed,
            "snoozed_until": MONDAY + timedelta(days=4),
            "earliest_on": MONDAY + timedelta(days=4),
            "latest_on": MONDAY + timedelta(days=4),
        }
    )
    assert offsets(care_days([item], (), MONDAY, 7)) == [4, 5, 6]


def test_resolved_items_are_ignored() -> None:
    item = factories.occurrence(1, 1, due_on=MONDAY, state=TaskState.done)
    assert care_days([item], tuple(EVERY_DAY), MONDAY, 7) == ()


async def test_upcoming_gives_the_next_care_day_and_each_plants_next_action(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    arrange = WindowsArrange(w)
    avg, dry, chore, bare = [
        await w.new_plant(sensitivity=s)
        for s in (
            WateringSensitivity.average,
            WateringSensitivity.drought_tolerant,
            WateringSensitivity.average,
            WateringSensitivity.average,
        )
    ]
    day = w.today
    a = await arrange.occurrence(avg, TaskKind.water, day + timedelta(days=2))
    d = await arrange.occurrence(dry, TaskKind.water, day + timedelta(days=1))
    c = await arrange.occurrence(chore, TaskKind.rotate, day, origin=TaskOrigin.recurrence)
    result = await w.engine.upcoming(day, 14)
    assert result.next_care_day == day + timedelta(days=3)  # the average watering's latest day
    assert result.next_care_day_plant_count == 3  # it, the cactus (window to +7) and the chore (±7)
    assert a in result.days[3].occurrence_ids and c in result.days[3].occurrence_ids
    by_plant = {p.plant_id: p for p in result.plants}
    assert (by_plant[chore].next_on, by_plant[chore].next_kind) == (day, TaskKind.rotate)
    assert by_plant[dry].next_on == day + timedelta(days=1) and by_plant[dry].occurrence_id == d
    assert by_plant[avg].next_on == day + timedelta(days=2)
    assert by_plant[bare].is_estimate and by_plant[bare].occurrence_id is None
    assert [p.plant_id for p in result.plants[:3]] == [chore, dry, avg]


async def test_a_preferred_care_day_from_the_household_settings_is_used_by_upcoming(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    plant = await w.new_plant(sensitivity=WateringSensitivity.average)
    due = w.today + timedelta(days=4)
    await WindowsArrange(w).occurrence(plant, TaskKind.water, due)
    early = due - timedelta(days=1)
    await w.container.get(Household).update_settings(
        w.admin, SettingsUpdate(preferred_care_days=(early.isoweekday(),))
    )
    result = await w.engine.upcoming(w.today, 14)
    assert result.next_care_day == early  # pulled one day before its due day

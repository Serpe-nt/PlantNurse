"""Care entries, readings, the care cycle, revisions, reconciliation and time zones."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    CareKind,
    CareOrigin,
    CheckKind,
    EnvironmentKind,
    LastWateringBand,
    ReadingLevel,
    ReadingMeaning,
    TaskKind,
    TaskOrigin,
    TaskState,
)
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.services import CareInput, ReadingInput, UndoTarget
from tests.fakes.household import LOCATION
from tests.services.care_tasks.conftest import CareWorld
from tests.services.care_tasks.constants_for_tests import CHECK_LEVELS_UNDER_TEST
from tests.services.care_tasks.helpers import (
    DAY,
    HOUR,
    MIN,
    new_occurrence,
    plant,
    read,
    revision,
    water,
)


@pytest.mark.parametrize(("plant_key", "kind", "level", "meaning"), CHECK_LEVELS_UNDER_TEST)
async def test_each_check_kind_stores_the_right_meaning_and_ready_flag(
    care_world: CareWorld,
    plant_key: str,
    kind: CheckKind,
    level: ReadingLevel,
    meaning: ReadingMeaning,
) -> None:
    recorded = await read(care_world, level, plant_key, kind)
    assert recorded.reading.meaning is meaning
    assert recorded.reading.ready is (meaning is ReadingMeaning.ready)
    assert recorded.reading.check_kind is kind and recorded.reading.level is level


async def test_a_kind_that_does_not_fit_the_medium_is_refused_and_water_culture_takes_none(
    care_world: CareWorld,
) -> None:
    care = care_world.bundle.care
    cases = (
        ("monstera", CheckKind.bark_weight, ReadingLevel.light_silvery),
        ("orchid", CheckKind.finger_depth, ReadingLevel.dry),
        ("pothos_reservoir", CheckKind.top_2cm, ReadingLevel.dry),
        ("tradescantia_water", CheckKind.finger_depth, ReadingLevel.dry),
        ("tradescantia_water", CheckKind.reservoir, ReadingLevel.empty),
    )
    for key, kind, level in cases:
        with pytest.raises(ValidationFailed) as err:
            await read(care_world, level, key, kind)
        assert (err.value.field, err.value.reason) == ("check_kind", "not_for_medium")
    assert await care.readings(plant(care_world, "tradescantia_water")) == ()


@pytest.mark.parametrize(
    ("meter", "level"),
    [(2, ReadingLevel.dry), (5, ReadingLevel.moist), (9, ReadingLevel.wet)],
)
async def test_meter_values_map_to_the_first_second_and_third_level(
    care_world: CareWorld, meter: float, level: ReadingLevel
) -> None:
    recorded = await care_world.bundle.care.record_reading(
        care_world.admin,
        plant(care_world, "monstera"),
        ReadingInput(check_kind=CheckKind.finger_depth, meter_value=meter),
    )
    assert recorded.reading.level is level and recorded.reading.meter_value == meter


async def test_a_meter_value_outside_1_to_10_or_on_a_bark_plant_is_refused(
    care_world: CareWorld,
) -> None:
    care = care_world.bundle.care
    for key, kind, meter in (
        ("monstera", CheckKind.finger_depth, 11),
        ("orchid", CheckKind.bark_weight, 5),
    ):
        with pytest.raises(ValidationFailed):
            await care.record_reading(
                care_world.admin,
                plant(care_world, key),
                ReadingInput(check_kind=kind, meter_value=meter),
            )


async def test_an_intake_watering_about_a_week_ago_starts_no_cycle_and_resolves_nothing(
    care_world: CareWorld,
) -> None:
    care, w = care_world.bundle.care, care_world
    key = plant(w, "monstera")
    check = await new_occurrence(w, "c", TaskKind.check, origin=TaskOrigin.first_check, earliest=0)
    water_task = await new_occurrence(w, "w")
    before = await revision(w, "monstera")
    entry = await care.log_intake_watering(w.helper, key, LastWateringBand.about_week)
    assert entry is not None
    assert entry.approximate and entry.origin is CareOrigin.intake and entry.kind is CareKind.water
    assert entry.member_id == w.helper.member_id == entry.recorded_by
    assert entry.happened_at == w.clock.now() - 7 * DAY
    assert (await care.care_cycle(key)).started_by is None
    assert await care.last_watering(key) is None and await care.cycles(key) == ()
    assert (await care.last_watering(key, include_intake=True)) == entry
    for occ in (check, water_task):
        assert (await w.bundle.tasks.get(occ)).state is TaskState.open
    assert [e.id for e in await care.entries(key)] == [entry.id]  # kept as history
    assert await revision(w, "monstera") == before + 1
    (event,) = await w.events("care_logged")
    assert event.origin is CareOrigin.intake and event.resolved_occurrence_ids == ()


async def test_an_approximate_ordinary_watering_resolves_the_task_but_starts_no_cycle(
    care_world: CareWorld,
) -> None:
    w = care_world
    occ = await new_occurrence(w, "w")
    logged = await water(w, approximate=True)
    assert logged.resolved_occurrence_ids == (occ,)
    assert (await w.bundle.care.care_cycle(plant(w, "monstera"))).started_by is None


async def test_logging_a_watering_in_the_future_is_refused_but_five_minutes_ahead_is_not(
    care_world: CareWorld,
) -> None:
    w = care_world
    with pytest.raises(ValidationFailed) as err:
        await water(w, happened_at=w.clock.now() + 6 * MIN)
    assert (err.value.field, err.value.reason) == ("happened_at", "future")
    assert (await water(w, happened_at=w.clock.now() + 4 * MIN)).entry.id


async def test_care_input_that_does_not_fit_its_kind_is_refused(care_world: CareWorld) -> None:
    care, key = care_world.bundle.care, plant(care_world, "monstera")
    for bad in (
        CareInput(kind=CareKind.water, amount_ml=0),
        CareInput(kind=CareKind.water, check_result=None, amount_ml=-5),
    ):
        with pytest.raises(ValidationFailed):
            await care.log_care(care_world.admin, key, bad)


async def test_repeating_an_operation_id_returns_the_first_result_and_writes_nothing(
    care_world: CareWorld,
) -> None:
    w, care = care_world, care_world.bundle.care
    first = await care.log_care(
        w.admin, plant(w, "monstera"), CareInput(kind=CareKind.rotate), operation_id="op-1"
    )
    events = await w.outbox_count()
    again = await care.log_care(
        w.admin, plant(w, "monstera"), CareInput(kind=CareKind.rotate), operation_id="op-1"
    )
    assert again == first and await w.outbox_count() == events
    assert len(await care.entries(plant(w, "monstera"))) == 1
    reading = ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.moist)
    r1 = await care.record_reading(w.admin, plant(w, "monstera"), reading, operation_id="op-2")
    r2 = await care.record_reading(w.admin, plant(w, "monstera"), reading, operation_id="op-2")
    assert r1.reading == r2.reading and len(await care.readings(plant(w, "monstera"))) == 1


# -- the care cycle, as a table ---------------------------------------------------------------------

Scenario = Callable[[CareWorld], Awaitable[tuple[int | None, bool]]]
"""A scenario returns the ID of the reading that should be current (None: no current reading) and
whether a watering should have started the cycle."""


async def _ready_then_watered(w: CareWorld) -> tuple[int | None, bool]:
    await read(w, ReadingLevel.dry)
    w.clock.advance(HOUR)
    await water(w)
    return None, True


async def _ready_then_not_ready(w: CareWorld) -> tuple[int | None, bool]:
    await read(w, ReadingLevel.dry, happened_at=w.clock.now() - HOUR)
    w.clock.advance(MIN)
    second = await read(w, ReadingLevel.moist)
    return second.reading.id, False


async def _earlier_dated_but_recorded_later(w: CareWorld) -> tuple[int | None, bool]:
    now = w.clock.now()
    later = await read(w, ReadingLevel.moist, happened_at=now - HOUR)
    w.clock.advance(MIN)
    await read(w, ReadingLevel.dry, happened_at=now - 3 * HOUR)  # entered last, happened first
    return later.reading.id, False


async def _a_voided_watering_starts_no_cycle(w: CareWorld) -> tuple[int | None, bool]:
    logged = await water(w)
    await w.bundle.care.undo(w.admin, UndoTarget(kind="care", id=logged.entry.id))
    return None, False


async def _inferred_rain_starts_no_cycle(w: CareWorld) -> tuple[int | None, bool]:
    now = w.clock.now()
    await w.bundle.care.record_environment_event(
        SYSTEM,
        plant(w, "basil"),
        EnvironmentKind.rain,
        amount_mm=6.0,
        period_start=now - 2 * HOUR,
        period_end=now,
        dedupe_key="rain-1",
    )
    return None, False


async def _reading_then_a_watering_entered_late_and_dated_earlier(
    w: CareWorld,
) -> tuple[int | None, bool]:
    ready = await read(w, ReadingLevel.dry)  # 12:30
    w.clock.advance(timedelta(hours=8, minutes=30))  # 21:00
    await water(w, happened_at=ready.reading.happened_at - timedelta(hours=4, minutes=30))  # 08:00
    return None, True


async def _recorded_after_but_happened_before_the_watering(w: CareWorld) -> tuple[int | None, bool]:
    await water(w)  # happened and recorded at 10:30
    w.clock.advance(30 * MIN)
    await read(
        w, ReadingLevel.dry, happened_at=w.clock.now() - HOUR
    )  # happened 10:00, recorded 11:00
    return None, True


async def _no_cycle_and_two_readings(w: CareWorld) -> tuple[int | None, bool]:
    await read(w, ReadingLevel.dry, happened_at=w.clock.now() - 2 * HOUR)
    second = await read(w, ReadingLevel.wet, happened_at=w.clock.now() - HOUR)
    return second.reading.id, False


CYCLE_SCENARIOS = [
    pytest.param(_ready_then_watered, id="ready-then-watered"),
    pytest.param(_ready_then_not_ready, id="ready-then-not-ready"),
    pytest.param(_earlier_dated_but_recorded_later, id="ordered-by-happened-at"),
    pytest.param(_a_voided_watering_starts_no_cycle, id="voided-watering"),
    pytest.param(_inferred_rain_starts_no_cycle, id="inferred-rain"),
    pytest.param(_reading_then_a_watering_entered_late_and_dated_earlier, id="late-entry"),
    pytest.param(_no_cycle_and_two_readings, id="no-cycle-two-readings"),
    pytest.param(_recorded_after_but_happened_before_the_watering, id="happened-before-watering"),
]


@pytest.mark.parametrize("scenario", CYCLE_SCENARIOS)
async def test_the_care_cycle_table(care_world: CareWorld, scenario: Scenario) -> None:
    care = care_world.bundle.care
    expected_current, started = await scenario(care_world)
    key = plant(care_world, "basil" if scenario is _inferred_rain_starts_no_cycle else "monstera")
    cycle = await care.care_cycle(key)
    assert (cycle.started_by is not None) is started
    got = None if cycle.current_reading is None else cycle.current_reading.id
    assert got == expected_current
    if scenario is _inferred_rain_starts_no_cycle:
        assert await care.readings(key) == () and await care.entries(key) == ()
        assert len(await care.environment_events(key)) == 1


async def test_the_cycle_starts_at_the_watering_with_the_latest_happened_at(
    care_world: CareWorld,
) -> None:
    w, care = care_world, care_world.bundle.care
    now = w.clock.now()
    newer = await water(w, happened_at=now - HOUR)
    await water(w, happened_at=now - 5 * HOUR)  # entered later, happened earlier
    assert (await care.care_cycle(plant(w, "monstera"))).started_by == newer.entry
    assert await care.last_watering(plant(w, "monstera")) == newer.entry


# -- revisions and reconciliation -------------------------------------------------------------------


async def test_the_care_state_revision_rises_exactly_once_per_care_change(
    care_world: CareWorld,
) -> None:
    w = care_world
    tasks, care = w.bundle.tasks, w.bundle.care
    start = await revision(w, "monstera")
    logged = await water(w)  # resolves nothing here
    assert await revision(w, "monstera") == start + 1
    await new_occurrence(w, "a")
    await new_occurrence(w, "b", TaskKind.check, origin=TaskOrigin.first_check)
    assert await revision(w, "monstera") == start + 1  # creating changes nothing
    reading = await read(w, ReadingLevel.moist)
    assert await revision(w, "monstera") == start + 2  # one reading, one check resolved: once
    await care.undo(w.admin, UndoTarget(kind="reading", id=reading.reading.id))
    assert await revision(w, "monstera") == start + 3
    await care.void(w.admin, UndoTarget(kind="care", id=logged.entry.id))
    assert await revision(w, "monstera") == start + 4
    occ = await new_occurrence(w, "c", TaskKind.rotate, origin=TaskOrigin.recurrence)
    await tasks.snooze(
        w.helper, await new_occurrence(w, "d"), (await tasks.get(occ)).latest_on + DAY
    )
    await tasks.claim(w.helper, await new_occurrence(w, "e"))
    assert await revision(w, "monstera") == start + 4  # snooze and claim change nothing
    await tasks.cancel(w.admin, occ, reason="x")
    assert await revision(w, "monstera") == start + 5
    await care.undo(w.admin, UndoTarget(kind="care", id=logged.entry.id))  # already voided
    assert await revision(w, "monstera") == start + 5


async def test_a_watering_logged_outside_a_task_resolves_the_water_task_and_the_check_only(
    care_world: CareWorld,
) -> None:
    w = care_world
    open_water = await new_occurrence(w, "w")
    snoozed = await new_occurrence(w, "w2", TaskKind.water)
    await w.bundle.tasks.snooze(w.helper, snoozed, (await w.bundle.tasks.get(snoozed)).latest_on)
    check = await new_occurrence(w, "c", TaskKind.check, origin=TaskOrigin.calibration, earliest=0)
    rotate = await new_occurrence(w, "r", TaskKind.rotate, origin=TaskOrigin.recurrence)
    other_plant = await new_occurrence(w, "o", plant_key="aloe")
    logged = await water(w)
    assert set(logged.resolved_occurrence_ids) == {open_water, snoozed, check}
    for oid in (open_water, snoozed, check):
        occ = await w.bundle.tasks.get(oid)
        assert occ.state is TaskState.done and occ.resolved_via is not None
        assert occ.resolved_via.value == "care"
        assert occ.resolved_record == f"care:{logged.entry.id}"
        assert occ.resolved_by == w.admin.member_id
    assert (await w.bundle.tasks.get(rotate)).state is TaskState.open
    assert (await w.bundle.tasks.get(other_plant)).state is TaskState.open


async def test_a_reading_resolves_the_open_check_and_leaves_the_watering_open(
    care_world: CareWorld,
) -> None:
    w = care_world
    check = await new_occurrence(w, "c", TaskKind.check, origin=TaskOrigin.calibration, earliest=0)
    water_task = await new_occurrence(w, "w")
    recorded = await read(w, ReadingLevel.moist)
    assert recorded.resolved_occurrence_ids == (check,)
    assert (await w.bundle.tasks.get(check)).resolved_record == f"reading:{recorded.reading.id}"
    assert (await w.bundle.tasks.get(water_task)).state is TaskState.open


async def test_real_care_is_accepted_whatever_the_advice(care_world: CareWorld) -> None:
    w = care_world
    await read(w, ReadingLevel.wet, "calathea", CheckKind.top_2cm)  # a veto: no water advised
    assert (await water(w, "calathea")).entry.origin is CareOrigin.app


async def test_a_not_ready_reading_releases_an_active_claim_and_names_it(
    care_world: CareWorld,
) -> None:
    w = care_world
    occ = await new_occurrence(w, "w")
    await w.bundle.tasks.claim(w.helper, occ)
    recorded = await read(w, ReadingLevel.moist)
    assert recorded.released_claim_ids == (occ,)
    (event,) = await w.events("reading_recorded")
    assert event.released_claim_ids == (occ,)


async def test_a_ready_reading_supersedes_the_open_decision_watering(care_world: CareWorld) -> None:
    w = care_world
    decision = await new_occurrence(w, "w")
    recorded = await read(w, ReadingLevel.dry)
    assert recorded.opened_watering_id is not None
    assert (await w.bundle.tasks.get(decision)).state is TaskState.superseded
    opened = await w.bundle.tasks.get(recorded.opened_watering_id)
    assert opened.source_ref == f"reading:{recorded.reading.id}" and opened.state is TaskState.open
    again = await read(w, ReadingLevel.dry)  # a second ready reading opens no second watering
    assert again.opened_watering_id == opened.id


async def test_undoing_the_first_ready_reading_keeps_the_second_ones_watering(
    care_world: CareWorld,
) -> None:
    w = care_world
    first = await read(w, ReadingLevel.dry)
    w.clock.advance(MIN)
    second = await read(w, ReadingLevel.dry)
    assert second.opened_watering_id == first.opened_watering_id  # the shared occurrence
    result = await w.bundle.care.undo(w.admin, UndoTarget(kind="reading", id=int(first.reading.id)))
    assert first.opened_watering_id in result.cancelled_occurrence_ids
    water_open = [
        o
        for o in await w.bundle.tasks.open_for_plant(plant(w, "monstera"))
        if o.kind is TaskKind.water
    ]
    assert [o.source_ref for o in water_open] == [f"reading:{second.reading.id}"]
    assert water_open[0].state is TaskState.open
    # undoing the only remaining ready reading leaves no watering behind
    await w.bundle.care.undo(w.admin, UndoTarget(kind="reading", id=int(second.reading.id)))
    assert not [
        o
        for o in await w.bundle.tasks.open_for_plant(plant(w, "monstera"))
        if o.kind is TaskKind.water
    ]


# -- environment events and time --------------------------------------------------------------------


async def test_environment_events_never_resolve_or_bump_anything(care_world: CareWorld) -> None:
    w = care_world
    occ = await new_occurrence(w, "w", plant_key="basil")
    before = await revision(w, "basil")
    now = w.clock.now()
    await w.bundle.care.record_environment_event(
        SYSTEM,
        plant(w, "basil"),
        EnvironmentKind.rain,
        amount_mm=None,
        period_start=now - HOUR,
        period_end=now,
        dedupe_key="r",
    )
    assert await revision(w, "basil") == before
    assert (await w.bundle.tasks.get(occ)).state is TaskState.open


async def test_times_are_stored_in_utc_and_the_day_follows_the_household_zone(
    care_world: CareWorld,
) -> None:
    w = care_world
    auckland = LOCATION.model_copy(
        update={"time_zone": "Pacific/Auckland", "latitude": -36.85, "longitude": 174.76}
    )
    await w.bundle.household.set_location(w.admin, auckland)
    assert await w.bundle.household.time_zone() == "Pacific/Auckland"
    w.clock.set(datetime(2026, 12, 1, 20, 30, tzinfo=UTC))  # 09:30 on 2 December in Auckland
    recorded = await read(w, ReadingLevel.dry, "calathea", CheckKind.top_2cm)
    assert recorded.opened_watering_id is not None
    opened = await w.bundle.tasks.get(recorded.opened_watering_id)
    assert opened.due_on.isoformat() == "2026-12-02" == opened.latest_on.isoformat()
    async with w.uow.session() as session:
        stored = (
            await session.execute(
                text("select happened_at, recorded_at from soil_readings where id = :i"),
                {"i": recorded.reading.id},
            )
        ).one()
    assert stored == ("2026-12-01T20:30:00.000000Z",) * 2


async def test_a_reading_that_happened_before_the_watering_belongs_to_no_cycle(
    care_world: CareWorld,
) -> None:
    w, care = care_world, care_world.bundle.care
    key = plant(w, "monstera")
    await water(w)
    w.clock.advance(30 * MIN)
    await read(w, ReadingLevel.dry, happened_at=w.clock.now() - HOUR)
    cycle = await care.care_cycle(key)
    assert cycle.readings == () and cycle.current_reading is None
    (only,) = await care.cycles(key)
    assert only.readings == ()  # not in the history of the cycle either
    assert len(await care.readings(key)) == 1  # kept as a record

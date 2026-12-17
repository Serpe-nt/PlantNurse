"""QA8 batch 1: replays return the first result; undo does not leave a second chore or a stale must-do."""

from __future__ import annotations

from plantnurse.domain.enums import (
    CareKind,
    CheckKind,
    ReadingLevel,
    TaskKind,
    TaskOrigin,
    TaskState,
)
from plantnurse.domain.ids import OccurrenceId
from plantnurse.domain.services import CareInput, ReadingInput, UndoTarget
from tests.services.care_tasks.conftest import CareWorld
from tests.services.care_tasks.helpers import MIN, new_occurrence, plant, read, water


async def test_a22_log_care_replay_keeps_the_first_revision(care_world: CareWorld) -> None:
    w, care = care_world, care_world.bundle.care
    p = plant(w, "monstera")
    first = await care.log_care(
        w.admin, p, CareInput(kind=CareKind.rotate), operation_id="qa8-care-1"
    )
    await care.log_care(w.admin, p, CareInput(kind=CareKind.rotate))  # raises the revision
    replay = await care.log_care(
        w.admin, p, CareInput(kind=CareKind.rotate), operation_id="qa8-care-1"
    )
    assert replay == first


async def test_a22_reading_replay_keeps_opened_watering_and_revision(care_world: CareWorld) -> None:
    w, care = care_world, care_world.bundle.care
    p = plant(w, "monstera")
    dry = ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.dry)
    first = await care.record_reading(w.admin, p, dry, operation_id="qa8-r-1")
    w.clock.advance(MIN)
    second = await care.record_reading(w.admin, p, dry, operation_id="qa8-r-2")
    assert second.opened_watering_id == first.opened_watering_id is not None
    await water(w)  # a later write
    replay = await care.record_reading(w.admin, p, dry, operation_id="qa8-r-2")
    assert replay == second


async def test_a22_reading_replay_keeps_the_released_claim(care_world: CareWorld) -> None:
    w, care = care_world, care_world.bundle.care
    p = plant(w, "monstera")
    occ = await new_occurrence(w, "qa8:claimed", TaskKind.water)
    await w.bundle.tasks.claim(w.helper, occ)
    moist = ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.moist)
    first = await care.record_reading(w.admin, p, moist, operation_id="qa8-r-3")
    assert first.released_claim_ids == (OccurrenceId(occ),)
    replay = await care.record_reading(w.admin, p, moist, operation_id="qa8-r-3")
    assert replay == first


async def test_b36_undo_does_not_reopen_a_chore_whose_successor_another_record_did(
    care_world: CareWorld,
) -> None:
    w, care, tasks = care_world, care_world.bundle.care, care_world.bundle.tasks
    p = plant(w, "monstera")
    r1 = await new_occurrence(w, "qa8:rotate1", TaskKind.rotate, origin=TaskOrigin.recurrence)
    a = await care.log_care(w.admin, p, CareInput(kind=CareKind.rotate))
    assert a.resolved_occurrence_ids == (r1,)
    s = await new_occurrence(
        w, "qa8:rotate2", TaskKind.rotate, origin=TaskOrigin.recurrence, predecessor_id=r1
    )
    b = await care.log_care(w.helper, p, CareInput(kind=CareKind.rotate))
    assert b.resolved_occurrence_ids == (s,)
    result = await care.undo(w.admin, UndoTarget(kind="care", id=int(a.entry.id)))
    assert result.undone and result.reopened_occurrence_ids == ()
    assert (await tasks.get(r1)).state is TaskState.superseded
    assert not [o for o in await tasks.open_for_plant(p) if o.kind is TaskKind.rotate]


async def test_b37_undoing_the_watering_does_not_reopen_a_voided_readings_must_do(
    care_world: CareWorld,
) -> None:
    w, care, tasks = care_world, care_world.bundle.care, care_world.bundle.tasks
    p = plant(w, "monstera")
    ready = await read(w, ReadingLevel.dry)
    watering = ready.opened_watering_id
    assert watering is not None
    logged = await water(w)  # resolves the must-do watering
    assert (await tasks.get(watering)).state is TaskState.done
    await care.undo(w.admin, UndoTarget(kind="reading", id=int(ready.reading.id)))
    result = await care.undo(w.admin, UndoTarget(kind="care", id=int(logged.entry.id)))
    assert result.reopened_occurrence_ids == () and watering in result.cancelled_occurrence_ids
    assert (await tasks.get(watering)).state is TaskState.cancelled
    assert not [o for o in await tasks.open_for_plant(p) if o.kind is TaskKind.water]

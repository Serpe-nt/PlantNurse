"""QA round 9, batch Q25: pest rounds are not closed by another round's entry; a purge takes the
kept first results of the plant out of `operations`."""

from __future__ import annotations

from sqlalchemy import select

from plantnurse.db.models.services import OperationRow
from plantnurse.domain.enums import (
    CareKind,
    CheckKind,
    ReadingLevel,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.ids import OccurrenceId, OperationId
from plantnurse.domain.services import CareInput, CompletionInput, ReadingInput
from tests.services.care_tasks.conftest import CareWorld, care_world  # noqa: F401
from tests.services.care_tasks.helpers import new_occurrence, plant
from tests.services.care_tasks.test_tasks import ready_watering
from tests.services.conftest import manual_clock, template_db  # noqa: F401


async def _rounds(w: CareWorld) -> tuple[OccurrenceId, OccurrenceId]:
    """Two open pest treatment rounds of one plant (a reopened first round and a later one)."""
    first = await new_occurrence(
        w, "qa9:round-1", TaskKind.pest_treatment, origin=TaskOrigin.pest_protocol
    )
    third = await new_occurrence(
        w, "qa9:round-3", TaskKind.pest_treatment, origin=TaskOrigin.pest_protocol
    )
    return first, third


async def test_completing_one_pest_round_leaves_the_other_round_open(
    care_world: CareWorld,  # noqa: F811
) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    first, third = await _rounds(w)
    done = CompletionInput(response=TaskResponse.done)
    await tasks.complete(w.helper, first, 0, done, operation_id="qa9-round-1")
    assert (await tasks.get(first)).state is TaskState.done
    assert (await tasks.get(third)).state is TaskState.open


async def test_a_pest_treatment_logged_outside_a_task_covers_the_earliest_round_only(
    care_world: CareWorld,  # noqa: F811
) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    first, third = await _rounds(w)
    logged = await w.bundle.care.log_care(
        w.admin, plant(w, "monstera"), CareInput(kind=CareKind.pest_treatment)
    )
    assert logged.resolved_occurrence_ids == (first,)
    assert (await tasks.get(third)).state is TaskState.open


async def _kept(w: CareWorld) -> list[OperationRow]:
    async with w.uow.session() as session:
        return list((await session.execute(select(OperationRow))).scalars())


async def test_purge_removes_the_kept_results_that_name_the_plant(
    care_world: CareWorld,  # noqa: F811
) -> None:
    w = care_world
    gone, kept = plant(w, "aloe"), plant(w, "monstera")
    care = w.bundle.care
    await care.log_care(
        w.admin, gone, CareInput(kind=CareKind.mist), operation_id=OperationId("qa9-care-gone")
    )
    await care.record_reading(
        w.admin,
        gone,
        ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.moist),
        operation_id=OperationId("qa9-reading-gone"),
    )
    await care.log_care(
        w.admin, kept, CareInput(kind=CareKind.mist), operation_id=OperationId("qa9-care-kept")
    )
    occ = await new_occurrence(w, "qa9:task-gone", TaskKind.rotate, plant_key="aloe")
    await w.bundle.tasks.complete(
        w.admin, occ, 0, CompletionInput(response=TaskResponse.done), operation_id="qa9-task-gone"
    )
    before = {r.operation_id for r in await _kept(w)}
    assert {
        "Care.log_care:qa9-care-gone",
        "Care.record_reading:qa9-reading-gone",
        "Care.log_care:qa9-care-kept",
        "qa9-task-gone",
    } <= before
    await w.bundle.inventory.archive(w.admin, gone)
    await w.bundle.inventory.purge(w.admin, gone)
    assert {r.operation_id for r in await _kept(w)} == {"Care.log_care:qa9-care-kept"}


async def test_purge_takes_only_the_purged_plants_part_out_of_a_bulk_result(
    care_world: CareWorld,  # noqa: F811
) -> None:
    w = care_world
    gone, kept = plant(w, "aloe"), plant(w, "monstera")
    occs = [(await ready_watering(w, key))[0] for key in ("aloe", "monstera")]
    result = await w.bundle.tasks.complete_bulk(w.helper, tuple(occs), operation_id="qa9-bulk")
    assert len(result.completed) == 2
    await w.bundle.inventory.archive(w.admin, gone)
    await w.bundle.inventory.purge(w.admin, gone)
    (row,) = [r for r in await _kept(w) if r.operation_id == "qa9-bulk"]
    assert [c["occurrence"]["plant_id"] for c in row.result["completed"]] == [int(kept)]
    again = await w.bundle.tasks.complete_bulk(w.helper, tuple(occs), operation_id="qa9-bulk")
    assert [c.occurrence.plant_id for c in again.completed] == [kept]

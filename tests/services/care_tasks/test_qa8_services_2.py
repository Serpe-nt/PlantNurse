"""QA8 batch 2: undo chains, diagnosis follow-ups, ready-reading watering keys and events."""

from __future__ import annotations

import pytest

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    CheckKind,
    IssueKey,
    ObservationKind,
    ReadingLevel,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.services import Completed, CompletionInput, UndoTarget
from tests.services.care_tasks.conftest import CareWorld
from tests.services.care_tasks.helpers import MIN, new_occurrence, plant, read
from tests.services.care_tasks.test_tasks import _content


async def test_b38_undo_does_not_reopen_a_chore_whose_successor_the_other_member_completed(
    care_world: CareWorld,
) -> None:
    w, care, tasks = care_world, care_world.bundle.care, care_world.bundle.tasks
    p = plant(w, "monstera")
    t = await new_occurrence(w, "qa8:t", TaskKind.rotate, origin=TaskOrigin.recurrence)
    first = await tasks.complete(
        w.admin, t, 0, CompletionInput(response=TaskResponse.done), operation_id="qa8-b38-1"
    )
    s = await new_occurrence(
        w, "qa8:s", TaskKind.rotate, origin=TaskOrigin.recurrence, predecessor_id=t
    )
    await tasks.complete(
        w.helper, s, 0, CompletionInput(response=TaskResponse.done), operation_id="qa8-b38-2"
    )
    assert isinstance(first, Completed) and first.record_ref is not None
    await care.undo(w.admin, UndoTarget(kind="care", id=int(first.record_ref.split(":")[1])))
    assert (await tasks.get(s)).state is TaskState.done
    assert (await tasks.get(t)).state is not TaskState.open
    assert not [o for o in await tasks.open_for_plant(p) if o.kind is TaskKind.rotate]


async def test_a89_symptom_gone_on_a_superseded_diagnosis_closes_the_current_one(
    care_world: CareWorld,
) -> None:
    w, health = care_world, care_world.bundle.health
    key = plant(w, "monstera")
    d1 = await health.record_diagnosis(SYSTEM, key, _content(), analysis_id=None)
    follow = await new_occurrence(
        w,
        "qa8:fu",
        TaskKind.follow_up,
        origin=TaskOrigin.diagnosis_follow_up,
        issue_key=IssueKey.pests,
        earliest=0,
        source_ref=f"diagnosis:{d1.id}",
    )
    w.clock.advance(MIN)
    d2 = await health.record_diagnosis(SYSTEM, key, _content(), analysis_id=None)
    assert (await health.open_diagnosis(key)) is not None
    answer = CompletionInput(
        response=TaskResponse.observed, observation=ObservationKind.symptom_gone
    )
    await w.bundle.tasks.complete(w.admin, follow, 0, answer, operation_id="qa8-a89")
    assert await health.open_diagnosis(key) is None
    (event,) = await w.events("occurrence_resolved")
    assert event.closed_diagnosis_id == d2.id


async def test_a90_undo_reseats_the_watering_of_a_reading_whose_first_watering_was_cancelled(
    care_world: CareWorld,
) -> None:
    w, care, tasks = care_world, care_world.bundle.care, care_world.bundle.tasks
    p = plant(w, "monstera")
    first = await read(w, ReadingLevel.dry)
    assert first.opened_watering_id is not None
    await tasks.cancel(w.admin, first.opened_watering_id, reason="qa8")
    w.clock.advance(MIN)
    second = await read(w, ReadingLevel.dry)
    assert second.opened_watering_id is not None
    result = await care.undo(w.admin, UndoTarget(kind="reading", id=int(second.reading.id)))
    assert result.undone
    (open_water,) = [o for o in await tasks.open_for_plant(p) if o.kind is TaskKind.water]
    assert open_water.source_ref == f"reading:{first.reading.id}"
    assert open_water.id not in (first.opened_watering_id, second.opened_watering_id)


async def test_a91_ready_reading_lists_the_decision_watering_it_superseded(
    care_world: CareWorld,
) -> None:
    w = care_world
    decision = await new_occurrence(w, "qa8-w")
    recorded = await read(w, ReadingLevel.dry)
    assert (await w.bundle.tasks.get(decision)).state is TaskState.superseded
    assert decision in recorded.resolved_occurrence_ids
    (event,) = await w.events("reading_recorded")
    assert decision in event.resolved_occurrence_ids


async def test_a91_ready_reading_by_a_task_lists_it_too(care_world: CareWorld) -> None:
    w = care_world
    decision = await new_occurrence(w, "qa8-w2")
    check = await new_occurrence(w, "qa8-c", TaskKind.check, origin=TaskOrigin.recurrence)
    answer = CompletionInput(
        response=TaskResponse.reading, check_kind=CheckKind.finger_depth, level=ReadingLevel.dry
    )
    await w.bundle.tasks.complete(w.admin, check, 0, answer, operation_id="qa8-a91-op")
    (event,) = await w.events("occurrence_resolved")
    assert decision in event.resolved_occurrence_ids


async def test_a92_a_ready_reading_is_not_an_answer_to_a_watering_task(
    care_world: CareWorld,
) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    p = plant(w, "monstera")
    occ = await new_occurrence(w, "qa8-rec", TaskKind.water, origin=TaskOrigin.recurrence)
    dry = CompletionInput(
        response=TaskResponse.reading, check_kind=CheckKind.finger_depth, level=ReadingLevel.dry
    )
    with pytest.raises(ValidationFailed):
        await tasks.complete(w.admin, occ, 0, dry, operation_id="qa8-a92-1")
    assert [o.id for o in await tasks.open_for_plant(p)] == [occ]  # no second watering
    moist = dry.model_copy(update={"level": ReadingLevel.moist})
    await tasks.complete(w.admin, occ, 0, moist, operation_id="qa8-a92-2")
    assert (await tasks.get(occ)).state is TaskState.open  # "Not yet" still leaves it open

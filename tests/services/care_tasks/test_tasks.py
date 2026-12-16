"""Occurrences: completion, bulk, undo, snooze, claims, follow-ups and the records they write."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from plantnurse.container import Database
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    CareKind,
    CareOrigin,
    CheckKind,
    CheckResult,
    ClaimState,
    DecisionAction,
    EvidenceKind,
    FactState,
    FeedAdvice,
    FeedStrength,
    IssueKey,
    Language,
    LazyFact,
    ObservationKind,
    PhotoSource,
    ReadingLevel,
    ReadingMeaning,
    ResolvedVia,
    SymptomKind,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.errors import Conflict, NotFound, PermissionDenied, Refused, ValidationFailed
from plantnurse.domain.ids import OccurrenceId
from plantnurse.domain.services import (
    AdviceChanged,
    AlreadyResolved,
    CareInput,
    Completed,
    CompletionInput,
    DiagnosisContent,
    Evidence,
    UndoTarget,
)
from tests.services.care_tasks.conftest import CareWorld, build_container, bundle_of
from tests.services.care_tasks.helpers import (
    DAY,
    HOUR,
    MIN,
    new_occurrence,
    plant,
    read,
    revision,
    today,
    water,
)

WATERED = CompletionInput(response=TaskResponse.watered)


async def ready_watering(w: CareWorld, key: str = "monstera") -> tuple[OccurrenceId, int]:
    recorded = await read(w, ReadingLevel.dry, key)
    assert recorded.opened_watering_id is not None
    return recorded.opened_watering_id, recorded.care_state_revision


# -- completion -----------------------------------------------------------------------------------


async def test_completing_twice_writes_one_record(care_world: CareWorld) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    occ, seen = await ready_watering(w)
    first = await tasks.complete(w.helper, occ, seen, WATERED, operation_id="op-1")
    second = await tasks.complete(w.admin, occ, seen, WATERED, operation_id="op-2")
    assert isinstance(first, Completed) and isinstance(second, AlreadyResolved)
    assert second.by == w.helper.member_id and second.state is TaskState.done
    assert second.via is ResolvedVia.task
    assert len(await w.bundle.care.entries(plant(w, "monstera"))) == 1
    assert len(await w.events("occurrence_resolved")) == 1


async def test_two_members_completing_at_once_write_one_record_and_one_refusal(
    care_world: CareWorld,
) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    occ, seen = await ready_watering(w)
    results = await asyncio.gather(
        tasks.complete(w.helper, occ, seen, WATERED, operation_id="op-h"),
        tasks.complete(w.admin, occ, seen, WATERED, operation_id="op-a"),
    )
    done = [r for r in results if isinstance(r, Completed)]
    refused = [r for r in results if isinstance(r, AlreadyResolved)]
    assert len(done) == 1 and len(refused) == 1
    assert refused[0].by == done[0].occurrence.resolved_by
    assert len(await w.bundle.care.entries(plant(w, "monstera"))) == 1


async def test_advice_that_changed_leaves_the_occurrence_open_and_writes_nothing(
    care_world: CareWorld,
) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    occ = await new_occurrence(w, "w")
    outbox = await w.outbox_count()
    w.guard.checks[occ] = AdviceChanged(current_action=DecisionAction.check_first, evidence=())
    result = await tasks.complete(w.helper, occ, 0, WATERED, operation_id="op-1")
    assert isinstance(result, AdviceChanged)
    assert (await tasks.get(occ)).state is TaskState.open
    assert await w.bundle.care.entries(plant(w, "monstera")) == ()
    assert await w.outbox_count() == outbox
    forced = await tasks.complete(
        w.helper, occ, 0, WATERED, operation_id="op-2", override_stale=True
    )
    assert isinstance(forced, Completed)  # "I already watered it": real care is never refused


async def test_override_stale_does_not_apply_to_a_chore(care_world: CareWorld) -> None:
    w = care_world
    occ = await new_occurrence(w, "r", TaskKind.rotate, origin=TaskOrigin.recurrence)
    w.guard.checks[occ] = AdviceChanged(current_action=DecisionAction.skip, evidence=())
    done = CompletionInput(response=TaskResponse.done)
    result = await w.bundle.tasks.complete(
        w.helper, occ, 0, done, operation_id="op-1", override_stale=True
    )
    assert isinstance(result, AdviceChanged)


async def test_a_failure_after_the_care_entry_insert_leaves_neither_entry_nor_state_change(
    care_world: CareWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    occ, seen = await ready_watering(w)
    before, outbox = await revision(w, "monstera"), await w.outbox_count()

    async def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("injected")

    monkeypatch.setattr("plantnurse.services.care_tasks.tasks.resolve_row", boom)
    with pytest.raises(RuntimeError, match="injected"):
        await tasks.complete(w.helper, occ, seen, WATERED, operation_id="op-1")
    monkeypatch.undo()
    assert await w.bundle.care.entries(plant(w, "monstera")) == ()
    assert (await tasks.get(occ)).state is TaskState.open
    assert await revision(w, "monstera") == before and await w.outbox_count() == outbox
    retried = await tasks.complete(w.helper, occ, seen, WATERED, operation_id="op-1")
    assert isinstance(retried, Completed)  # the failed attempt left no operation behind


async def test_completing_a_check_writes_a_reading_and_no_care_entry(care_world: CareWorld) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    check = await new_occurrence(
        w, "c", TaskKind.check, origin=TaskOrigin.calibration, earliest=0, plant_key="calathea"
    )
    answer = CompletionInput(
        response=TaskResponse.reading,
        check_kind=CheckKind.top_2cm,
        level=ReadingLevel.still_moist,
    )
    done = await tasks.complete(w.helper, check, 0, answer, operation_id="op-1")
    assert isinstance(done, Completed) and done.record_ref is not None
    assert done.record_ref.startswith("reading:")
    assert await w.bundle.care.entries(plant(w, "calathea")) == ()
    (reading,) = await w.bundle.care.readings(plant(w, "calathea"))
    assert reading.occurrence_id == check and reading.meaning is ReadingMeaning.not_ready
    assert (await tasks.get(check)).state is TaskState.done


async def test_a_ready_check_answer_opens_the_must_do_watering(care_world: CareWorld) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    check = await new_occurrence(w, "c", TaskKind.check, origin=TaskOrigin.first_check, earliest=0)
    answer = CompletionInput(
        response=TaskResponse.reading,
        check_kind=CheckKind.finger_depth,
        level=ReadingLevel.dry,
    )
    await tasks.complete(w.helper, check, 0, answer, operation_id="op-1")
    opened = [o for o in await tasks.open_for_plant(plant(w, "monstera"))]
    assert [o.origin for o in opened] == [TaskOrigin.ready_reading]


async def test_the_chores_write_the_care_entry_of_their_kind(care_world: CareWorld) -> None:
    w, tasks, care = care_world, care_world.bundle.tasks, care_world.bundle.care
    key = plant(w, "monstera")
    done = CompletionInput(response=TaskResponse.done)
    for n, (task_kind, care_kind) in enumerate(
        (
            (TaskKind.rotate, CareKind.rotate),
            (TaskKind.clean_leaves, CareKind.clean_leaves),
            (TaskKind.mist, CareKind.mist),
            (TaskKind.flush, CareKind.flush),
            (TaskKind.pest_treatment, CareKind.pest_treatment),
        )
    ):
        occ = await new_occurrence(w, f"k{n}", task_kind, origin=TaskOrigin.recurrence)
        result = await tasks.complete(w.helper, occ, 0, done, operation_id=f"op-{n}")
        assert isinstance(result, Completed)
        entry = (await care.entries(key, limit=1))[0]
        assert entry.kind is care_kind and entry.origin is CareOrigin.task
        assert entry.occurrence_id == occ and result.record_ref == f"care:{entry.id}"


@pytest.mark.parametrize(
    ("advice", "strength"),
    [(FeedAdvice.half, FeedStrength.half), (FeedAdvice.full, FeedStrength.full)],
)
async def test_a_feed_completion_without_strength_follows_the_feed_advice(
    care_world: CareWorld, advice: FeedAdvice, strength: FeedStrength
) -> None:
    w = care_world
    w.guard.feed = advice
    occ = await new_occurrence(w, "f", TaskKind.feed, origin=TaskOrigin.recurrence)
    await w.bundle.tasks.complete(
        w.helper, occ, 0, CompletionInput(response=TaskResponse.done), operation_id="op-1"
    )
    (entry,) = await w.bundle.care.entries(plant(w, "monstera"))
    assert entry.kind is CareKind.feed and entry.strength is strength
    explicit = await new_occurrence(w, "f2", TaskKind.feed, origin=TaskOrigin.recurrence)
    await w.bundle.tasks.complete(
        w.helper,
        explicit,
        0,
        CompletionInput(response=TaskResponse.done, strength=FeedStrength.half),
        operation_id="op-2",
    )
    assert (await w.bundle.care.entries(plant(w, "monstera")))[0].strength is FeedStrength.half


async def test_a_pest_check_writes_its_result_and_a_repot_check_writes_no_entry(
    care_world: CareWorld,
) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    pest = await new_occurrence(w, "p", TaskKind.pest_check, origin=TaskOrigin.recurrence)
    await tasks.complete(
        w.helper, pest, 0, CompletionInput(response=TaskResponse.found_something), operation_id="1"
    )
    (entry,) = await w.bundle.care.entries(plant(w, "monstera"))
    assert entry.kind is CareKind.pest_check and entry.check_result is CheckResult.found_something
    repot = await new_occurrence(w, "r", TaskKind.repot_check, origin=TaskOrigin.recurrence)
    done = await tasks.complete(
        w.helper, repot, 0, CompletionInput(response=TaskResponse.nothing_found), operation_id="2"
    )
    assert isinstance(done, Completed) and done.record_ref is None
    assert len(await w.bundle.care.entries(plant(w, "monstera"))) == 1


async def test_a_follow_up_with_new_growth_writes_a_growth_entry(care_world: CareWorld) -> None:
    w = care_world
    occ = await new_occurrence(
        w,
        "fu",
        TaskKind.follow_up,
        origin=TaskOrigin.diagnosis_follow_up,
        issue_key=IssueKey.pests,
        earliest=0,
    )
    answer = CompletionInput(response=TaskResponse.observed, observation=ObservationKind.new_growth)
    done = await w.bundle.tasks.complete(w.helper, occ, 0, answer, operation_id="op-1")
    assert isinstance(done, Completed)
    (growth,) = await w.bundle.health.growth(plant(w, "monstera"))
    assert growth.occurrence_id == occ and done.record_ref == f"growth:{growth.id}"
    with pytest.raises(ValidationFailed):  # observed needs an observation
        await w.bundle.tasks.complete(
            w.helper,
            await new_occurrence(
                w, "fu2", TaskKind.follow_up, origin=TaskOrigin.diagnosis_follow_up
            ),
            0,
            CompletionInput(response=TaskResponse.observed),
            operation_id="op-2",
        )


async def test_symptom_gone_closes_the_diagnosis_and_the_symptoms_before_it(
    care_world: CareWorld,
) -> None:
    w, health = care_world, care_world.bundle.health
    key = plant(w, "monstera")
    old = await health.record_symptom(w.helper, key, SymptomKind.yellowing)
    w.clock.advance(MIN)
    diagnosis = await health.record_diagnosis(SYSTEM, key, _content(), analysis_id=None)
    w.clock.advance(MIN)
    later = await health.record_symptom(w.helper, key, SymptomKind.spots)
    occ = await new_occurrence(
        w,
        "fu",
        TaskKind.follow_up,
        origin=TaskOrigin.diagnosis_follow_up,
        issue_key=IssueKey.pests,
        source_ref=f"diagnosis:{diagnosis.id}",
        earliest=0,
    )
    answer = CompletionInput(
        response=TaskResponse.observed, observation=ObservationKind.symptom_gone
    )
    await w.bundle.tasks.complete(w.admin, occ, 0, answer, operation_id="op-1")
    assert await health.open_diagnosis(key) is None
    assert [s.id for s in await health.open_symptoms(key)] == [later.id]
    assert old.id not in [s.id for s in await health.open_symptoms(key)]
    (event,) = await w.events("occurrence_resolved")
    assert event.closed_diagnosis_id == diagnosis.id and event.closed_symptom_ids == (old.id,)
    assert await w.events("symptom_closed") == [] and await w.events("diagnosis_closed") == []


async def test_symptom_gone_without_a_diagnosis_closes_every_open_symptom(
    care_world: CareWorld,
) -> None:
    w, health = care_world, care_world.bundle.health
    key = plant(w, "monstera")
    a = await health.record_symptom(w.helper, key, SymptomKind.yellowing)
    b = await health.record_symptom(w.helper, key, SymptomKind.spots)
    occ = await new_occurrence(
        w, "rc", TaskKind.rescue_checkpoint, origin=TaskOrigin.rescue_checkpoint, earliest=0
    )
    answer = CompletionInput(
        response=TaskResponse.observed, observation=ObservationKind.symptom_gone
    )
    await w.bundle.tasks.complete(w.admin, occ, 0, answer, operation_id="op-1")
    (event,) = await w.events("occurrence_resolved")
    assert event.closed_diagnosis_id is None and set(event.closed_symptom_ids) == {a.id, b.id}


async def test_photo_and_intake_and_advice_completions(care_world: CareWorld) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    from tests.contracts.services import png

    photo = await w.bundle.photos.add(
        w.helper, plant(w, "monstera"), png(), source=PhotoSource.diagnosis, operation_id="p1"
    )
    request = await new_occurrence(w, "ph", TaskKind.photo_request, origin=TaskOrigin.photo_request)
    with pytest.raises(ValidationFailed):
        await tasks.complete(
            w.helper,
            request,
            0,
            CompletionInput(response=TaskResponse.photo_sent),
            operation_id="1",
        )
    sent = await tasks.complete(
        w.helper,
        request,
        0,
        CompletionInput(response=TaskResponse.photo_sent, attachment_id=photo.id),
        operation_id="2",
    )
    assert isinstance(sent, Completed) and sent.record_ref == f"attachment:{photo.id}"
    not_now = await new_occurrence(
        w, "ph2", TaskKind.photo_request, origin=TaskOrigin.photo_request
    )
    skipped = await tasks.complete(
        w.helper, not_now, 0, CompletionInput(response=TaskResponse.not_now), operation_id="3"
    )
    assert isinstance(skipped, Completed) and skipped.record_ref is None
    fix = await new_occurrence(w, "rf", TaskKind.risk_fix, origin=TaskOrigin.risk_fix)
    assert isinstance(
        await tasks.complete(
            w.helper, fix, 0, CompletionInput(response=TaskResponse.done), operation_id="4"
        ),
        Completed,
    )
    question = await new_occurrence(
        w,
        "iq",
        TaskKind.intake_question,
        origin=TaskOrigin.intake_question,
        payload={"fact": "pot"},
    )
    await tasks.complete(
        w.helper, question, 0, CompletionInput(response=TaskResponse.not_now), operation_id="5"
    )

    assert (await w.bundle.inventory.fact_states(plant(w, "monstera")))[
        LazyFact.pot
    ] is FactState.answered  # "not now" never downgrades an answer (Inventory rule 8)


async def test_a_completion_that_names_a_missing_occurrence_is_not_found(
    care_world: CareWorld,
) -> None:
    with pytest.raises(NotFound):
        await care_world.bundle.tasks.complete(
            care_world.helper, OccurrenceId(99999), 0, WATERED, operation_id="op-1"
        )


# -- bulk -------------------------------------------------------------------------------------------


async def test_bulk_records_the_eligible_waterings_with_one_batch_and_names_the_rest(
    care_world: CareWorld,
) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    a, _ = await ready_watering(w, "monstera")
    b, _ = await ready_watering(w, "sansevieria")
    c, _ = await ready_watering(w, "fern")
    w.guard.checks[c] = AlreadyResolved(
        by=w.admin.member_id, at=w.clock.now(), via=ResolvedVia.task, state=TaskState.done
    )
    rotation = await new_occurrence(w, "r", TaskKind.rotate, origin=TaskOrigin.recurrence)
    result = await tasks.complete_bulk(w.helper, (a, b, c, rotation), operation_id="op-1")
    assert result.batch_id is not None and len(result.completed) == 2
    assert {s.occurrence_id: s.reason for s in result.skipped} == {
        c: "already_resolved",
        rotation: "not_watering",
    }
    entries = [
        e
        for key in ("monstera", "sansevieria", "fern")
        for e in await w.bundle.care.entries(plant(w, key))
    ]
    assert len(entries) == 2 and {e.batch_id for e in entries} == {result.batch_id}
    assert {e.origin for e in entries} == {CareOrigin.bulk}
    assert {e.member_id for e in entries} == {w.helper.member_id}
    assert (await tasks.get(c)).state is TaskState.open
    (event,) = await w.events("bulk_completed")
    assert set(event.occurrence_ids) == {a, b} and len(event.entry_ids) == 2


async def test_bulk_skips_a_watering_whose_advice_changed_and_completes_nothing_when_all_skip(
    care_world: CareWorld,
) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    occ = await new_occurrence(w, "w", plant_key="calathea")  # critical, no ready reading
    outbox = await w.outbox_count()
    result = await tasks.complete_bulk(w.helper, (occ,), operation_id="op-1")
    assert result.batch_id is None and result.completed == ()
    assert [s.reason for s in result.skipped] == ["advice_changed"]
    assert await w.outbox_count() == outbox and (await tasks.get(occ)).state is TaskState.open


async def test_a_duplicate_in_one_bulk_list_completes_once(care_world: CareWorld) -> None:
    w = care_world
    occ, _ = await ready_watering(w)
    result = await w.bundle.tasks.complete_bulk(w.helper, (occ, occ), operation_id="op-1")
    assert len(result.completed) == 1
    assert [s.reason for s in result.skipped] == ["already_resolved"]


# -- undo -------------------------------------------------------------------------------------------


async def test_undo_reopens_an_overdue_occurrence_with_its_original_window(
    care_world: CareWorld,
) -> None:
    w, tasks, care = care_world, care_world.bundle.tasks, care_world.bundle.care
    occ = await new_occurrence(w, "w", earliest=-4, latest=-2)  # overdue
    before = await tasks.get(occ)
    done = await tasks.complete(w.helper, occ, 0, WATERED, operation_id="op-1")
    assert isinstance(done, Completed) and done.record_ref is not None
    entry_id = int(done.record_ref.split(":")[1])
    successor = await new_occurrence(w, "w2", predecessor_id=occ, earliest=5, latest=8)
    w.clock.advance(9 * MIN + 59 * timedelta(seconds=1) / 59)
    result = await care.undo(w.helper, UndoTarget(kind="care", id=entry_id))
    assert result.undone and result.reopened_occurrence_ids == (occ,)
    assert result.cancelled_occurrence_ids == (successor,)
    after = await tasks.get(occ)
    assert after.state is TaskState.open
    assert (after.earliest_on, after.latest_on) == (before.earliest_on, before.latest_on)
    assert after.is_must_do(await today(w)) and after.resolved_by is None and after.response is None
    assert (await tasks.get(successor)).state is TaskState.cancelled
    assert (
        len(await tasks.open_for_plant(plant(w, "monstera"))) == 1
    )  # the same occurrence, no second


async def test_undo_is_refused_one_second_after_ten_minutes(care_world: CareWorld) -> None:
    w, care = care_world, care_world.bundle.care
    logged = await care.log_care(w.helper, plant(w, "monstera"), CareInput(kind=CareKind.rotate))
    target = UndoTarget(kind="care", id=logged.entry.id)
    w.clock.advance(timedelta(minutes=10))
    assert await care.can_undo(w.helper, target)  # exactly ten minutes still counts
    w.clock.advance(timedelta(seconds=1))
    assert not await care.can_undo(w.helper, target)
    with pytest.raises(Refused) as err:
        await care.undo(w.helper, target)
    assert err.value.code == "undo_expired"
    assert (await care.void(w.admin, target)).undone  # the admin may at any age


async def test_undoing_a_reading_reopens_the_check_it_completed(care_world: CareWorld) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    check = await new_occurrence(w, "c", TaskKind.check, origin=TaskOrigin.calibration, earliest=0)
    answer = CompletionInput(
        response=TaskResponse.reading,
        check_kind=CheckKind.finger_depth,
        level=ReadingLevel.moist,
    )
    done = await tasks.complete(w.helper, check, 0, answer, operation_id="op-1")
    assert isinstance(done, Completed) and done.record_ref is not None
    reading_id = int(done.record_ref.split(":")[1])
    result = await w.bundle.care.undo(w.helper, UndoTarget(kind="reading", id=reading_id))
    assert result.reopened_occurrence_ids == (check,)
    assert (await tasks.get(check)).state is TaskState.open
    assert await w.bundle.care.readings(plant(w, "monstera")) == ()


async def test_undoing_a_bulk_batch_of_three_voids_and_reopens_all_three(
    care_world: CareWorld,
) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    occs = [(await ready_watering(w, key))[0] for key in ("monstera", "sansevieria", "pelargonium")]
    result = await tasks.complete_bulk(w.helper, tuple(occs), operation_id="op-1")
    assert result.batch_id is not None and len(result.completed) == 3
    (e,) = await w.events("bulk_completed")
    before = await w.outbox_count()
    undone = await w.bundle.care.undo(w.helper, UndoTarget(kind="batch", batch_id=result.batch_id))
    assert undone.undone and set(undone.reopened_occurrence_ids) == set(occs)
    assert len(undone.plant_ids) == 3 and list(undone.plant_ids) == sorted(undone.plant_ids)
    assert await w.outbox_count() == before + 1
    (voided,) = await w.events("voided")
    assert voided.target_kind == "batch" and len(voided.record_ids) == 3
    for o in occs:
        assert (await tasks.get(o)).state is TaskState.open
    assert (await tasks.get(occs[0])).batch_id is None
    again = await w.bundle.care.undo(w.helper, UndoTarget(kind="batch", batch_id=result.batch_id))
    assert not again.undone and e.batch_id == result.batch_id


async def test_the_admin_can_void_a_three_day_old_reading(care_world: CareWorld) -> None:
    w, care = care_world, care_world.bundle.care
    recorded = await read(w, ReadingLevel.moist)
    w.clock.advance(3 * DAY)
    target = UndoTarget(kind="reading", id=recorded.reading.id)
    with pytest.raises(PermissionDenied):
        await care.void(w.helper, target)
    with pytest.raises(Refused):
        await care.undo(w.admin, target)
    result = await care.void(w.admin, target)
    assert result.undone
    (reading,) = await care.readings(plant(w, "monstera"), include_voided=True)
    assert reading.voided_at == w.clock.now() and reading.voided_by == w.admin.member_id


async def test_a_helper_cannot_undo_another_members_entry(care_world: CareWorld) -> None:
    w = care_world
    logged = await water(w)
    with pytest.raises(PermissionDenied):
        await w.bundle.care.undo(w.helper, UndoTarget(kind="care", id=logged.entry.id))


async def test_undo_of_a_snoozed_then_completed_task_restores_the_pre_snooze_window(
    care_world: CareWorld,
) -> None:
    w, tasks, care = care_world, care_world.bundle.tasks, care_world.bundle.care
    occ = await new_occurrence(w, "w", plant_key="aloe", earliest=-2, latest=0)
    before = await tasks.get(occ)
    day = await today(w)
    await tasks.snooze(w.helper, occ, day + DAY)
    w.clock.advance(DAY)
    await tasks.snooze(w.helper, occ, day + 2 * DAY)  # a second snooze keeps the first window
    done = await tasks.complete(w.helper, occ, 0, WATERED, operation_id="op-1")
    assert isinstance(done, Completed) and done.record_ref is not None
    result = await care.undo(
        w.helper, UndoTarget(kind="care", id=int(done.record_ref.split(":")[1]))
    )
    assert result.reopened_occurrence_ids == (occ,)
    after = await tasks.get(occ)
    assert after.state is TaskState.open and after.snoozed_until is None
    assert (after.earliest_on, after.latest_on) == (before.earliest_on, before.latest_on)
    assert occ in [o.id for o in await tasks.due_on(await today(w))]


# -- snooze -----------------------------------------------------------------------------------------


async def test_snoozing_to_friday_and_reading_on_thursday_in_a_new_process(
    care_world: CareWorld, tmp_path: Path
) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    w.clock.set(datetime(2026, 12, 2, 6, 0, tzinfo=UTC))  # Wednesday 2 December, 07:00 in Berlin
    occ = await new_occurrence(w, "w", plant_key="aloe", earliest=0, latest=0)
    friday = (await today(w)) + 2 * DAY
    snoozed = await tasks.snooze(w.helper, occ, friday)
    assert snoozed.state is TaskState.snoozed and snoozed.snoozed_until == friday
    assert snoozed.original_latest_on == (await today(w))
    w.clock.advance(
        DAY
    )  # Thursday, a new process: fresh container and connections on the same file
    other = Database(w.settings)
    try:
        again = bundle_of(build_container(w.settings, w.clock, other))
        open_now = await again.tasks.open_for_plant(plant(w, "aloe"))
        assert [o.id for o in open_now] == [occ]  # one occurrence, no second
        assert open_now[0].state is TaskState.snoozed and open_now[0].snoozed_until == friday
        assert open_now[0].earliest_on == friday
        assert open_now[0].original_latest_on == (await today(w)) - DAY
        assert occ not in [o.id for o in await again.tasks.due_on(await today(w))]
        assert occ in [o.id for o in await again.tasks.due_on(friday)]
    finally:
        await other.close()


async def test_snooze_is_refused_without_a_limit_and_beyond_it(care_world: CareWorld) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    check = await new_occurrence(w, "c", TaskKind.check, origin=TaskOrigin.calibration)
    with pytest.raises(Refused) as none:
        await tasks.snooze(w.helper, check, (await today(w)) + DAY)
    assert none.value.code == "not_allowed"
    occ = await new_occurrence(w, "w", latest=1)  # average plant: one day past the latest day
    with pytest.raises(Refused) as far:
        await tasks.snooze(w.helper, occ, (await today(w)) + 3 * DAY)
    assert far.value.code == "past_limit"
    assert (await tasks.get(occ)).state is TaskState.open


async def test_snoozing_releases_the_claim_and_a_second_snooze_moves_the_same_occurrence(
    care_world: CareWorld,
) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    occ = await new_occurrence(w, "w", plant_key="aloe")
    await tasks.claim(w.helper, occ)
    day = await today(w)
    snoozed = await tasks.snooze(w.helper, occ, day + 2 * DAY)
    assert snoozed.claim is not None and snoozed.claim.state is ClaimState.released
    with pytest.raises(
        Refused
    ) as early:  # its window opens on day + 2: no earlier day, no same day
        await tasks.snooze(w.admin, occ, day + DAY)
    assert early.value.code == "not_open_yet"
    w.clock.advance(2 * DAY)  # the snoozed date arrives: the same occurrence snoozes again
    again = await tasks.snooze(w.admin, occ, day + 4 * DAY)
    assert again.id == occ and again.snoozed_until == day + 4 * DAY
    assert len(await tasks.open_for_plant(plant(w, "aloe"))) == 1
    assert len(await w.events("occurrence_snoozed")) == 2


# -- claims -----------------------------------------------------------------------------------------


async def test_a_claim_shows_the_claimant_and_records_no_care(care_world: CareWorld) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    occ = await new_occurrence(w, "w")
    claimed = await tasks.claim(w.helper, occ)
    assert claimed.claim is not None
    assert (await w.bundle.users.member(claimed.claim.member_id)).display_name == "Anna"
    assert await w.bundle.care.entries(plant(w, "monstera")) == ()
    (event,) = await w.events("claim_made")
    assert event.member_id == w.helper.member_id


async def test_another_members_completion_releases_the_claim(care_world: CareWorld) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    occ, seen = await ready_watering(w)
    await tasks.claim(w.helper, occ)
    done = await tasks.complete(w.admin, occ, seen, WATERED, operation_id="op-1")
    assert isinstance(done, Completed)
    assert done.occurrence.claim is not None and done.occurrence.claim.state is ClaimState.released


async def test_an_expired_unconfirmed_claim_cannot_be_taken_over(care_world: CareWorld) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    occ = await new_occurrence(w, "w")
    await tasks.claim(w.helper, occ)
    w.clock.advance(2 * HOUR + MIN)
    assert await tasks.expire_claims(w.clock.now()) == (occ,)
    with pytest.raises(Refused) as taken:  # a stale "I'll water this" button
        await tasks.claim(w.admin, occ)
    assert taken.value.code == "already_claimed"
    claim = (await tasks.get(occ)).claim
    assert claim is not None and claim.state is ClaimState.expired_unconfirmed
    assert claim.member_id == w.helper.member_id
    await tasks.claim(w.helper, occ)  # the claimant may renew their own claim


async def test_expiring_twice_writes_one_event(care_world: CareWorld) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    occ = await new_occurrence(w, "w")
    await tasks.claim(w.helper, occ)
    w.clock.advance(2 * HOUR + MIN)
    assert await tasks.expire_claims(w.clock.now()) == (occ,)
    assert await tasks.expire_claims(w.clock.now()) == ()
    (event,) = await w.events("claim_expired")
    assert [(e.occurrence_id, e.member_id) for e in event.expired] == [(occ, w.helper.member_id)]


async def test_release_by_the_claimant_names_them_and_a_missing_claim_is_refused(
    care_world: CareWorld,
) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    occ = await new_occurrence(w, "w")
    with pytest.raises(Refused) as none:
        await tasks.release_claim(w.admin, occ)
    assert none.value.code == "no_claim"
    await tasks.claim(w.helper, occ)
    await tasks.release_claim(w.helper, occ)
    (event,) = await w.events("claim_released")
    assert event.member_id == w.helper.member_id and event.reason == "released"


async def test_answering_not_watered_releases_and_the_admin_may_answer_for_the_claimant(
    care_world: CareWorld,
) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    occ, _ = await ready_watering(w)
    await tasks.claim(w.helper, occ)
    result = await tasks.answer_claim(w.admin, occ, watered=True)
    assert isinstance(result, Completed)
    (entry,) = await w.bundle.care.entries(plant(w, "monstera"))
    assert entry.member_id == w.helper.member_id and entry.recorded_by == w.admin.member_id


# -- creation, follow-ups and cancel ----------------------------------------------------------------


async def test_a_follow_up_supersedes_only_the_same_issue_key(care_world: CareWorld) -> None:
    w, tasks = care_world, care_world.bundle.tasks

    async def follow(key: str, issue: IssueKey) -> OccurrenceId:
        return await new_occurrence(
            w, key, TaskKind.follow_up, origin=TaskOrigin.diagnosis_follow_up, issue_key=issue
        )

    over = await follow("1", IssueKey.overwatering_or_root_rot)
    mites = await follow("2", IssueKey.pests)
    other_plant = await new_occurrence(
        w,
        "3",
        TaskKind.follow_up,
        origin=TaskOrigin.diagnosis_follow_up,
        issue_key=IssueKey.overwatering_or_root_rot,
        plant_key="aloe",
    )
    before = await revision(w, "monstera")
    newer = await follow("4", IssueKey.overwatering_or_root_rot)
    assert (await tasks.get(over)).state is TaskState.superseded
    assert (await tasks.get(over)).resolved_via is ResolvedVia.system
    assert (await tasks.get(mites)).state is TaskState.open
    assert (await tasks.get(other_plant)).state is TaskState.open
    assert (await tasks.get(newer)).state is TaskState.open
    assert await revision(w, "monstera") == before + 1


async def test_a_helper_cancels_a_follow_up_and_the_revision_rises_once(
    care_world: CareWorld,
) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    occ = await new_occurrence(
        w, "fu", TaskKind.follow_up, origin=TaskOrigin.diagnosis_follow_up, issue_key=IssueKey.pests
    )
    before = await revision(w, "monstera")
    cancelled = await tasks.cancel(w.helper, occ, reason="not needed")
    assert cancelled.state is TaskState.cancelled and cancelled.cancelled_by == w.helper.member_id
    assert cancelled.resolved_by == w.helper.member_id
    assert await revision(w, "monstera") == before + 1
    (event,) = await w.events("occurrence_resolved")
    assert event.state is TaskState.cancelled and event.by == w.helper.member_id
    with pytest.raises(Conflict) as again:
        await tasks.cancel(w.helper, occ, reason="twice")
    assert again.value.reason == "occurrence_not_open"


async def test_create_is_idempotent_validates_the_window_and_redate_clears_a_snooze(
    care_world: CareWorld,
) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    day = await today(w)
    occ = await new_occurrence(w, "w", plant_key="aloe", earliest=0, latest=0)
    before = await w.outbox_count()
    assert await new_occurrence(w, "w", plant_key="aloe", earliest=0, latest=0) == occ
    assert await w.outbox_count() == before  # a repeated key writes nothing
    with pytest.raises(ValidationFailed):
        await tasks.redate(SYSTEM, occ, due_on=day, earliest_on=day + DAY, latest_on=day)
    await tasks.snooze(w.helper, occ, day + 2 * DAY)
    moved = await tasks.redate(SYSTEM, occ, due_on=day, earliest_on=day, latest_on=day + 4 * DAY)
    assert moved.state is TaskState.open and moved.snoozed_until is None
    assert moved.original_latest_on == day  # only reset_original changes it
    cancelled = await tasks.cancel(SYSTEM, occ, reason="x")
    with pytest.raises(Conflict):
        await tasks.redate(SYSTEM, occ, due_on=day, earliest_on=day, latest_on=day)
    assert cancelled.resolved_via is ResolvedVia.system


async def test_queries_by_batch_resolution_day_and_original_latest_day(
    care_world: CareWorld,
) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    occ = await new_occurrence(w, "w")
    await tasks.snooze(w.helper, occ, (await today(w)) + DAY)
    day = await today(w)
    assert [o.id for o in await tasks.with_latest_between(day, day + DAY)] == [occ]
    await tasks.cancel(SYSTEM, occ, reason="x")
    assert [o.id for o in await tasks.resolved_between(day, day)] == [occ]
    assert await tasks.resolved_between(day + DAY, day + DAY) == ()


@pytest.mark.parametrize("answer", list(ObservationKind))
async def test_the_observed_answer_of_a_follow_up_is_kept_in_its_payload(
    care_world: CareWorld, answer: ObservationKind
) -> None:
    w = care_world
    occ = await new_occurrence(
        w,
        "fu",
        TaskKind.follow_up,
        origin=TaskOrigin.diagnosis_follow_up,
        issue_key=IssueKey.pests,
        earliest=0,
    )
    assert (await w.bundle.tasks.get(occ)).payload is None
    done = CompletionInput(response=TaskResponse.observed, observation=answer)
    await w.bundle.tasks.complete(w.helper, occ, 0, done, operation_id="op-1")
    assert (await w.bundle.tasks.get(occ)).payload == {"observed": answer.value}
    await w.bundle.tasks.complete(
        w.helper, occ, 0, done, operation_id="op-1"
    )  # a replay changes nothing
    assert (await w.bundle.tasks.get(occ)).payload == {"observed": answer.value}


async def test_undoing_a_ready_reading_cancels_the_must_do_watering_it_opened(
    care_world: CareWorld,
) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    recorded = await read(w, ReadingLevel.dry)
    assert recorded.opened_watering_id is not None
    opened = await tasks.get(recorded.opened_watering_id)
    assert opened.source_ref == f"reading:{recorded.reading.id}" and opened.state is TaskState.open
    result = await w.bundle.care.undo(w.admin, UndoTarget(kind="reading", id=recorded.reading.id))
    assert result.cancelled_occurrence_ids == (opened.id,)
    after = await tasks.get(opened.id)
    assert after.state is TaskState.cancelled and after.resolved_via is ResolvedVia.system
    assert await tasks.open_for_plant(plant(w, "monstera")) == ()


def _content() -> DiagnosisContent:
    return DiagnosisContent(
        summary="Spider mites",
        causes=(),
        actions=(),
        do_not=(),
        issue_key=IssueKey.pests,
        pest_type=None,
        risks_noticed=(),
        suggested_status=None,
        follow_up=None,
        staged_plan=None,
    )


async def test_the_guard_is_asked_in_the_acting_members_language(care_world: CareWorld) -> None:
    w, tasks = care_world, care_world.bundle.tasks
    evidence = Evidence(
        kind=EvidenceKind.reading,
        summary="Soil reported damp",
        happened_at=None,
        member_id=None,
        is_estimate=False,
        record_ref=None,
    )
    changed = AdviceChanged(current_action=DecisionAction.check_first, evidence=(evidence,))
    await w.bundle.users.set_language(w.helper, Language.uk)
    uk, en = await new_occurrence(w, "uk"), await new_occurrence(w, "en")
    w.guard.checks[uk] = w.guard.checks[en] = changed
    stale_uk = await tasks.complete(w.helper, uk, 0, WATERED, operation_id="op-uk")
    stale_en = await tasks.complete(w.admin, en, 0, WATERED, operation_id="op-en")
    assert isinstance(stale_uk, AdviceChanged) and isinstance(stale_en, AdviceChanged)
    assert stale_uk.evidence[0].summary == "[uk] Soil reported damp"
    assert stale_en.evidence[0].summary == "Soil reported damp"
    w.guard.langs.clear()
    await tasks.complete_bulk(w.helper, (uk,), operation_id="bulk-uk")
    await tasks.complete_bulk(w.admin, (en,), operation_id="bulk-en")
    assert w.guard.langs == [Language.uk, Language.en]

"""Intake questions, the lifecycle hooks, fact updates and photo comparisons."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import func, select

from plantnurse.db.models.services import (
    CareEventRow,
    DiagnosisRow,
    EnvironmentEventRow,
    GrowthEntryRow,
    HealthLogRow,
    NoteRow,
    PhotoComparisonRow,
    SoilReadingRow,
    SymptomRow,
    TaskOccurrenceRow,
)
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    CareKind,
    CareOrigin,
    ClaimState,
    ComparisonOutcome,
    Drainage,
    EnvironmentKind,
    FactState,
    IssueKey,
    LastWateringBand,
    LazyFact,
    ObservationKind,
    PhotoSource,
    PlantStatus,
    PotMaterial,
    PotSize,
    ReadingLevel,
    ResolvedVia,
    StatusSource,
    SymptomKind,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.errors import PermissionDenied, Refused, ValidationFailed
from plantnurse.domain.ids import OccurrenceId
from plantnurse.domain.services import CareInput, CompletionInput, PlantFactsUpdate
from plantnurse.services.care_tasks.lifecycle import _PURGED
from plantnurse.services.common.hooks import LifecycleHooks
from tests.contracts.services import png
from tests.services.care_tasks.conftest import CareWorld
from tests.services.care_tasks.helpers import DAY, HOUR, MIN, new_occurrence, plant, read
from tests.services.care_tasks.test_tasks import _content

POT = PlantFactsUpdate(
    pot_size=PotSize.large, pot_material=PotMaterial.plastic, drainage=Drainage.yes
)


async def question(w: CareWorld, fact: str, key: str = "monstera") -> OccurrenceId:
    return await new_occurrence(
        w,
        f"q-{fact}-{key}",
        TaskKind.intake_question,
        origin=TaskOrigin.intake_question,
        plant_key=key,
        payload={"fact": fact},
        earliest=0,
    )


async def test_a_helper_answers_an_open_pot_question_through_inventory_after_24_hours(
    care_world: CareWorld,
) -> None:
    w = care_world
    inventory, key = w.bundle.inventory, plant(w, "monstera")
    w.clock.advance(25 * HOUR)  # past the helper's day: the admin added this plant
    occ = await question(w, "pot")
    with pytest.raises(PermissionDenied):
        await inventory.update_facts(w.helper, key, POT)  # no question named
    other = await question(w, "medium")
    with pytest.raises(PermissionDenied):
        await inventory.update_facts(w.helper, key, POT, occurrence_id=other)  # the wrong question
    await inventory.update_facts(w.helper, key, POT, occurrence_id=occ)
    done = await w.bundle.tasks.get(occ)
    assert done.state is TaskState.done and done.resolved_record == "fact:pot"
    assert done.resolved_by == w.helper.member_id and done.resolved_via is ResolvedVia.task
    assert (await w.bundle.tasks.get(other)).state is TaskState.open


async def test_an_answer_without_an_occurrence_resolves_the_open_question_for_that_fact(
    care_world: CareWorld,
) -> None:
    w = care_world
    pot, medium = await question(w, "pot"), await question(w, "medium")
    await w.bundle.inventory.update_facts(w.admin, plant(w, "monstera"), POT)
    assert (await w.bundle.tasks.get(pot)).resolved_record == "fact:pot"
    assert (await w.bundle.tasks.get(medium)).state is TaskState.open


async def test_an_intake_watering_with_its_question_resolves_it_and_sets_the_fact(
    care_world: CareWorld,
) -> None:
    w = care_world
    key = plant(w, "monstera")
    occ = await question(w, "last_watering")
    entry = await w.bundle.care.log_intake_watering(
        w.helper, key, LastWateringBand.few_days, occurrence_id=occ
    )
    assert entry is not None
    done = await w.bundle.tasks.get(occ)
    assert done.state is TaskState.done and done.resolved_record == "fact:last_watering"
    assert (await w.bundle.inventory.fact_states(key))[LazyFact.last_watering] is FactState.answered
    (event,) = await w.events("care_logged")
    assert event.resolved_occurrence_ids == (occ,)


async def test_an_unknown_band_records_no_watering(care_world: CareWorld) -> None:
    w = care_world
    before = await w.outbox_count()
    assert (
        await w.bundle.care.log_intake_watering(
            w.helper, plant(w, "monstera"), LastWateringBand.unknown
        )
        is None
    )
    assert await w.bundle.care.entries(plant(w, "monstera")) == ()
    assert await w.outbox_count() == before


# -- lifecycle hooks --------------------------------------------------------------------------------


PLANT_TABLES = (
    CareEventRow,
    SoilReadingRow,
    EnvironmentEventRow,
    GrowthEntryRow,
    HealthLogRow,
    SymptomRow,
    DiagnosisRow,
    NoteRow,
    TaskOccurrenceRow,
    PhotoComparisonRow,
)


async def count(w: CareWorld, table: type[Any], key: int) -> int:
    async with w.uow.session() as session:
        stmt = select(func.count()).select_from(table).where(table.plant_id == key)
        return int(await session.scalar(stmt) or 0)


async def test_archiving_cancels_open_occurrences_and_restoring_reopens_none(
    care_world: CareWorld,
) -> None:
    w = care_world
    key = plant(w, "aloe")
    open_one = await new_occurrence(w, "a", plant_key="aloe")
    await w.bundle.inventory.archive(w.admin, key)
    cancelled = await w.bundle.tasks.get(open_one)
    assert cancelled.state is TaskState.cancelled and cancelled.resolved_via is ResolvedVia.system
    await w.bundle.inventory.restore(w.admin, key)
    assert await w.bundle.tasks.open_for_plant(key) == ()  # nothing comes back
    assert (await w.bundle.tasks.get(open_one)).state is TaskState.cancelled


async def test_purge_deletes_the_rows_of_every_table(
    care_world: CareWorld,
) -> None:
    w = care_world
    assert set(PLANT_TABLES) == set(_PURGED)  # a table dropped from the hook fails here
    key = plant(w, "aloe")
    now = w.clock.now()
    await new_occurrence(w, "open", plant_key="aloe")
    await w.bundle.care.log_care(w.admin, key, CareInput(kind=CareKind.mist))
    await read(w, ReadingLevel.moist, "aloe")
    await w.bundle.care.record_environment_event(
        SYSTEM,
        key,
        EnvironmentKind.rain,
        amount_mm=2.0,
        period_start=now - HOUR,
        period_end=now,
        dedupe_key="rain",
    )
    await w.bundle.health.record_growth(w.admin, key, note="leaf")
    await w.bundle.health.set_status(
        SYSTEM, key, PlantStatus.stressed, reason="x", source=StatusSource.diagnosis
    )
    await w.bundle.health.record_symptom(w.admin, key, SymptomKind.spots)
    await w.bundle.health.record_diagnosis(SYSTEM, key, _content(), analysis_id=None)
    await w.bundle.notes.add(w.admin, key, "n", source="card")
    ids = [
        (
            await w.bundle.photos.add(
                w.admin, key, png(), source=PhotoSource.diagnosis, operation_id=f"p{n}"
            )
        ).id
        for n in range(2)
    ]
    await w.bundle.health.record_photo_comparison(
        SYSTEM, key, ids[0], ids[1], ComparisonOutcome.better, "x"
    )
    follow = await new_occurrence(
        w,
        "fu",
        TaskKind.follow_up,
        origin=TaskOrigin.diagnosis_follow_up,
        issue_key=IssueKey.pests,
        plant_key="aloe",
        earliest=0,
    )
    answer = CompletionInput(response=TaskResponse.observed, observation=ObservationKind.worse)
    await w.bundle.tasks.complete(w.admin, follow, 0, answer, operation_id="op-1")
    assert (await w.bundle.tasks.get(follow)).payload == {"observed": "worse"}
    for table in PLANT_TABLES:
        assert await count(w, table, key) > 0, table  # the test is not vacuous
    await w.bundle.inventory.archive(w.admin, key)
    await w.bundle.inventory.purge(w.admin, key)
    for table in PLANT_TABLES:
        assert await count(w, table, key) == 0, table


async def test_removing_a_member_releases_their_claims(care_world: CareWorld) -> None:
    w = care_world
    occ = await new_occurrence(w, "w")
    await w.bundle.tasks.claim(w.helper, occ)
    await w.bundle.users.remove_member(w.admin, w.helper.member_id, purge_conversations=False)  # type: ignore[arg-type]
    claim = (await w.bundle.tasks.get(occ)).claim
    assert claim is not None and claim.state is ClaimState.released
    (event,) = await w.events("member_removed")
    assert event.released_occurrence_ids == (occ,)


async def test_registration_wires_the_four_services_and_the_intake_hook(
    care_world: CareWorld,
) -> None:
    hooks = care_world.container.get(LifecycleHooks)
    assert hooks.intake is not None
    assert {
        type(s).__name__
        for s in (
            care_world.bundle.care,
            care_world.bundle.health,
            care_world.bundle.notes,
            care_world.bundle.tasks,
        )
    } == {"CareService", "HealthService", "NotesService", "TasksService"}


# -- facts from chat, comparisons, health -----------------------------------------------------------


async def test_a_confirmed_repot_two_weeks_ago_is_an_approximate_repotting_entry(
    care_world: CareWorld,
) -> None:
    w = care_world
    when = w.clock.now() - 14 * DAY
    logged = await w.bundle.care.log_care(
        w.helper,
        plant(w, "monstera"),
        CareInput(kind=CareKind.repot, approximate=True, happened_at=when),
    )
    entry = logged.entry
    assert entry.kind is CareKind.repot and entry.approximate and entry.happened_at == when
    assert entry.member_id == w.helper.member_id and entry.origin is CareOrigin.app
    assert entry.recorded_at == w.clock.now()


async def test_a_confirmed_new_symptom_is_an_open_symptom(care_world: CareWorld) -> None:
    w = care_world
    symptom = await w.bundle.health.record_symptom(
        w.helper, plant(w, "monstera"), SymptomKind.yellowing
    )
    assert [s.id for s in await w.bundle.health.open_symptoms(plant(w, "monstera"))] == [symptom.id]
    assert symptom.closed_at is None and symptom.member_id == w.helper.member_id


async def test_photo_comparisons_come_back_newest_first_and_inconclusive_is_refused(
    care_world: CareWorld,
) -> None:
    w, health = care_world, care_world.bundle.health
    key = plant(w, "monstera")
    ids = []
    for n in range(2):
        photo = await w.bundle.photos.add(
            w.admin, key, png(), source=PhotoSource.diagnosis, operation_id=f"p{n}"
        )
        ids.append(photo.id)
    first = await health.record_photo_comparison(
        SYSTEM, key, ids[0], ids[1], ComparisonOutcome.better, "greener"
    )
    w.clock.advance(MIN)
    second = await health.record_photo_comparison(
        SYSTEM, key, ids[0], ids[1], ComparisonOutcome.worse, "limp"
    )
    assert [c.id for c in await health.photo_comparisons(key)] == [
        second.id,
        first.id,
    ]  # newest first
    assert [c.outcome for c in await health.photo_comparisons(key)] == [
        ComparisonOutcome.worse,
        ComparisonOutcome.better,
    ]
    with pytest.raises((Refused, ValidationFailed)):
        await health.record_photo_comparison(
            SYSTEM, key, ids[0], ids[1], ComparisonOutcome.inconclusive, "?"
        )
    with pytest.raises(PermissionDenied):
        await health.record_photo_comparison(
            w.helper, key, ids[0], ids[1], ComparisonOutcome.better, "x"
        )
    assert len(await health.photo_comparisons(key)) == 2


async def test_a_status_change_writes_one_event_with_old_and_new_and_a_symptom_keeps_both_times(
    care_world: CareWorld,
) -> None:
    w, health = care_world, care_world.bundle.health
    key = plant(w, "monstera")
    await health.set_status(
        SYSTEM, key, PlantStatus.stressed, reason="x", source=StatusSource.diagnosis
    )
    (event,) = [e for e in await w.events("status_changed") if e.plant_id == key]
    assert (event.old_status, event.new_status) == (PlantStatus.healthy, PlantStatus.stressed)
    seen = w.clock.now() - 2 * HOUR
    symptom = await health.record_symptom(w.helper, key, SymptomKind.drooping, observed_at=seen)
    assert symptom.observed_at == seen and symptom.recorded_at == w.clock.now()
    w.clock.advance(HOUR)
    closed = await health.close_symptom(w.admin, symptom.id)
    assert closed.closed_at == w.clock.now() and closed.closed_by == w.admin.member_id
    assert closed.observed_at == seen and closed.recorded_at == symptom.recorded_at


async def test_closing_a_symptom_before_it_was_observed_moves_closed_at_up_to_observed_at(
    care_world: CareWorld,
) -> None:
    w, health = care_world, care_world.bundle.health
    key = plant(w, "monstera")
    symptom = await health.record_symptom(w.helper, key, SymptomKind.drooping)
    closed = await health.close_symptom(w.admin, symptom.id, closed_at=w.clock.now() - 24 * HOUR)
    assert closed.closed_at == symptom.observed_at


# -- events -----------------------------------------------------------------------------------------


async def test_each_committed_mutation_writes_one_outbox_row_and_a_refusal_none(
    care_world: CareWorld,
) -> None:
    w = care_world
    key = plant(w, "monstera")
    start = await w.outbox_count()
    await w.bundle.care.log_care(w.admin, key, CareInput(kind=CareKind.mist))
    await read(w, ReadingLevel.moist)
    await w.bundle.notes.add(w.admin, key, "x", source="card")
    assert await w.outbox_count() == start + 3
    with pytest.raises(ValidationFailed):
        await w.bundle.care.log_care(
            w.admin, key, CareInput(kind=CareKind.mist, happened_at=w.clock.now() + DAY)
        )
    with pytest.raises(PermissionDenied):
        await w.bundle.notes.add(SYSTEM, key, "x", source="card")
    assert await w.outbox_count() == start + 3

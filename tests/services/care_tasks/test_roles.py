"""The role matrix: every mutating method of Care, Health, Notes and Tasks called as the admin, a
helper, a stranger and the system actor. A refused actor gets PermissionDenied; an allowed one
never does (another domain answer is fine: the matrix tests who may ask, not what comes of it)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from plantnurse.domain.actor import STRANGER, SYSTEM, Actor
from plantnurse.domain.enums import (
    CareKind,
    CheckKind,
    ComparisonOutcome,
    EnvironmentKind,
    LastWateringBand,
    PhotoSource,
    PlanKind,
    PlantStatus,
    ReadingLevel,
    ReviewTrend,
    StatusSource,
    SymptomKind,
    TaskKind,
    TaskOrigin,
    TaskResponse,
)
from plantnurse.domain.errors import PermissionDenied
from plantnurse.domain.ids import AttachmentId
from plantnurse.domain.services import (
    CareInput,
    CompletionInput,
    ReadingInput,
    StagedPlan,
    UndoTarget,
    WeeklyReview,
)
from tests.contracts.services import png
from tests.services.care_tasks.conftest import CareWorld
from tests.services.care_tasks.helpers import DAY, HOUR, new_occurrence, plant, today
from tests.services.care_tasks.test_tasks import _content

type Call = Callable[[CareWorld, Actor, str], Awaitable[Any]]

ADMIN, HELPER, SYSTEM_ONLY = {"admin"}, {"admin", "helper"}, {"system"}


async def _entry_by(w: CareWorld, actor: Actor, tag: str) -> int:
    """A rotation logged by the actor itself (or by the admin when the actor cannot log)."""
    who = actor if actor.member_id is not None else w.admin
    return (
        await w.bundle.care.log_care(who, plant(w, "monstera"), CareInput(kind=CareKind.rotate))
    ).entry.id


async def _claimed(w: CareWorld, actor: Actor, tag: str) -> Any:
    occ = await new_occurrence(w, tag)
    await w.bundle.tasks.claim(actor if actor.member_id is not None else w.helper, occ)
    return occ


async def _photos(w: CareWorld, tag: str) -> tuple[AttachmentId, AttachmentId]:
    add = w.bundle.photos.add
    a = await add(
        w.admin, plant(w, "monstera"), png(), source=PhotoSource.diagnosis, operation_id=f"{tag}-1"
    )
    b = await add(
        w.admin, plant(w, "monstera"), png(), source=PhotoSource.diagnosis, operation_id=f"{tag}-2"
    )
    return a.id, b.id


async def _undo(w: CareWorld, a: Actor, tag: str) -> Any:
    return await w.bundle.care.undo(a, UndoTarget(kind="care", id=await _entry_by(w, a, tag)))


async def _void(w: CareWorld, a: Actor, tag: str) -> Any:
    return await w.bundle.care.void(a, UndoTarget(kind="care", id=await _entry_by(w, a, tag)))


async def _env(w: CareWorld, a: Actor, tag: str) -> Any:
    now = w.clock.now()
    return await w.bundle.care.record_environment_event(
        a,
        plant(w, "basil"),
        EnvironmentKind.rain,
        amount_mm=1.0,
        period_start=now - HOUR,
        period_end=now,
        dedupe_key=tag,
    )


async def _close_symptom(w: CareWorld, a: Actor, tag: str) -> Any:
    symptom = await w.bundle.health.record_symptom(w.admin, plant(w, "monstera"), SymptomKind.spots)
    return await w.bundle.health.close_symptom(a, symptom.id)


async def _close_diagnosis(w: CareWorld, a: Actor, tag: str) -> Any:
    diagnosis = await w.bundle.health.record_diagnosis(
        SYSTEM, plant(w, "aloe"), _content(), analysis_id=None
    )
    return await w.bundle.health.close_diagnosis(a, diagnosis.id)


async def _comparison(w: CareWorld, a: Actor, tag: str) -> Any:
    earlier, later = await _photos(w, tag)
    return await w.bundle.health.record_photo_comparison(
        a, plant(w, "monstera"), earlier, later, ComparisonOutcome.better, "x"
    )


async def _create(w: CareWorld, a: Actor, tag: str) -> Any:
    from plantnurse.domain.services import NewOccurrence

    day = await today(w)
    return await w.bundle.tasks.create(
        a,
        NewOccurrence(
            plant_id=plant(w, "monstera"),
            kind=TaskKind.rotate,
            origin=TaskOrigin.recurrence,
            due_on=day,
            earliest_on=day,
            latest_on=day,
            idempotency_key=tag,
        ),
    )


async def _redate(w: CareWorld, a: Actor, tag: str) -> Any:
    day = await today(w)
    return await w.bundle.tasks.redate(
        a, await new_occurrence(w, tag), due_on=day, earliest_on=day, latest_on=day + DAY
    )


CASES: dict[str, tuple[set[str], Call]] = {
    "log_care": (
        HELPER,
        lambda w, a, t: w.bundle.care.log_care(
            a, plant(w, "monstera"), CareInput(kind=CareKind.rotate)
        ),
    ),
    "log_intake_watering": (
        HELPER,
        lambda w, a, t: w.bundle.care.log_intake_watering(
            a, plant(w, "monstera"), LastWateringBand.few_days
        ),
    ),
    "record_reading": (
        HELPER,
        lambda w, a, t: w.bundle.care.record_reading(
            a,
            plant(w, "monstera"),
            ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.moist),
        ),
    ),
    "undo": (HELPER, _undo),
    "void": (ADMIN, _void),
    "record_environment_event": (SYSTEM_ONLY, _env),
    "set_status": (
        {"admin", "system"},
        lambda w, a, t: w.bundle.health.set_status(
            a,
            plant(w, "monstera" if a.member_id else "aloe"),
            PlantStatus.stressed,
            reason="x",
            source=StatusSource.admin if a.member_id else StatusSource.diagnosis,
        ),
    ),
    "record_symptom": (
        HELPER,
        lambda w, a, t: w.bundle.health.record_symptom(a, plant(w, "monstera"), SymptomKind.spots),
    ),
    "close_symptom": (HELPER, _close_symptom),
    "record_growth": (
        HELPER,
        lambda w, a, t: w.bundle.health.record_growth(a, plant(w, "monstera"), note="x"),
    ),
    "record_diagnosis": (
        SYSTEM_ONLY,
        lambda w, a, t: w.bundle.health.record_diagnosis(
            a, plant(w, "monstera"), _content(), analysis_id=None
        ),
    ),
    "close_diagnosis": ({"admin", "system"}, _close_diagnosis),
    "record_plan": (
        SYSTEM_ONLY,
        lambda w, a, t: w.bundle.health.record_plan(
            a,
            plant(w, "monstera"),
            PlanKind.staged,
            StagedPlan(stages=(), standing_instructions="x"),
        ),
    ),
    "record_review": (
        SYSTEM_ONLY,
        lambda w, a, t: w.bundle.health.record_review(
            a,
            plant(w, "monstera"),
            WeeklyReview(trend=ReviewTrend.stable, working="x", change="y", status_suggestion=None),
        ),
    ),
    "record_photo_comparison": (SYSTEM_ONLY, _comparison),
    "notes_add": (
        HELPER,
        lambda w, a, t: w.bundle.notes.add(a, plant(w, "monstera"), "hello", source="card"),
    ),
    "create": (SYSTEM_ONLY, _create),
    "redate": (SYSTEM_ONLY, _redate),
    "supersede": (
        SYSTEM_ONLY,
        lambda w, a, t: _with(w, t, lambda o: w.bundle.tasks.supersede(a, o)),
    ),
    "cancel": (
        {"admin", "system"},
        lambda w, a, t: _with(w, t, lambda o: w.bundle.tasks.cancel(a, o, reason="x")),
    ),
    "complete": (
        HELPER,
        lambda w, a, t: _with(
            w,
            t,
            lambda o: w.bundle.tasks.complete(
                a, o, 0, CompletionInput(response=TaskResponse.done), operation_id=t
            ),
            TaskKind.rotate,
        ),
    ),
    "complete_bulk": (
        HELPER,
        lambda w, a, t: _with(
            w, t, lambda o: w.bundle.tasks.complete_bulk(a, (o,), operation_id=t)
        ),
    ),
    "snooze": (HELPER, lambda w, a, t: _with(w, t, lambda o: _snooze(w, a, o))),
    "claim": (HELPER, lambda w, a, t: _with(w, t, lambda o: w.bundle.tasks.claim(a, o))),
    "release_claim": (
        HELPER,
        lambda w, a, t: _claimed_then(w, a, t, lambda o: w.bundle.tasks.release_claim(a, o)),
    ),
    "answer_claim": (
        HELPER,
        lambda w, a, t: _claimed_then(
            w, a, t, lambda o: w.bundle.tasks.answer_claim(a, o, watered=False)
        ),
    ),
}


async def _with(
    w: CareWorld, tag: str, call: Callable[[Any], Awaitable[Any]], kind: TaskKind = TaskKind.water
) -> Any:
    return await call(await new_occurrence(w, tag, kind))


async def _claimed_then(
    w: CareWorld, a: Actor, tag: str, call: Callable[[Any], Awaitable[Any]]
) -> Any:
    return await call(await _claimed(w, a, tag))


async def _snooze(w: CareWorld, a: Actor, occ: Any) -> Any:
    return await w.bundle.tasks.snooze(a, occ, (await today(w)) + DAY)


@pytest.mark.parametrize("name", list(CASES))
async def test_role_matrix(care_world: CareWorld, name: str) -> None:
    allowed, call = CASES[name]
    actors = {
        "admin": care_world.admin,
        "helper": care_world.helper,
        "stranger": STRANGER,
        "system": SYSTEM,
    }
    for who, actor in actors.items():
        tag = f"{name}-{who}"
        if who in allowed:
            await call(care_world, actor, tag)  # must not raise anything
        else:
            with pytest.raises(PermissionDenied):
                await call(care_world, actor, tag)


async def test_the_system_actor_never_logs_care_or_a_reading(care_world: CareWorld) -> None:
    w = care_world
    for kind in CareKind:
        with pytest.raises(PermissionDenied):
            await w.bundle.care.log_care(SYSTEM, plant(w, "monstera"), CareInput(kind=kind))
    assert await w.bundle.care.entries(plant(w, "monstera")) == ()

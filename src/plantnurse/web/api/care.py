"""Care logging and task completion (web-api.md sections 10.16-10.23).

Every action goes through the same service calls as the Telegram buttons. The handlers check what a
task offers, call one service method and describe the outcome; guards, windows, snooze limits and
roles are the services' (Tasks.complete runs CareGuard.can_complete inside its transaction)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from plantnurse.domain import limits
from plantnurse.domain.enums import (
    CareKind,
    CheckKind,
    CheckResult,
    FeedStrength,
    GrowingMedium,
    ObservationKind,
    ReadingLevel,
    ReadingMeaning,
    TaskKind,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.errors import Refused, ValidationFailed
from plantnurse.domain.ids import NudgeId, OccurrenceId, OperationId, PlantId
from plantnurse.domain.nudges import NudgeStore
from plantnurse.domain.services import (
    TASK_RESPONSES,
    AdviceChanged,
    AlreadyResolved,
    CareInput,
    CompletionInput,
    Evidence,
    Health,
    ReadingInput,
    UndoTarget,
)
from plantnurse.web.constants import CARE_AMOUNT_MAX_ML
from plantnurse.web.deps import provide
from plantnurse.web.models import REVISION_BOUND, BoundedId, MemberRef
from plantnurse.web.screen_models import (
    WATERING_KINDS,
    AdviceOut,
    AlertOut,
    Composer,
    PlantStateOut,
    RecordKind,
    RecordRef,
    composer,
    record_of,
    response_options,
)

router = APIRouter()


class _Request(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class CompleteIn(_Request):
    seen_care_revision: Annotated[
        int, REVISION_BOUND
    ]  # OccurrenceItem.care_state_revision the screen showed
    response: TaskResponse
    check_kind: CheckKind | None = (
        None  # set iff response == reading; must match the offered option
    )
    level: ReadingLevel | None = None
    observation: ObservationKind | None = None
    operation_id: OperationId
    override_stale: bool = False  # "I already watered it"


class CompleteOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    outcome: Literal["completed", "already_resolved", "advice_changed"]
    occurrence_id: OccurrenceId
    record: RecordRef | None
    hint: Literal["send_photo_in_chat"] | None
    resolved_by: MemberRef | None
    resolved_at: datetime | None
    can_water_too: bool  # already resolved watering: "I watered it too"
    advice: AdviceOut | None
    evidence: tuple[Evidence, ...]
    can_override: bool  # advice changed on a watering: "I already watered it"
    state: PlantStateOut


class CareIn(_Request):
    kind: CareKind
    operation_id: OperationId
    amount_ml: int | None = Field(default=None, gt=0, le=CARE_AMOUNT_MAX_ML)
    strength: FeedStrength | None = None
    check_result: CheckResult | None = None


class CareOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    record: RecordRef
    resolved_occurrence_ids: tuple[OccurrenceId, ...]
    state: PlantStateOut


class ReadingIn(_Request):
    check_kind: CheckKind
    level: ReadingLevel
    operation_id: OperationId


class ReadingOutcomeOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    record: RecordRef
    meaning: ReadingMeaning
    opened_watering_id: OccurrenceId | None  # a ready reading opened a must-do watering for today
    released_claim_ids: tuple[OccurrenceId, ...]
    state: PlantStateOut


class GrowthIn(_Request):
    note: str | None = Field(default=None, max_length=limits.NOTE)
    operation_id: OperationId


class GrowthOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    record: RecordRef


class UndoIn(_Request):
    kind: RecordKind
    id: BoundedId


class UndoOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    result: Literal["undone", "already_undone"]
    state: PlantStateOut | None  # null when it was already undone: the client reloads


async def check_offered(c: Composer, kind: TaskKind, plant_id: PlantId, body: CompleteIn) -> None:
    """422 unless the request is one of the options the Mini App offers for this task (11.1)."""
    if body.response not in TASK_RESPONSES[kind]:
        raise ValidationFailed("response", "not_for_kind")
    wording = await c.wording(plant_id) if body.response is TaskResponse.reading else None
    asked = (body.response, body.check_kind, body.level, body.observation)
    if not any(
        (o.response, o.check_kind, o.level, o.observation) == asked
        for o in response_options(kind, wording)
    ):
        raise ValidationFailed("response", "not_offered")


@router.post("/api/occurrences/{occurrence_id}/complete")
async def complete(
    occurrence_id: BoundedId, body: CompleteIn, c: Annotated[Composer, Depends(composer)]
) -> CompleteOut:
    occurrence = await c.tasks.get(OccurrenceId(occurrence_id))
    kind, plant_id = occurrence.kind, occurrence.plant_id
    await check_offered(c, kind, plant_id, body)
    result = await c.tasks.complete(
        c.actor,
        occurrence.id,
        body.seen_care_revision,
        CompletionInput(
            response=body.response,
            check_kind=body.check_kind,
            level=body.level,
            observation=body.observation,
        ),
        operation_id=body.operation_id,
        override_stale=body.override_stale,
    )
    state = await c.state(plant_id)
    if isinstance(result, AlreadyResolved):
        return CompleteOut(
            outcome="already_resolved",
            occurrence_id=occurrence.id,
            record=None,
            hint=None,
            resolved_by=await c.member(result.by) if result.by is not None else None,
            resolved_at=result.at,
            can_water_too=kind is TaskKind.water,
            advice=None,
            evidence=(),
            can_override=False,
            state=state,
        )
    if isinstance(result, AdviceChanged):
        advice = await c.guarded(plant_id)
        return CompleteOut(
            outcome="advice_changed",
            occurrence_id=occurrence.id,
            record=None,
            hint=None,
            resolved_by=None,
            resolved_at=None,
            can_water_too=False,
            advice=advice,
            evidence=result.evidence,
            can_override=kind in WATERING_KINDS,
            state=state,
        )
    named = record_of(result.record_ref)
    # A "not yet" reading leaves the task open, so there is no resolution instant: it is now.
    recorded_at = result.occurrence.resolved_at or c.now
    return CompleteOut(
        outcome="completed",
        occurrence_id=occurrence.id,
        record=await c.record(named[0], named[1], recorded_at) if named else None,
        hint="send_photo_in_chat" if body.response is TaskResponse.found_something else None,
        resolved_by=None,
        resolved_at=None,
        can_water_too=False,
        advice=None,
        evidence=(),
        can_override=False,
        state=state,
    )


@router.post("/api/occurrences/{occurrence_id}/claim")
async def claim(
    occurrence_id: BoundedId, c: Annotated[Composer, Depends(composer)]
) -> PlantStateOut:
    claimed = await c.tasks.claim(c.actor, OccurrenceId(occurrence_id))
    return await c.state(claimed.plant_id)


@router.delete("/api/occurrences/{occurrence_id}/claim")
async def release_claim(
    occurrence_id: BoundedId, c: Annotated[Composer, Depends(composer)]
) -> PlantStateOut:
    released = await c.tasks.release_claim(c.actor, OccurrenceId(occurrence_id))
    return await c.state(released.plant_id)


@router.post("/api/occurrences/{occurrence_id}/snooze")
async def snooze(
    occurrence_id: BoundedId, c: Annotated[Composer, Depends(composer)]
) -> PlantStateOut:
    oid = OccurrenceId(occurrence_id)
    tomorrow = c.today + timedelta(days=1)
    try:
        snoozed = await c.tasks.snooze(c.actor, oid, tomorrow)
    except Refused:
        # a repeated tap (the first answer was lost) finds it already snoozed to tomorrow: that is
        # the first result, as in the bot (bot/nudges/handlers.py)
        again = await c.tasks.get(oid)
        if again.state is not TaskState.snoozed or again.snoozed_until != tomorrow:
            raise
        snoozed = again
    return await c.state(snoozed.plant_id)


@router.post("/api/plants/{plant_id}/care")
async def log_care(
    plant_id: BoundedId, body: CareIn, c: Annotated[Composer, Depends(composer)]
) -> CareOut:
    pid = PlantId(plant_id)
    kind = body.kind
    if kind is CareKind.water and (await c.plant(pid)).medium is GrowingMedium.water_culture:
        kind = (
            CareKind.water_change
        )  # a top-up of water culture is a water change (as the bot logs it)
    logged = await c.care.log_care(
        c.actor,
        pid,
        CareInput(
            kind=kind,
            happened_at=c.now,
            amount_ml=body.amount_ml,
            strength=body.strength,
            check_result=body.check_result,
        ),
        operation_id=body.operation_id,
    )
    return CareOut(
        record=await c.record("care", logged.entry.id, logged.entry.recorded_at),
        resolved_occurrence_ids=logged.resolved_occurrence_ids,
        state=await c.state(pid),
    )


@router.post("/api/plants/{plant_id}/readings")
async def record_reading(
    plant_id: BoundedId, body: ReadingIn, c: Annotated[Composer, Depends(composer)]
) -> ReadingOutcomeOut:
    pid = PlantId(plant_id)
    recorded = await c.care.record_reading(
        c.actor,
        pid,
        ReadingInput(check_kind=body.check_kind, level=body.level, happened_at=c.now),
        operation_id=body.operation_id,
    )
    reading = recorded.reading
    return ReadingOutcomeOut(
        record=await c.record("reading", reading.id, reading.recorded_at),
        meaning=reading.meaning,
        opened_watering_id=recorded.opened_watering_id,
        released_claim_ids=recorded.released_claim_ids,
        state=await c.state(pid),
    )


@router.post("/api/plants/{plant_id}/growth")
async def record_growth(
    plant_id: BoundedId,
    body: GrowthIn,
    c: Annotated[Composer, Depends(composer)],
    health: Annotated[Health, Depends(provide(Health))],
) -> GrowthOut:
    entry = await health.record_growth(
        c.actor,
        PlantId(plant_id),
        note=body.note,
        happened_at=c.now,
        operation_id=body.operation_id,
    )
    return GrowthOut(record=await c.record("growth", entry.id, entry.recorded_at))


@router.post("/api/undo")
async def undo(body: UndoIn, c: Annotated[Composer, Depends(composer)]) -> UndoOut:
    undone = await c.care.undo(c.actor, UndoTarget(kind=body.kind, id=body.id))
    if not undone.undone:
        return UndoOut(result="already_undone", state=None)
    return UndoOut(result="undone", state=await c.state(undone.plant_ids[0]))


@router.post("/api/alerts/{nudge_id}/acknowledge")
async def acknowledge(
    nudge_id: BoundedId,
    c: Annotated[Composer, Depends(composer)],
    nudges: Annotated[NudgeStore, Depends(provide(NudgeStore))],
) -> AlertOut:
    alert = await c.alert(await nudges.acknowledge(NudgeId(nudge_id), c.actor))
    if alert is None:
        raise Refused("not_an_alert")
    return alert

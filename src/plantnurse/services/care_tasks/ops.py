"""Transaction-level building blocks shared by Care, Health and Tasks.

Every function runs inside the caller's transaction (`Tx`) and writes no event: the public service
method that owns the call emits its one event. The care-state revision is raised through
`bump_care_state_revision`, which raises it at most once per call and plant.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.db.models.services import (
    CareEventRow,
    PlantFactRow,
    PlantRow,
    SoilReadingRow,
    TaskOccurrenceRow,
    UserRow,
)
from plantnurse.domain.engine import CareGuard
from plantnurse.domain.enums import (
    ActorKind,
    CareKind,
    CareOrigin,
    CheckKind,
    CheckResult,
    ClaimState,
    FactState,
    FeedStrength,
    GrowingMedium,
    LazyFact,
    ReadingLevel,
    ReadingMeaning,
    ResolvedVia,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.errors import NotFound, ValidationFailed
from plantnurse.domain.ids import BatchId, MemberId, OccurrenceId, PlantId
from plantnurse.domain.services import NewOccurrence, ReadingInput, ReadingRecorded
from plantnurse.services.care_tasks.constants import (
    CHECK_LEVELS,
    METER_DRY_UP_TO,
    METER_MAX,
    METER_MIDDLE_UP_TO,
    METER_MIN,
    OPEN_STATES,
    PRE_SNOOZE_KEY,
    READY_KEY_PREFIX,
    ROUND_KINDS,
    SOIL_CHECK_KINDS,
    TASK_FOR_CARE,
)
from plantnurse.services.care_tasks.rows import reading_of
from plantnurse.services.common.constants import FUTURE_SLACK
from plantnurse.services.common.plants import bump_care_state_revision
from plantnurse.services.common.uow import Tx, session_memo


def check_when(now: datetime, value: datetime | None, field: str = "happened_at") -> datetime:
    """The time a record says it happened: now by default, never more than 5 minutes ahead."""
    if value is None:
        return now
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValidationFailed(field, "naive")
    if value > now + FUTURE_SLACK:
        raise ValidationFailed(field, "future")
    return value


async def need_plant(session: AsyncSession, plant_id: PlantId) -> None:
    """NotFound unless the plant exists (read methods name no actor, so no plant lock)."""

    async def exists() -> bool:
        return await session.get(PlantRow, plant_id) is not None

    if not await session_memo(session, ("plant.exists", int(plant_id)), exists):
        raise NotFound("plant", plant_id)


async def require_member_row(tx: Tx, member_id: MemberId) -> None:
    if await tx.session.get(UserRow, member_id) is None:
        raise NotFound("member", member_id)


def check_kinds_for(medium: GrowingMedium) -> tuple[CheckKind, ...]:
    """care-rules.md section 1 rule 1: the check kinds that belong to a growing medium."""
    if medium in (GrowingMedium.soil, GrowingMedium.unknown):
        return SOIL_CHECK_KINDS
    if medium is GrowingMedium.bark:
        return (CheckKind.bark_weight,)
    if medium is GrowingMedium.clay_pebbles_reservoir:
        return (CheckKind.reservoir,)
    return ()


def level_of(reading: ReadingInput) -> tuple[ReadingLevel, ReadingMeaning]:
    """The level and meaning a reading stores: the given level, or the meter value's level."""
    if (reading.level is None) == (reading.meter_value is None):
        raise ValidationFailed("level", "exactly_one_of_level_and_meter_value")
    levels = CHECK_LEVELS[reading.check_kind]
    if reading.meter_value is not None:
        if reading.check_kind not in SOIL_CHECK_KINDS:
            raise ValidationFailed("meter_value", "soil_only")
        if not METER_MIN <= reading.meter_value <= METER_MAX:
            raise ValidationFailed("meter_value", "out_of_range")
        if reading.meter_value <= METER_DRY_UP_TO:
            return levels[0]
        return levels[1] if reading.meter_value <= METER_MIDDLE_UP_TO else levels[2]
    for level, meaning in levels:
        if level is reading.level:
            return level, meaning
    raise ValidationFailed("level", "not_for_check_kind")


# -- occurrences ----------------------------------------------------------------------------------


async def occurrence_row(tx: Tx, occurrence_id: OccurrenceId) -> TaskOccurrenceRow:
    row = await tx.session.get(TaskOccurrenceRow, occurrence_id)
    if row is None:
        raise NotFound("occurrence", occurrence_id)
    return row


async def open_rows(
    tx: Tx, plant_id: PlantId, kinds: set[TaskKind | None] | None = None
) -> list[TaskOccurrenceRow]:
    """The plant's open and snoozed occurrences by ID, of the given kinds when any are given."""
    stmt = (
        select(TaskOccurrenceRow)
        .where(TaskOccurrenceRow.plant_id == plant_id, TaskOccurrenceRow.state.in_(OPEN_STATES))
        .order_by(TaskOccurrenceRow.id)
    )
    rows = list((await tx.session.execute(stmt)).scalars())
    return rows if kinds is None else [r for r in rows if r.kind in kinds]


def drop_claim(row: TaskOccurrenceRow) -> bool:
    """Release a live claim (active or expired-unconfirmed); True when there was one."""
    if row.claim_state in (ClaimState.active, ClaimState.expired_unconfirmed):
        row.claim_state = ClaimState.released
        return True
    return False


def forget_pre_snooze(row: TaskOccurrenceRow) -> None:
    """Drop the saved pre-snooze window once the occurrence has a window of its own again."""
    if row.payload and PRE_SNOOZE_KEY in row.payload:
        row.payload = {k: v for k, v in row.payload.items() if k != PRE_SNOOZE_KEY} or None


async def resolve_row(
    tx: Tx,
    row: TaskOccurrenceRow,
    *,
    state: TaskState,
    via: ResolvedVia,
    by: MemberId | None,
    response: TaskResponse | None = None,
    record: str | None = None,
    cancelled_by: MemberId | None = None,
    reason: str | None = None,
    batch_id: BatchId | None = None,
) -> None:
    """End an occurrence (done, cancelled or superseded): stamps, ends its claim, raises the revision."""
    row.state = state
    row.resolved_at = tx.now
    row.resolved_by = by
    row.resolved_via = via
    row.response = response
    row.resolved_record = record
    row.cancelled_by = cancelled_by
    row.cancel_reason = reason
    row.batch_id = batch_id
    drop_claim(row)
    await tx.session.flush()
    await bump_care_state_revision(tx, PlantId(row.plant_id))


async def insert_occurrence(tx: Tx, new: NewOccurrence, created_by: ActorKind) -> TaskOccurrenceRow:
    row = TaskOccurrenceRow(
        plant_id=new.plant_id,
        kind=new.kind,
        origin=new.origin,
        state=TaskState.open,
        due_on=new.due_on,
        earliest_on=new.earliest_on,
        latest_on=new.latest_on,
        original_latest_on=new.latest_on,
        source_ref=new.source_ref,
        observation=new.observation,
        payload=None if new.payload is None else dict(new.payload),
        issue_key=new.issue_key,
        predecessor_id=new.predecessor_id,
        idempotency_key=new.idempotency_key,
        created_at=tx.now,
        created_by_kind=created_by,
    )
    tx.session.add(row)
    await tx.session.flush()
    return row


async def set_fact(tx: Tx, plant_id: PlantId, fact: LazyFact, state: FactState) -> None:
    """The plant_facts row of a lazy fact (Inventory's table, written in this transaction)."""
    row = await tx.session.get(PlantFactRow, (plant_id, fact))
    if row is None:
        tx.session.add(PlantFactRow(plant_id=plant_id, fact=fact, state=state, updated_at=tx.now))
    elif (
        row.state is not state and row.state is not FactState.answered
    ):  # never downgraded (rule 8)
        row.state = state
        row.updated_at = tx.now
    await tx.session.flush()


# -- care entries ---------------------------------------------------------------------------------


async def add_care_entry(
    tx: Tx,
    *,
    plant_id: PlantId,
    member_id: MemberId,
    recorded_by: MemberId,
    kind: CareKind,
    happened_at: datetime,
    origin: CareOrigin,
    approximate: bool = False,
    occurrence_id: OccurrenceId | None = None,
    batch_id: BatchId | None = None,
    amount_ml: int | None = None,
    strength: FeedStrength | None = None,
    check_result: CheckResult | None = None,
    operation_id: str | None = None,
    reconcile: bool = True,
) -> tuple[CareEventRow, tuple[OccurrenceId, ...]]:
    """Insert a care entry, raise the revision and resolve the plant's matching open occurrences.

    The occurrence the entry completes (`occurrence_id`) is left to its caller."""
    row = CareEventRow(
        plant_id=plant_id,
        kind=kind,
        happened_at=happened_at,
        recorded_at=tx.now,
        approximate=approximate,
        origin=origin,
        member_id=member_id,
        recorded_by=recorded_by,
        occurrence_id=occurrence_id,
        batch_id=batch_id,
        amount_ml=amount_ml,
        strength=strength,
        check_result=check_result,
        operation_id=operation_id,
        voided_at=None,
        voided_by=None,
        void_reason=None,
    )
    tx.session.add(row)
    await tx.session.flush()
    await bump_care_state_revision(tx, plant_id)
    resolved: list[OccurrenceId] = []
    if reconcile and origin is not CareOrigin.intake:
        wanted: set[TaskKind | None] = {TASK_FOR_CARE.get(kind)}
        if kind is CareKind.water:
            wanted.add(TaskKind.check)
        if kind is CareKind.refill:
            wanted.add(TaskKind.reservoir_check)
        rows = await open_rows(tx, plant_id, wanted)
        rounds = [r for r in rows if r.kind in ROUND_KINDS]
        if rounds:  # a round series: the entry covers the earliest round, or only its own
            keep = rounds[:0] if occurrence_id is not None else rounds[:1]
            rows = [r for r in rows if r.kind not in ROUND_KINDS or r in keep]
        for occ in rows:
            if occ.id != occurrence_id:
                await resolve_row(
                    tx,
                    occ,
                    state=TaskState.done,
                    via=ResolvedVia.care,
                    by=member_id,
                    record=f"care:{row.id}",
                )
                resolved.append(OccurrenceId(occ.id))
    return row, tuple(resolved)


# -- readings -------------------------------------------------------------------------------------


async def add_reading(
    tx: Tx,
    guard: CareGuard,
    plant: PlantRow,
    *,
    today: date,
    reading: ReadingInput,
    member_id: MemberId,
    recorded_by: MemberId,
    happened_at: datetime,
    occurrence_id: OccurrenceId | None = None,
    operation_id: str | None = None,
) -> tuple[SoilReadingRow, ReadingRecorded]:
    """Insert a reading and its effects: revision, the open check resolved, claims released by a
    not-ready or veto reading, and the must-do watering a ready reading opens."""
    plant_id = PlantId(plant.id)
    if reading.check_kind not in check_kinds_for(plant.medium):
        raise ValidationFailed("check_kind", "not_for_medium")
    level, meaning = level_of(reading)
    row = SoilReadingRow(
        plant_id=plant_id,
        check_kind=reading.check_kind,
        level=level,
        meaning=meaning,
        ready=meaning is ReadingMeaning.ready,
        meter_value=reading.meter_value,
        happened_at=happened_at,
        recorded_at=tx.now,
        member_id=member_id,
        recorded_by=recorded_by,
        occurrence_id=occurrence_id,
        operation_id=operation_id,
        voided_at=None,
        voided_by=None,
        void_reason=None,
    )
    tx.session.add(row)
    await tx.session.flush()
    revision = await bump_care_state_revision(tx, plant_id)
    resolved: list[OccurrenceId] = []
    released: list[OccurrenceId] = []
    for occ in await open_rows(tx, plant_id):
        if occ.kind in (TaskKind.check, TaskKind.reservoir_check) and occ.id != occurrence_id:
            await resolve_row(
                tx,
                occ,
                state=TaskState.done,
                via=ResolvedVia.care,
                by=member_id,
                record=f"reading:{row.id}",
            )
            resolved.append(OccurrenceId(occ.id))
        elif (
            meaning is not ReadingMeaning.ready
            and occ.kind in (TaskKind.water, TaskKind.refill)
            and drop_claim(occ)
        ):
            released.append(OccurrenceId(occ.id))
    opened: OccurrenceId | None = None
    if meaning is ReadingMeaning.ready and await guard.water_allowed(
        plant_id, with_reading=reading_of(row)
    ):
        opened, superseded = await _open_must_do(tx, plant, row, today)
        resolved.extend(superseded)  # events.md: a side-effect resolution is listed, never silent
    return row, ReadingRecorded(
        reading=reading_of(row),
        opened_watering_id=opened,
        resolved_occurrence_ids=tuple(resolved),
        released_claim_ids=tuple(released),
        care_state_revision=revision,
    )


async def reseat_must_do(
    tx: Tx, plant: PlantRow, guard: CareGuard, today: date
) -> OccurrenceId | None:
    """After an undo cancelled a ready reading's watering: if the plant's current reading (the
    latest not voided) is still ready, its must-do watering is opened again, keyed to that reading."""
    stmt = (
        select(SoilReadingRow)
        .where(SoilReadingRow.plant_id == plant.id, SoilReadingRow.voided_at.is_(None))
        .order_by(SoilReadingRow.happened_at.desc(), SoilReadingRow.id.desc())
        .limit(1)
    )
    latest = (await tx.session.execute(stmt)).scalar_one_or_none()
    if latest is None or not latest.ready:
        return None
    if not await guard.water_allowed(PlantId(plant.id), with_reading=reading_of(latest)):
        return None
    return (await _open_must_do(tx, plant, latest, today))[0]


async def _open_must_do(
    tx: Tx, plant: PlantRow, reading: SoilReadingRow, today: date
) -> tuple[OccurrenceId, list[OccurrenceId]]:
    """One must-do watering for today, superseding the plant's open decision watering; returns it
    and the occurrences it superseded."""
    plant_id = PlantId(plant.id)
    kind = (
        TaskKind.refill if plant.medium is GrowingMedium.clay_pebbles_reservoir else TaskKind.water
    )
    rows = await open_rows(tx, plant_id)
    for occ in rows:
        if occ.origin is TaskOrigin.ready_reading and occ.kind is kind:
            return OccurrenceId(occ.id), []
    superseded: list[OccurrenceId] = []
    for occ in rows:
        if occ.origin is TaskOrigin.decision and occ.kind in (TaskKind.water, TaskKind.refill):
            await resolve_row(tx, occ, state=TaskState.superseded, via=ResolvedVia.system, by=None)
            superseded.append(OccurrenceId(occ.id))
    key = f"{READY_KEY_PREFIX}{reading.id}"
    taken = (
        await tx.session.execute(
            select(func.count()).where(
                or_(
                    TaskOccurrenceRow.idempotency_key == key,
                    TaskOccurrenceRow.idempotency_key.startswith(f"{key}:"),
                )
            )
        )
    ).scalar_one()
    new = await insert_occurrence(
        tx,
        NewOccurrence(
            plant_id=plant_id,
            kind=kind,
            origin=TaskOrigin.ready_reading,
            due_on=today,
            earliest_on=today,
            latest_on=today,
            # a cancelled watering keeps its key: a re-opened one gets the next suffix
            idempotency_key=key if not taken else f"{key}:{taken}",
            source_ref=f"reading:{reading.id}",
        ),
        ActorKind.system,
    )
    return OccurrenceId(new.id), superseded

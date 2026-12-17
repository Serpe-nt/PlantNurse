"""Health: status, symptoms, growth, diagnoses, plans, reviews and photo comparisons."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.exc import IntegrityError

from plantnurse.db.models.services import (
    DiagnosisRow,
    GrowthEntryRow,
    HealthLogRow,
    PhotoComparisonRow,
    SymptomRow,
)
from plantnurse.domain import events as ev
from plantnurse.domain import limits
from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import (
    ActorKind,
    ComparisonOutcome,
    HealthLogKind,
    PlanKind,
    PlantStatus,
    StatusSource,
    SymptomKind,
)
from plantnurse.domain.errors import NotFound, Refused, ValidationFailed
from plantnurse.domain.ids import (
    AnalysisId,
    AttachmentId,
    ComparisonId,
    DiagnosisId,
    GrowthEntryId,
    HealthLogId,
    MemberId,
    OccurrenceId,
    OperationId,
    PlantId,
    ProtocolId,
    SymptomId,
)
from plantnurse.domain.services import (
    Diagnosis,
    DiagnosisContent,
    GrowthEntry,
    HealthLogEntry,
    Inventory,
    PhotoComparisonRecord,
    Photos,
    Plant,
    SecondOpinion,
    StagedPlan,
    Symptom,
    WeeklyReview,
)
from plantnurse.services.care_tasks.deps import Deps
from plantnurse.services.care_tasks.ops import check_when, need_plant, occurrence_row
from plantnurse.services.care_tasks.rows import (
    comparison_of,
    diagnosis_of,
    growth_of,
    health_log_of,
    symptom_of,
)
from plantnurse.services.common.permissions import (
    require_admin_or_system,
    require_member,
    require_system,
)
from plantnurse.services.common.plants import lock_plant, set_plant_status
from plantnurse.services.common.uow import Tx

_SYSTEM_SOURCES = (StatusSource.diagnosis, StatusSource.rescue, StatusSource.review)


async def add_growth(
    tx: Tx,
    *,
    plant_id: PlantId,
    member_id: MemberId,
    note: str | None,
    happened_at: datetime,
    occurrence_id: OccurrenceId | None = None,
    operation_id: str | None = None,
) -> GrowthEntryRow:
    row = GrowthEntryRow(
        plant_id=plant_id,
        note=note,
        happened_at=happened_at,
        recorded_at=tx.now,
        member_id=member_id,
        occurrence_id=occurrence_id,
        operation_id=operation_id,
        voided_at=None,
        voided_by=None,
    )
    tx.session.add(row)
    await tx.session.flush()
    return row


async def close_for_follow_up(
    tx: Tx, plant_id: PlantId, source_ref: str | None, member_id: MemberId
) -> tuple[DiagnosisId | None, tuple[SymptomId, ...]]:
    """ "Symptom gone": close the diagnosis the follow-up names (else the plant's open one) and the
    open symptoms recorded before it (every open symptom when there is no diagnosis)."""
    diagnosis: DiagnosisRow | None = None
    if source_ref is not None and source_ref.startswith("diagnosis:"):
        found = await tx.session.get(DiagnosisRow, int(source_ref.split(":", 1)[1]))
        if found is not None and found.plant_id == plant_id:
            while found is not None and found.superseded_by is not None:  # the current one
                found = await tx.session.get(DiagnosisRow, found.superseded_by)
            diagnosis = found
    if diagnosis is None:
        diagnosis = await _open_diagnosis_row(tx, plant_id)
    closed_diagnosis: DiagnosisId | None = None
    if diagnosis is not None and diagnosis.closed_at is None:
        diagnosis.closed_at = tx.now
        closed_diagnosis = DiagnosisId(diagnosis.id)
    stmt = select(SymptomRow).where(SymptomRow.plant_id == plant_id, SymptomRow.closed_at.is_(None))
    if diagnosis is not None:
        stmt = stmt.where(SymptomRow.recorded_at <= diagnosis.recorded_at)
    closed: list[SymptomId] = []
    for symptom in (await tx.session.execute(stmt.order_by(SymptomRow.id))).scalars().all():
        symptom.closed_at = symptom.closed_recorded_at = tx.now
        symptom.closed_by = member_id
        closed.append(SymptomId(symptom.id))
    await tx.session.flush()
    return closed_diagnosis, tuple(closed)


async def _open_diagnosis_row(tx: Tx, plant_id: PlantId) -> DiagnosisRow | None:
    stmt = (
        select(DiagnosisRow)
        .where(
            DiagnosisRow.plant_id == plant_id,
            DiagnosisRow.superseded_by.is_(None),
            DiagnosisRow.closed_at.is_(None),
        )
        .order_by(DiagnosisRow.id.desc())
    )
    return (await tx.session.execute(stmt)).scalars().first()


class HealthService:
    def __init__(self, deps: Deps, inventory: Inventory, photos: Photos) -> None:
        self._d = deps
        self._inventory = inventory
        self._photos = photos

    # -- status ------------------------------------------------------------------------------------

    async def set_status(
        self,
        actor: Actor,
        plant_id: PlantId,
        status: PlantStatus,
        *,
        reason: str,
        source: StatusSource,
    ) -> Plant:
        require_admin_or_system(actor, "set_status")
        async with self._d.uow.transaction() as tx:
            plant = await lock_plant(tx, plant_id)
            old = plant.status
            if status is old:
                raise Refused("unchanged")
            improving = status < old
            if actor.kind is ActorKind.system:
                if improving:
                    raise Refused("system_cannot_improve")
                if source not in _SYSTEM_SOURCES:
                    raise ValidationFailed("source", "not_for_system")
            elif improving and list(PlantStatus).index(old) - list(PlantStatus).index(status) > 1:
                raise Refused("one_level_at_a_time")
            await set_plant_status(tx, plant_id, status)
            tx.session.add(
                HealthLogRow(
                    plant_id=plant_id,
                    kind=HealthLogKind.status_change,
                    old_status=old,
                    new_status=status,
                    source=source,
                    reason=reason,
                    actor_kind=actor.kind,
                    member_id=actor.member_id,
                    happened_at=tx.now,
                    recorded_at=tx.now,
                )
            )
            await tx.session.flush()
            await tx.emit(
                ev.StatusChangedEvent,
                plant_id=plant_id,
                old_status=old,
                new_status=status,
                source=source,
            )
        return await self._inventory.plant(plant_id)

    async def status_history(
        self, plant_id: PlantId, *, since: datetime | None = None
    ) -> tuple[HealthLogEntry, ...]:
        stmt = select(HealthLogRow).where(
            HealthLogRow.plant_id == plant_id, HealthLogRow.kind == HealthLogKind.status_change
        )
        if since is not None:
            stmt = stmt.where(HealthLogRow.happened_at >= since)
        return await self._log(plant_id, stmt)

    async def last_improvement(self, plant_id: PlantId) -> datetime | None:
        better = [
            h.happened_at
            for h in await self.status_history(plant_id)
            if h.old_status is not None and h.new_status is not None and h.new_status < h.old_status
        ]
        return max(better) if better else None

    async def _log(self, plant_id: PlantId, stmt: Select[Any]) -> tuple[HealthLogEntry, ...]:
        ordered = stmt.order_by(HealthLogRow.happened_at.desc(), HealthLogRow.id.desc())
        async with self._d.uow.session() as session:
            await need_plant(session, plant_id)
            return tuple(health_log_of(r) for r in (await session.execute(ordered)).scalars())

    # -- symptoms and growth -----------------------------------------------------------------------

    async def record_symptom(
        self,
        actor: Actor,
        plant_id: PlantId,
        kind: SymptomKind,
        *,
        note: str | None = None,
        observed_at: datetime | None = None,
    ) -> Symptom:
        require_member(actor, "record_symptom")
        assert actor.member_id is not None
        if note is not None and len(note) > limits.SYMPTOM_NOTE:
            raise ValidationFailed("note", "too_long")
        async with self._d.uow.transaction() as tx:
            await lock_plant(tx, plant_id)
            row = SymptomRow(
                plant_id=plant_id,
                kind=kind,
                note=note,
                observed_at=check_when(tx.now, observed_at, "observed_at"),
                recorded_at=tx.now,
                member_id=actor.member_id,
                closed_at=None,
                closed_recorded_at=None,
                closed_by=None,
            )
            tx.session.add(row)
            await tx.session.flush()
            await tx.emit(
                ev.SymptomRecordedEvent, symptom_id=SymptomId(row.id), plant_id=plant_id, kind=kind
            )
            return symptom_of(row)

    async def close_symptom(
        self,
        actor: Actor,
        symptom_id: SymptomId,
        *,
        closed_at: datetime | None = None,
        occurrence_id: OccurrenceId | None = None,
    ) -> Symptom:
        require_member(actor, "close_symptom")
        async with self._d.uow.transaction() as tx:
            row = await tx.session.get(SymptomRow, symptom_id)
            if row is None:
                raise NotFound("symptom", symptom_id)
            if row.closed_at is not None:  # closing a closed symptom changes nothing
                tx.no_event()
                return symptom_of(row)
            # a symptom cannot be gone before it was seen (services.md §2, QA round 5)
            row.closed_at = max(check_when(tx.now, closed_at, "closed_at"), row.observed_at)
            row.closed_recorded_at = tx.now
            row.closed_by = actor.member_id
            await tx.session.flush()
            await tx.emit(
                ev.SymptomClosedEvent, symptom_id=symptom_id, plant_id=PlantId(row.plant_id)
            )
            return symptom_of(row)

    async def open_symptoms(self, plant_id: PlantId) -> tuple[Symptom, ...]:
        return await self.symptoms(plant_id)

    async def symptoms(
        self, plant_id: PlantId, *, since: datetime | None = None, include_closed: bool = False
    ) -> tuple[Symptom, ...]:
        stmt = select(SymptomRow).where(SymptomRow.plant_id == plant_id)
        if not include_closed:
            stmt = stmt.where(SymptomRow.closed_at.is_(None))
        if since is not None:
            stmt = stmt.where(SymptomRow.observed_at >= since)
        stmt = stmt.order_by(SymptomRow.observed_at.desc(), SymptomRow.id.desc())
        async with self._d.uow.session() as session:
            await need_plant(session, plant_id)
            return tuple(symptom_of(r) for r in (await session.execute(stmt)).scalars())

    async def record_growth(
        self,
        actor: Actor,
        plant_id: PlantId,
        *,
        note: str | None = None,
        happened_at: datetime | None = None,
        occurrence_id: OccurrenceId | None = None,
        operation_id: OperationId | None = None,
    ) -> GrowthEntry:
        require_member(actor, "record_growth")
        assert actor.member_id is not None
        if note is not None and len(note) > limits.NOTE:
            raise ValidationFailed("note", "too_long")
        async with self._d.uow.transaction() as tx:
            await lock_plant(tx, plant_id)
            if operation_id is not None:
                stmt = select(GrowthEntryRow).where(GrowthEntryRow.operation_id == operation_id)
                first = (await tx.session.execute(stmt)).scalar_one_or_none()
                if first is not None:
                    tx.no_event()
                    return growth_of(first)
            if occurrence_id is not None:
                await occurrence_row(tx, occurrence_id)
            row = await add_growth(
                tx,
                plant_id=plant_id,
                member_id=actor.member_id,
                note=note,
                happened_at=check_when(tx.now, happened_at),
                occurrence_id=occurrence_id,
                operation_id=operation_id,
            )
            await tx.emit(ev.GrowthRecordedEvent, entry_id=GrowthEntryId(row.id), plant_id=plant_id)
            return growth_of(row)

    async def growth(
        self, plant_id: PlantId, *, since: datetime | None = None
    ) -> tuple[GrowthEntry, ...]:
        stmt = select(GrowthEntryRow).where(
            GrowthEntryRow.plant_id == plant_id, GrowthEntryRow.voided_at.is_(None)
        )
        if since is not None:
            stmt = stmt.where(GrowthEntryRow.happened_at >= since)
        stmt = stmt.order_by(GrowthEntryRow.happened_at.desc(), GrowthEntryRow.id.desc())
        async with self._d.uow.session() as session:
            await need_plant(session, plant_id)
            return tuple(growth_of(r) for r in (await session.execute(stmt)).scalars())

    # -- diagnoses ---------------------------------------------------------------------------------

    async def record_diagnosis(
        self,
        actor: Actor,
        plant_id: PlantId,
        content: DiagnosisContent,
        *,
        analysis_id: AnalysisId | None,
    ) -> Diagnosis:
        require_system(actor, "record_diagnosis")
        today = await self._d.today()
        due = (
            None
            if content.follow_up is None
            else today + timedelta(days=content.follow_up.due_in_days)
        )
        async with self._d.uow.transaction() as tx:
            await lock_plant(tx, plant_id)
            row = DiagnosisRow(
                plant_id=plant_id,
                analysis_id=analysis_id,
                issue_key=content.issue_key,
                pest_type=content.pest_type,
                content=content.model_dump(mode="json"),
                suggested_status=content.suggested_status,
                follow_up_due_on=due,
                follow_up_observation=None
                if content.follow_up is None
                else content.follow_up.observation,
                recorded_at=tx.now,
                superseded_by=None,
                closed_at=None,
            )
            tx.session.add(row)
            await _flush(tx, "analysis_id")
            stmt = select(DiagnosisRow).where(
                DiagnosisRow.plant_id == plant_id,
                DiagnosisRow.id != row.id,
                DiagnosisRow.issue_key == content.issue_key,
                DiagnosisRow.superseded_by.is_(None),
                DiagnosisRow.closed_at.is_(None),
            )
            superseded: list[DiagnosisId] = []
            for older in (await tx.session.execute(stmt.order_by(DiagnosisRow.id))).scalars():
                older.superseded_by = row.id
                superseded.append(DiagnosisId(older.id))
            await tx.session.flush()
            await tx.emit(
                ev.DiagnosisRecordedEvent,
                diagnosis_id=DiagnosisId(row.id),
                plant_id=plant_id,
                issue_key=content.issue_key,
                pest_type=content.pest_type,
                follow_up_due_on=due,
                follow_up_observation=row.follow_up_observation,
                risks_noticed=content.risks_noticed,
                superseded_ids=tuple(superseded),
            )
            return diagnosis_of(row)

    async def open_diagnosis(self, plant_id: PlantId) -> Diagnosis | None:
        stmt = (
            select(DiagnosisRow)
            .where(
                DiagnosisRow.plant_id == plant_id,
                DiagnosisRow.superseded_by.is_(None),
                DiagnosisRow.closed_at.is_(None),
            )
            .order_by(DiagnosisRow.id.desc())
        )
        async with self._d.uow.session() as session:
            await need_plant(session, plant_id)
            row = (await session.execute(stmt)).scalars().first()
            return None if row is None else diagnosis_of(row)

    async def diagnoses(self, plant_id: PlantId) -> tuple[Diagnosis, ...]:
        stmt = (
            select(DiagnosisRow)
            .where(DiagnosisRow.plant_id == plant_id)
            .order_by(DiagnosisRow.id.desc())
        )
        async with self._d.uow.session() as session:
            await need_plant(session, plant_id)
            return tuple(diagnosis_of(r) for r in (await session.execute(stmt)).scalars())

    async def close_diagnosis(self, actor: Actor, diagnosis_id: DiagnosisId) -> None:
        require_admin_or_system(actor, "close_diagnosis")
        async with self._d.uow.transaction() as tx:
            row = await tx.session.get(DiagnosisRow, diagnosis_id)
            if row is None:
                raise NotFound("diagnosis", diagnosis_id)
            if row.closed_at is not None:
                tx.no_event()
                return
            row.closed_at = tx.now
            await tx.session.flush()
            await tx.emit(
                ev.DiagnosisClosedEvent, diagnosis_id=diagnosis_id, plant_id=PlantId(row.plant_id)
            )

    # -- plans and reviews -------------------------------------------------------------------------

    async def record_plan(
        self,
        actor: Actor,
        plant_id: PlantId,
        kind: PlanKind,
        plan: StagedPlan | SecondOpinion,
        *,
        diagnosis_id: DiagnosisId | None = None,
        protocol_id: ProtocolId | None = None,
    ) -> HealthLogEntry:
        require_system(actor, "record_plan")
        if isinstance(plan, SecondOpinion) != (kind is PlanKind.second_opinion):
            raise ValidationFailed("plan", "wrong_type_for_kind")
        async with self._d.uow.transaction() as tx:
            await lock_plant(tx, plant_id)
            row = self._log_row(
                tx,
                plant_id,
                actor,
                HealthLogKind.second_opinion
                if kind is PlanKind.second_opinion
                else HealthLogKind.plan,
                plan_kind=kind,
                payload=plan.model_dump(mode="json"),
                diagnosis_id=diagnosis_id,
                protocol_id=protocol_id,
            )
            await _flush(tx, "protocol_id")
            await tx.emit(
                ev.PlanRecordedEvent,
                health_log_id=HealthLogId(row.id),
                plant_id=plant_id,
                plan_kind=kind,
                diagnosis_id=diagnosis_id,
                protocol_id=protocol_id,
            )
            return health_log_of(row)

    async def plans(
        self,
        plant_id: PlantId,
        *,
        since: datetime | None = None,
        kinds: tuple[PlanKind, ...] | None = None,
    ) -> tuple[HealthLogEntry, ...]:
        stmt = select(HealthLogRow).where(
            HealthLogRow.plant_id == plant_id, HealthLogRow.plan_kind.is_not(None)
        )
        if kinds is not None:
            stmt = stmt.where(HealthLogRow.plan_kind.in_(kinds))
        if since is not None:
            stmt = stmt.where(HealthLogRow.happened_at >= since)
        return await self._log(plant_id, stmt)

    async def latest_plan(
        self, plant_id: PlantId, kind: PlanKind | None = None
    ) -> HealthLogEntry | None:
        found = await self.plans(plant_id, kinds=None if kind is None else (kind,))
        return found[0] if found else None

    async def record_review(
        self, actor: Actor, plant_id: PlantId, review: WeeklyReview
    ) -> HealthLogEntry:
        require_system(actor, "record_review")
        async with self._d.uow.transaction() as tx:
            await lock_plant(tx, plant_id)
            row = self._log_row(
                tx,
                plant_id,
                actor,
                HealthLogKind.weekly_review,
                payload=review.model_dump(mode="json"),
            )
            await tx.session.flush()
            await tx.emit(
                ev.ReviewRecordedEvent, health_log_id=HealthLogId(row.id), plant_id=plant_id
            )
            return health_log_of(row)

    async def latest_review(self, plant_id: PlantId) -> HealthLogEntry | None:
        stmt = select(HealthLogRow).where(
            HealthLogRow.plant_id == plant_id, HealthLogRow.kind == HealthLogKind.weekly_review
        )
        found = await self._log(plant_id, stmt)
        return found[0] if found else None

    @staticmethod
    def _log_row(
        tx: Tx, plant_id: PlantId, actor: Actor, kind: HealthLogKind, **fields: object
    ) -> HealthLogRow:
        row = HealthLogRow(
            plant_id=plant_id,
            kind=kind,
            actor_kind=actor.kind,
            member_id=actor.member_id,
            happened_at=tx.now,
            recorded_at=tx.now,
            **fields,
        )
        tx.session.add(row)
        return row

    # -- photo comparisons -------------------------------------------------------------------------

    async def record_photo_comparison(
        self,
        actor: Actor,
        plant_id: PlantId,
        earlier: AttachmentId,
        later: AttachmentId,
        outcome: ComparisonOutcome,
        evidence: str,
        *,
        analysis_id: AnalysisId | None = None,
    ) -> PhotoComparisonRecord:
        require_system(actor, "record_photo_comparison")
        if outcome is ComparisonOutcome.inconclusive:
            raise Refused("inconclusive_not_recorded")
        for attachment_id in (earlier, later):
            await self._photos.attachment(attachment_id)  # NotFound when it does not exist
        async with self._d.uow.transaction() as tx:
            await lock_plant(tx, plant_id)
            row = PhotoComparisonRow(
                plant_id=plant_id,
                earlier_attachment_id=earlier,
                later_attachment_id=later,
                outcome=outcome,
                evidence=evidence,
                analysis_id=analysis_id,
                recorded_at=tx.now,
            )
            tx.session.add(row)
            await _flush(tx, "analysis_id")
            await tx.emit(
                ev.PhotoComparedEvent,
                comparison_id=ComparisonId(row.id),
                plant_id=plant_id,
                outcome=outcome,
            )
            return comparison_of(row)

    async def photo_comparisons(self, plant_id: PlantId) -> tuple[PhotoComparisonRecord, ...]:
        stmt = (
            select(PhotoComparisonRow)
            .where(PhotoComparisonRow.plant_id == plant_id)
            .order_by(PhotoComparisonRow.recorded_at.desc(), PhotoComparisonRow.id.desc())
        )
        async with self._d.uow.session() as session:
            await need_plant(session, plant_id)
            return tuple(comparison_of(r) for r in (await session.execute(stmt)).scalars())


async def _flush(tx: Tx, field: str) -> None:
    """Flush a new row; a reference to a record that does not exist is a validation error."""
    try:
        await tx.session.flush()
    except IntegrityError as exc:
        raise ValidationFailed(field, "unknown") from exc

"""Table rows to DTOs for Care, Health, Notes and Tasks."""

from __future__ import annotations

from collections.abc import Callable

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
from plantnurse.domain.ids import (
    AnalysisId,
    AttachmentId,
    BatchId,
    CareEntryId,
    ComparisonId,
    DiagnosisId,
    EnvironmentEventId,
    GrowthEntryId,
    HealthLogId,
    MemberId,
    NoteId,
    OccurrenceId,
    PlantId,
    ProtocolId,
    ReadingId,
    SymptomId,
)
from plantnurse.domain.services import (
    CareEntry,
    Claim,
    Diagnosis,
    DiagnosisContent,
    EnvironmentEvent,
    GrowthEntry,
    HealthLogEntry,
    Note,
    Occurrence,
    PhotoComparisonRecord,
    Reading,
    Symptom,
)


def _opt[T](make: Callable[[int], T], value: int | None) -> T | None:
    return None if value is None else make(value)


def care_entry_of(r: CareEventRow) -> CareEntry:
    return CareEntry(
        id=CareEntryId(r.id),
        plant_id=PlantId(r.plant_id),
        kind=r.kind,
        happened_at=r.happened_at,
        recorded_at=r.recorded_at,
        approximate=r.approximate,
        origin=r.origin,
        member_id=MemberId(r.member_id),
        recorded_by=MemberId(r.recorded_by),
        occurrence_id=_opt(OccurrenceId, r.occurrence_id),
        batch_id=None if r.batch_id is None else BatchId(r.batch_id),
        amount_ml=r.amount_ml,
        strength=r.strength,
        check_result=r.check_result,
        voided_at=r.voided_at,
        voided_by=_opt(MemberId, r.voided_by),
        void_reason=r.void_reason,
    )


def reading_of(r: SoilReadingRow) -> Reading:
    return Reading(
        id=ReadingId(r.id),
        plant_id=PlantId(r.plant_id),
        check_kind=r.check_kind,
        level=r.level,
        meaning=r.meaning,
        meter_value=r.meter_value,
        happened_at=r.happened_at,
        recorded_at=r.recorded_at,
        member_id=MemberId(r.member_id),
        recorded_by=MemberId(r.recorded_by),
        occurrence_id=_opt(OccurrenceId, r.occurrence_id),
        voided_at=r.voided_at,
        voided_by=_opt(MemberId, r.voided_by),
        void_reason=r.void_reason,
    )


def environment_of(r: EnvironmentEventRow) -> EnvironmentEvent:
    return EnvironmentEvent(
        id=EnvironmentEventId(r.id),
        plant_id=PlantId(r.plant_id),
        kind=r.kind,
        amount_mm=r.amount_mm,
        period_start=r.period_start,
        period_end=r.period_end,
        happened_at=r.happened_at,
        recorded_at=r.recorded_at,
    )


def growth_of(r: GrowthEntryRow) -> GrowthEntry:
    return GrowthEntry(
        id=GrowthEntryId(r.id),
        plant_id=PlantId(r.plant_id),
        note=r.note,
        happened_at=r.happened_at,
        recorded_at=r.recorded_at,
        member_id=MemberId(r.member_id),
        occurrence_id=_opt(OccurrenceId, r.occurrence_id),
        voided_at=r.voided_at,
    )


def health_log_of(r: HealthLogRow) -> HealthLogEntry:
    return HealthLogEntry(
        id=HealthLogId(r.id),
        plant_id=PlantId(r.plant_id),
        kind=r.kind,
        old_status=r.old_status,
        new_status=r.new_status,
        source=r.source,
        reason=r.reason,
        plan_kind=r.plan_kind,
        payload=r.payload,
        diagnosis_id=_opt(DiagnosisId, r.diagnosis_id),
        protocol_id=_opt(ProtocolId, r.protocol_id),
        actor_kind=r.actor_kind,
        member_id=_opt(MemberId, r.member_id),
        happened_at=r.happened_at,
        recorded_at=r.recorded_at,
    )


def symptom_of(r: SymptomRow) -> Symptom:
    return Symptom(
        id=SymptomId(r.id),
        plant_id=PlantId(r.plant_id),
        kind=r.kind,
        note=r.note,
        observed_at=r.observed_at,
        recorded_at=r.recorded_at,
        member_id=MemberId(r.member_id),
        closed_at=r.closed_at,
        closed_by=_opt(MemberId, r.closed_by),
    )


def diagnosis_of(r: DiagnosisRow) -> Diagnosis:
    return Diagnosis(
        id=DiagnosisId(r.id),
        plant_id=PlantId(r.plant_id),
        analysis_id=_opt(AnalysisId, r.analysis_id),
        content=DiagnosisContent.model_validate(r.content),
        follow_up_due_on=r.follow_up_due_on,
        recorded_at=r.recorded_at,
        superseded_by=_opt(DiagnosisId, r.superseded_by),
        closed_at=r.closed_at,
    )


def comparison_of(r: PhotoComparisonRow) -> PhotoComparisonRecord:
    return PhotoComparisonRecord(
        id=ComparisonId(r.id),
        plant_id=PlantId(r.plant_id),
        earlier_attachment_id=AttachmentId(r.earlier_attachment_id),
        later_attachment_id=AttachmentId(r.later_attachment_id),
        outcome=r.outcome,
        evidence=r.evidence,
        recorded_at=r.recorded_at,
    )


def note_of(r: NoteRow) -> Note:
    source = r.source
    if source not in ("chat", "card"):
        raise ValueError("a stored note has source chat or card")
    return Note(
        id=NoteId(r.id),
        plant_id=PlantId(r.plant_id),
        text=r.text,
        source=source,
        member_id=MemberId(r.member_id),
        created_at=r.created_at,
    )


def occurrence_of(r: TaskOccurrenceRow) -> Occurrence:
    claim = None
    if r.claim_state is not None and r.claimant_id is not None:
        assert r.claimed_at is not None and r.claim_expires_at is not None
        claim = Claim(
            member_id=MemberId(r.claimant_id),
            claimed_at=r.claimed_at,
            expires_at=r.claim_expires_at,
            state=r.claim_state,
        )
    return Occurrence(
        id=OccurrenceId(r.id),
        plant_id=PlantId(r.plant_id),
        kind=r.kind,
        origin=r.origin,
        state=r.state,
        due_on=r.due_on,
        earliest_on=r.earliest_on,
        latest_on=r.latest_on,
        original_latest_on=r.original_latest_on,
        snoozed_until=r.snoozed_until,
        source_ref=r.source_ref,
        observation=r.observation,
        payload=r.payload,
        issue_key=r.issue_key,
        predecessor_id=_opt(OccurrenceId, r.predecessor_id),
        created_at=r.created_at,
        resolved_at=r.resolved_at,
        resolved_by=_opt(MemberId, r.resolved_by),
        resolved_via=r.resolved_via,
        response=r.response,
        resolved_record=r.resolved_record,
        cancelled_by=_opt(MemberId, r.cancelled_by),
        cancel_reason=r.cancel_reason,
        batch_id=None if r.batch_id is None else BatchId(r.batch_id),
        claim=claim,
    )

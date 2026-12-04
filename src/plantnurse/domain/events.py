"""Outbox events: one frozen model per event of docs/contracts/events.md section 2.

Each subclasses plantnurse.events.Event, which registers it in the dispatcher's type registry."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import ClassVar, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict

from plantnurse.domain.enums import (
    ArtState,
    CareKind,
    CareOrigin,
    ComparisonOutcome,
    DecisionAction,
    DecisionSource,
    EnvironmentKind,
    FactState,
    IssueKey,
    LazyFact,
    NudgeKind,
    ObservationKind,
    PestType,
    PhotoSource,
    PlanKind,
    PlantStatus,
    ProtocolKind,
    ProtocolState,
    ReadingMeaning,
    ResolvedVia,
    RiskCloseReason,
    Role,
    StandingRiskKind,
    StatusSource,
    SymptomKind,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
    UrgentAlertKind,
    VoidReason,
)
from plantnurse.domain.ids import (
    AssetKey,
    AttachmentId,
    BatchId,
    CareEntryId,
    ComparisonId,
    DecisionId,
    DiagnosisId,
    EnvironmentEventId,
    GrowthEntryId,
    HealthLogId,
    InviteId,
    LocationId,
    MemberId,
    NoteId,
    NudgeId,
    OccurrenceId,
    PlacementId,
    PlantId,
    ProtocolId,
    ReadingId,
    RiskId,
    RoomId,
    SpeciesKey,
    SymptomId,
    WindowId,
)
from plantnurse.events import Event


class MemberJoinedEvent(Event):
    """`member_joined` (events.md section 2)."""

    event_type: ClassVar[str] = "member_joined"

    member_id: MemberId
    role: Role


class MemberUpdatedEvent(Event):
    """`member_updated` (events.md section 2)."""

    event_type: ClassVar[str] = "member_updated"

    member_id: MemberId


class InviteCreatedEvent(Event):
    """`invite_created` (events.md section 2)."""

    event_type: ClassVar[str] = "invite_created"

    invite_id: InviteId


class InviteRevokedEvent(Event):
    """`invite_revoked` (events.md section 2)."""

    event_type: ClassVar[str] = "invite_revoked"

    invite_id: InviteId


class MemberRemovedEvent(Event):
    """`member_removed` (events.md section 2)."""

    event_type: ClassVar[str] = "member_removed"

    member_id: MemberId
    telegram_user_id: int
    purge_conversations: bool
    released_occurrence_ids: tuple[
        OccurrenceId, ...
    ]  # occurrences whose claim by this member the removal released


class PurgeRequestedEvent(Event):
    """`purge_requested` (events.md section 2)."""

    event_type: ClassVar[str] = "purge_requested"

    member_id: MemberId


class SwitchesChangedEvent(Event):
    """`switches_changed` (events.md section 2)."""

    event_type: ClassVar[str] = "switches_changed"

    member_id: MemberId
    care_messages_on: bool
    urgent_alerts_on: bool


class SettingsChangedEvent(Event):
    """`settings_changed` (events.md section 2)."""

    event_type: ClassVar[str] = "settings_changed"

    fields: tuple[str, ...]  # names of the HouseholdSettings fields that changed
    revision: int  # HouseholdSettings.revision after the change


class LocationChangedEvent(Event):
    """`location_changed` (events.md section 2)."""

    event_type: ClassVar[str] = "location_changed"

    location_id: LocationId | None  # None: the location was cleared


class RoomCreatedEvent(Event):
    """`room_created` (events.md section 2)."""

    event_type: ClassVar[str] = "room_created"

    room_id: RoomId


class RoomChangedEvent(Event):
    """`room_changed` (events.md section 2)."""

    event_type: ClassVar[str] = "room_changed"

    room_id: RoomId
    revision: int  # the room's new revision
    removed_window_ids: tuple[WindowId, ...]


class PlantCreatedEvent(Event):
    """`plant_created` (events.md section 2)."""

    event_type: ClassVar[str] = "plant_created"

    plant_id: PlantId
    room_id: RoomId
    added_by: MemberId


class PlantFactsChangedEvent(Event):
    """`plant_facts_changed` (events.md section 2)."""

    event_type: ClassVar[str] = "plant_facts_changed"

    plant_id: PlantId
    fields: tuple[str, ...]  # names of the PlantFactsUpdate fields that changed
    resolved_occurrence_ids: tuple[
        OccurrenceId, ...
    ]  # the intake question the call answered (services.md Inventory rule 9)


class SpeciesSetEvent(Event):
    """`species_set` (events.md section 2)."""

    event_type: ClassVar[str] = "species_set"

    plant_id: PlantId
    species_key: SpeciesKey | None
    previous_key: SpeciesKey | None
    confirmed: bool


class PlacementChangedEvent(Event):
    """`placement_changed` (events.md section 2)."""

    event_type: ClassVar[str] = "placement_changed"

    plant_id: PlantId
    placement_id: PlacementId
    room_id: RoomId
    previous_room_id: RoomId  # the room of the placement it replaced; never None, because create_plant makes the first placement and emits plant_created instead; equal to room_id for set_spot and set_height
    outdoor: bool
    effective_from: AwareDatetime
    resolved_occurrence_ids: tuple[OccurrenceId, ...]  # the intake question the call answered


class FactStateChangedEvent(Event):
    """`fact_state_changed` (events.md section 2)."""

    event_type: ClassVar[str] = "fact_state_changed"

    plant_id: PlantId
    fact: LazyFact
    state: FactState
    resolved_occurrence_ids: tuple[OccurrenceId, ...]  # the intake question the call answered


class PlantArchivedEvent(Event):
    """`plant_archived` (events.md section 2)."""

    event_type: ClassVar[str] = "plant_archived"

    plant_id: PlantId
    cancelled_occurrence_ids: tuple[
        OccurrenceId, ...
    ]  # the open and snoozed occurrences archiving cancelled


class PlantRestoredEvent(Event):
    """`plant_restored` (events.md section 2)."""

    event_type: ClassVar[str] = "plant_restored"

    plant_id: PlantId


class PlantPurgedEvent(Event):
    """`plant_purged` (events.md section 2)."""

    event_type: ClassVar[str] = "plant_purged"

    plant_id: PlantId
    blob_hashes: tuple[
        str, ...
    ]  # every copy hash (original and derived) of the blobs the purge deleted


class PhotoAddedEvent(Event):
    """`photo_added` (events.md section 2)."""

    event_type: ClassVar[str] = "photo_added"

    attachment_id: AttachmentId
    plant_id: PlantId | None  # None: an intake upload
    source: PhotoSource
    uploader_id: MemberId


class PhotoLinkedEvent(Event):
    """`photo_linked` (events.md section 2)."""

    event_type: ClassVar[str] = "photo_linked"

    attachment_ids: tuple[AttachmentId, ...]  # the attachments this call linked
    plant_id: PlantId


class PhotoDeletedEvent(Event):
    """`photo_deleted` (events.md section 2)."""

    event_type: ClassVar[str] = "photo_deleted"

    attachment_id: AttachmentId
    plant_id: PlantId | None
    blob_hashes: tuple[str, ...]  # the original and every derived copy of the attachment's blob
    blob_deleted: bool  # False: another attachment still uses the blob


class CareLoggedEvent(Event):
    """`care_logged` (events.md section 2)."""

    event_type: ClassVar[str] = "care_logged"

    entry_id: CareEntryId
    plant_id: PlantId
    kind: CareKind
    origin: CareOrigin
    approximate: bool
    member_id: MemberId  # who acted
    resolved_occurrence_ids: tuple[OccurrenceId, ...]
    care_state_revision: int


class ReadingRecordedEvent(Event):
    """`reading_recorded` (events.md section 2)."""

    event_type: ClassVar[str] = "reading_recorded"

    reading_id: ReadingId
    plant_id: PlantId
    meaning: ReadingMeaning
    opened_watering_id: OccurrenceId | None  # the must-do watering a ready reading opened
    resolved_occurrence_ids: tuple[OccurrenceId, ...]
    released_claim_ids: tuple[
        OccurrenceId, ...
    ]  # occurrences whose claim a not-ready or veto reading released
    care_state_revision: int


class VoidedEvent(Event):
    """`voided` (events.md section 2)."""

    event_type: ClassVar[str] = "voided"

    target_kind: Literal["care", "reading", "growth", "batch"]
    record_ids: tuple[
        int, ...
    ]  # the voided care entry, reading or growth entry IDs (a batch: its care entry IDs)
    plant_ids: tuple[PlantId, ...]  # ascending
    reason: VoidReason
    reopened_occurrence_ids: tuple[OccurrenceId, ...]
    cancelled_occurrence_ids: tuple[OccurrenceId, ...]


class EnvironmentRecordedEvent(Event):
    """`environment_recorded` (events.md section 2)."""

    event_type: ClassVar[str] = "environment_recorded"

    environment_event_id: EnvironmentEventId
    plant_id: PlantId
    kind: EnvironmentKind


class StatusChangedEvent(Event):
    """`status_changed` (events.md section 2)."""

    event_type: ClassVar[str] = "status_changed"

    plant_id: PlantId
    old_status: PlantStatus
    new_status: PlantStatus
    source: StatusSource


class SymptomRecordedEvent(Event):
    """`symptom_recorded` (events.md section 2)."""

    event_type: ClassVar[str] = "symptom_recorded"

    symptom_id: SymptomId
    plant_id: PlantId
    kind: SymptomKind


class SymptomClosedEvent(Event):
    """`symptom_closed` (events.md section 2)."""

    event_type: ClassVar[str] = "symptom_closed"

    symptom_id: SymptomId
    plant_id: PlantId


class GrowthRecordedEvent(Event):
    """`growth_recorded` (events.md section 2)."""

    event_type: ClassVar[str] = "growth_recorded"

    entry_id: GrowthEntryId
    plant_id: PlantId


class DiagnosisRecordedEvent(Event):
    """`diagnosis_recorded` (events.md section 2)."""

    event_type: ClassVar[str] = "diagnosis_recorded"

    diagnosis_id: DiagnosisId
    plant_id: PlantId
    issue_key: IssueKey
    pest_type: PestType | None
    follow_up_due_on: date | None
    follow_up_observation: ObservationKind | None
    risks_noticed: tuple[StandingRiskKind, ...]
    superseded_ids: tuple[DiagnosisId, ...]


class DiagnosisClosedEvent(Event):
    """`diagnosis_closed` (events.md section 2)."""

    event_type: ClassVar[str] = "diagnosis_closed"

    diagnosis_id: DiagnosisId
    plant_id: PlantId


class PlanRecordedEvent(Event):
    """`plan_recorded` (events.md section 2)."""

    event_type: ClassVar[str] = "plan_recorded"

    health_log_id: HealthLogId
    plant_id: PlantId
    plan_kind: PlanKind
    diagnosis_id: DiagnosisId | None
    protocol_id: ProtocolId | None


class ReviewRecordedEvent(Event):
    """`review_recorded` (events.md section 2)."""

    event_type: ClassVar[str] = "review_recorded"

    health_log_id: HealthLogId
    plant_id: PlantId


class PhotoComparedEvent(Event):
    """`photo_compared` (events.md section 2)."""

    event_type: ClassVar[str] = "photo_compared"

    comparison_id: ComparisonId
    plant_id: PlantId
    outcome: ComparisonOutcome


class NoteAddedEvent(Event):
    """`note_added` (events.md section 2)."""

    event_type: ClassVar[str] = "note_added"

    note_id: NoteId
    plant_id: PlantId


class OccurrenceCreatedEvent(Event):
    """`occurrence_created` (events.md section 2)."""

    event_type: ClassVar[str] = "occurrence_created"

    occurrence_id: OccurrenceId
    plant_id: PlantId
    kind: TaskKind
    origin: TaskOrigin
    due_on: date
    latest_on: date


class OccurrenceRedatedEvent(Event):
    """`occurrence_redated` (events.md section 2)."""

    event_type: ClassVar[str] = "occurrence_redated"

    occurrence_id: OccurrenceId
    plant_id: PlantId
    due_on: date
    earliest_on: date
    latest_on: date


class OccurrenceResolvedEvent(Event):
    """`occurrence_resolved` (events.md section 2)."""

    event_type: ClassVar[str] = "occurrence_resolved"

    occurrence_id: OccurrenceId
    plant_id: PlantId
    kind: TaskKind
    origin: TaskOrigin
    state: TaskState  # done, cancelled or superseded
    via: ResolvedVia
    by: MemberId | None  # None when the system resolved it
    response: TaskResponse | None
    record_ref: (
        str | None
    )  # the record written, in the form of Occurrence.resolved_record ("care:<id>", "reading:<id>", "growth:<id>", "attachment:<id>"); None when none
    closed_diagnosis_id: DiagnosisId | None  # symptom_gone: the diagnosis it closed
    closed_symptom_ids: tuple[SymptomId, ...]  # symptom_gone: the symptoms it closed
    resolved_occurrence_ids: tuple[
        OccurrenceId, ...
    ] = ()  # other open occurrences the care entry or reading written resolved (not occurrence_id)
    care_state_revision: int


class BulkCompletedEvent(Event):
    """`bulk_completed` (events.md section 2)."""

    event_type: ClassVar[str] = "bulk_completed"

    batch_id: BatchId
    occurrence_ids: tuple[OccurrenceId, ...]
    entry_ids: tuple[CareEntryId, ...]
    plant_ids: tuple[PlantId, ...]
    member_id: MemberId
    resolved_occurrence_ids: tuple[
        OccurrenceId, ...
    ] = ()  # other open occurrences the care entries resolved (none of occurrence_ids)


class OccurrenceSnoozedEvent(Event):
    """`occurrence_snoozed` (events.md section 2)."""

    event_type: ClassVar[str] = "occurrence_snoozed"

    occurrence_id: OccurrenceId
    plant_id: PlantId
    until: date


class ClaimMadeEvent(Event):
    """`claim_made` (events.md section 2)."""

    event_type: ClassVar[str] = "claim_made"

    occurrence_id: OccurrenceId
    plant_id: PlantId
    member_id: MemberId
    expires_at: AwareDatetime


class ClaimReleasedEvent(Event):
    """`claim_released` (events.md section 2)."""

    event_type: ClassVar[str] = "claim_released"

    occurrence_id: OccurrenceId
    plant_id: PlantId
    member_id: MemberId  # the claimant
    reason: Literal["released", "not_watered"]


class ExpiredClaim(BaseModel):  # frozen; one item of claim_expired
    model_config = ConfigDict(frozen=True)

    occurrence_id: OccurrenceId
    plant_id: PlantId
    member_id: MemberId  # the claimant


class ClaimExpiredEvent(Event):
    """`claim_expired` (events.md section 2)."""

    event_type: ClassVar[str] = "claim_expired"

    expired: tuple[ExpiredClaim, ...]


class DecisionStoredEvent(Event):
    """`decision_stored` (events.md section 2)."""

    event_type: ClassVar[str] = "decision_stored"

    decision_id: DecisionId
    plant_id: PlantId
    local_date: date
    action: DecisionAction
    source: DecisionSource
    due_on: date


class EvaluationCompletedEvent(Event):
    """`evaluation_completed` (events.md section 2)."""

    event_type: ClassVar[str] = "evaluation_completed"

    local_date: date
    plants: int  # active plants covered for that date
    failed: int  # of those, plants with a failure_default decision


class NudgeReleasedEvent(Event):
    """`nudge_released` (events.md section 2)."""

    event_type: ClassVar[str] = "nudge_released"

    nudge_id: NudgeId
    kind: NudgeKind
    local_date: date


class NudgeAcknowledgedEvent(Event):
    """`nudge_acknowledged` (events.md section 2)."""

    event_type: ClassVar[str] = "nudge_acknowledged"

    nudge_id: NudgeId
    member_id: MemberId


class WeatherSyncedEvent(Event):
    """`weather_synced` (events.md section 2)."""

    event_type: ClassVar[str] = "weather_synced"

    location_id: LocationId
    synced_at: AwareDatetime
    forecast_until: AwareDatetime  # hour_end of the newest forecast hour


class ArchiveRevisedEvent(Event):
    """`archive_revised` (events.md section 2)."""

    event_type: ClassVar[str] = "archive_revised"

    location_id: LocationId
    revision: int  # the newest complete UTC year in the archive
    first_year: int
    last_year: int


class HeatingSeasonChangedEvent(Event):
    """`heating_season_changed` (events.md section 2)."""

    event_type: ClassVar[str] = "heating_season_changed"

    on: bool


class LightUpdatedEvent(Event):
    """`light_updated` (events.md section 2)."""

    event_type: ClassVar[str] = "light_updated"

    plant_ids: tuple[PlantId, ...]
    local_date: date


class WeatherAlertEvent(Event):
    """`weather_alert` (events.md section 2)."""

    event_type: ClassVar[str] = "weather_alert"

    plant_id: PlantId
    kind: UrgentAlertKind  # frost, heat or gust
    urgent: bool
    key: str  # OutdoorAlert.key (light-weather.md); one event per key


class RiskOpenedEvent(Event):
    """`risk_opened` (events.md section 2)."""

    event_type: ClassVar[str] = "risk_opened"

    risk_id: RiskId
    plant_id: PlantId
    kind: StandingRiskKind


class RiskClosedEvent(Event):
    """`risk_closed` (events.md section 2)."""

    event_type: ClassVar[str] = "risk_closed"

    risk_id: RiskId
    plant_id: PlantId
    kind: StandingRiskKind
    reason: RiskCloseReason


class CareProtocolStartedEvent(Event):
    """`care_protocol_started` (events.md section 2)."""

    event_type: ClassVar[str] = "care_protocol_started"

    protocol_id: ProtocolId
    plant_id: PlantId
    kind: ProtocolKind
    pest_type: PestType | None  # None except for kind pest


class CareProtocolEndedEvent(Event):
    """`care_protocol_ended` (events.md section 2)."""

    event_type: ClassVar[str] = "care_protocol_ended"

    protocol_id: ProtocolId
    plant_id: PlantId
    kind: ProtocolKind
    state: ProtocolState


class UpgradeSuggestedEvent(Event):
    """`upgrade_suggested` (events.md section 2)."""

    event_type: ClassVar[str] = "upgrade_suggested"

    plant_id: PlantId
    from_status: PlantStatus
    to_status: PlantStatus


class HealthReportBuiltEvent(Event):
    """`health_report_built` (events.md section 2)."""

    event_type: ClassVar[str] = "health_report_built"

    month: str  # "YYYY-MM", household-local


class SpeciesProfileChangedEvent(Event):
    """`species_profile_changed` (events.md section 2)."""

    event_type: ClassVar[str] = "species_profile_changed"

    species_key: SpeciesKey
    version: int
    reason: Literal["generated", "regenerated", "seed_loaded"]


class SpendThresholdCrossedEvent(Event):
    """`spend_threshold_crossed` (events.md section 2)."""

    event_type: ClassVar[str] = "spend_threshold_crossed"

    month: str  # "YYYY-MM", household-local
    threshold_usd: Decimal
    spend_usd: Decimal


class ArtAssetDecidedEvent(Event):
    """`art_asset_decided` (events.md section 2)."""

    event_type: ClassVar[str] = "art_asset_decided"

    key: AssetKey
    version: int
    state: ArtState  # approved or rejected

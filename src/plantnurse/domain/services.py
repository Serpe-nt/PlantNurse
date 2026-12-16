"""Services: users, household, inventory, care, health, notes, tasks, photos, message map (docs/contracts/services.md).

DTOs are frozen pydantic models and protocols are typing.Protocol classes, exactly as the contract writes them. No I/O."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from types import MappingProxyType
from typing import Any, Literal, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict

from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import (
    ActorKind,
    CareKind,
    CareOrigin,
    CheckKind,
    CheckResult,
    ClaimState,
    ComparisonOutcome,
    Compass8,
    DecisionAction,
    DiagnosisAction,
    Drainage,
    EnvironmentKind,
    EvidenceKind,
    FactState,
    FeedStrength,
    GlazingPreset,
    GrowingMedium,
    HealthLogKind,
    HeightPreset,
    HeightSource,
    IssueKey,
    Language,
    LastWateringBand,
    LazyFact,
    NudgeSwitch,
    ObservationKind,
    ObstructionPreset,
    PestType,
    PhotoSize,
    PhotoSource,
    PlanKind,
    PlantStatus,
    PotMaterial,
    PotSize,
    Railing,
    ReadingLevel,
    ReadingMeaning,
    ResolvedVia,
    ReviewTrend,
    Role,
    RoomKind,
    RoomSizePreset,
    SpotDistance,
    SpotSide,
    StandingRiskKind,
    StatusSource,
    SymptomKind,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
    ViewType,
    VoidReason,
    Wall,
    WallReflectance,
    WindowSizePreset,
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
    InviteId,
    LocationId,
    MemberId,
    NoteId,
    OccurrenceId,
    OperationId,
    PlacementId,
    PlantId,
    ProtocolId,
    ReadingId,
    RoomId,
    SpeciesKey,
    SymptomId,
    WindowId,
)
from plantnurse.domain.light_weather import GeocodeCandidate


class Evidence(BaseModel):  # one line of "why", shown beside advice
    model_config = ConfigDict(frozen=True)

    kind: EvidenceKind
    summary: str  # display-ready English built by the engine (engine.md), e.g. "Soil reported wet today at 07:55 by Anna"
    happened_at: AwareDatetime | None
    member_id: MemberId | None
    is_estimate: bool  # True for estimates ("probably dry by Thursday"), False for facts
    record_ref: str | None  # "reading:12", "care:5", ...


class Fine(BaseModel):
    model_config = ConfigDict(frozen=True)

    outcome: Literal["fine"] = "fine"


class AlreadyResolved(BaseModel):
    model_config = ConfigDict(frozen=True)

    outcome: Literal["already_resolved"] = "already_resolved"
    by: MemberId | None  # None when the system resolved it
    at: AwareDatetime
    via: ResolvedVia
    state: TaskState  # done, cancelled or superseded


class AdviceChanged(BaseModel):
    model_config = ConfigDict(frozen=True)

    outcome: Literal["advice_changed"] = "advice_changed"
    current_action: DecisionAction
    evidence: tuple[Evidence, ...]


CompletionCheck = Fine | AlreadyResolved | AdviceChanged


class Member(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: MemberId
    telegram_user_id: int
    display_name: str
    role: Role
    care_messages_on: bool
    urgent_alerts_on: bool
    joined_at: AwareDatetime
    removed_at: AwareDatetime | None
    language: Language = Language.en  # i18n.md section 1


class Invite(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: InviteId
    created_by: MemberId
    created_at: AwareDatetime
    expires_at: AwareDatetime


class NewInvite(BaseModel):
    model_config = ConfigDict(frozen=True)

    invite_id: InviteId
    code: str  # 32 characters, base64url of 24 random bytes; shown once, stored only as its SHA-256
    expires_at: AwareDatetime


class Users(Protocol):
    async def resolve(self, telegram_user_id: int) -> Actor: ...
    async def member(self, member_id: MemberId) -> Member: ...
    async def member_by_telegram_id(self, telegram_user_id: int) -> Member | None: ...
    async def members(self, *, include_removed: bool = False) -> tuple[Member, ...]: ...
    async def admin(self) -> Member: ...
    async def ensure_admin(self, telegram_user_id: int) -> Member: ...
    async def touch_profile(self, telegram_user_id: int, display_name: str) -> None: ...
    async def set_language(self, actor: Actor, language: Language) -> Member: ...
    async def create_invite(self, actor: Actor) -> NewInvite: ...
    async def pending_invites(self, actor: Actor) -> tuple[Invite, ...]: ...
    async def revoke_invite(self, actor: Actor, invite_id: InviteId) -> None: ...
    async def redeem_invite(
        self, code: str, telegram_user_id: int, display_name: str
    ) -> Member: ...
    async def remove_member(
        self, actor: Actor, member_id: MemberId, *, purge_conversations: bool
    ) -> None: ...
    async def request_conversation_purge(self, actor: Actor, member_id: MemberId) -> None: ...
    async def set_switches(
        self,
        actor: Actor,
        member_id: MemberId,
        *,
        care_messages: bool | None = None,
        urgent_alerts: bool | None = None,
    ) -> Member: ...
    async def recipients(self, switch: NudgeSwitch) -> tuple[Member, ...]: ...
    async def is_eligible(self, member_id: MemberId, switch: NudgeSwitch) -> bool: ...


class Location(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: LocationId
    city: str
    region: str | None
    country: str | None
    latitude: float
    longitude: float
    elevation_m: float
    time_zone: str


class HouseholdSettings(BaseModel):
    model_config = ConfigDict(frozen=True)

    care_round_time: time
    evening_reminder_time: time
    quiet_hours_start: time
    quiet_hours_end: time
    routine_cutoff_time: time
    evaluation_time: time
    preferred_care_days: tuple[int, ...]  # ISO weekdays 1-7, ascending, may be empty
    quiet_week_note_on: bool
    plantnet_on: bool
    art_on: bool
    spend_soft_threshold_usd: Decimal | None  # None: no notice
    revision: int


class SettingsUpdate(BaseModel):  # only fields present in model_fields_set are applied
    model_config = ConfigDict(frozen=True)

    care_round_time: time | None = None
    evening_reminder_time: time | None = None
    quiet_hours_start: time | None = None
    quiet_hours_end: time | None = None
    routine_cutoff_time: time | None = None
    evaluation_time: time | None = None
    preferred_care_days: tuple[int, ...] | None = None
    quiet_week_note_on: bool | None = None
    plantnet_on: bool | None = None
    art_on: bool | None = None
    spend_soft_threshold_usd: Decimal | None = None  # set explicitly to None to clear


class SetupStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    has_location: bool
    has_room: bool
    has_plant: bool
    member_count: int
    pending_invites: int


class Household(Protocol):
    async def settings(self) -> HouseholdSettings: ...
    async def update_settings(self, actor: Actor, update: SettingsUpdate) -> HouseholdSettings: ...
    async def location(self) -> Location | None: ...
    async def set_location(self, actor: Actor, candidate: GeocodeCandidate) -> Location: ...
    async def clear_location(self, actor: Actor) -> None: ...
    async def time_zone(self) -> str: ...
    async def setup_status(self) -> SetupStatus: ...


class ObstructionProfile(BaseModel):
    model_config = ConfigDict(frozen=True)

    elevations_deg: tuple[float, ...]  # exactly 24 sectors, domain.md §5


class Overhang(BaseModel):
    model_config = ConfigDict(frozen=True)

    depth_m: float
    height_m: float  # height of its edge above the floor


class WindowSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    wall: Wall
    offset_m: float
    width_m: float
    height_m: float
    sill_m: float
    reveal_depth_m: float = 0.2
    glazing: GlazingPreset = GlazingPreset.double
    glazed_fraction: float = 0.75
    opens_for_airing: bool = False
    obstruction: ObstructionProfile = ObstructionProfile(elevations_deg=(0.0,) * 24)  # open sky
    overhang: Overhang | None = None


class WindowInput(WindowSpec):
    id: WindowId | None = None  # None: a new window


class Window(WindowSpec):
    id: WindowId
    room_id: RoomId


class OutdoorSetup(BaseModel):
    model_config = ConfigDict(frozen=True)

    slab_above: bool
    slab_height_m: float = 2.5
    slab_depth_m: float = 1.5
    railing: Railing
    railing_height_m: float = 1.0
    railing_distance_m: float = 1.5


class RoomGeometry(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    kind: RoomKind
    width_m: float
    depth_m: float
    height_m: float
    rotation_deg: float
    wall_reflectance: WallReflectance = WallReflectance.light
    outdoor: OutdoorSetup | None = None  # required for outdoor rooms, None for indoor
    windows: tuple[WindowInput, ...] = ()  # indoor only; windows absent from the tuple are removed


class Room(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: RoomId
    name: str
    kind: RoomKind
    width_m: float
    depth_m: float
    height_m: float
    rotation_deg: float
    wall_reflectance: WallReflectance
    outdoor: OutdoorSetup | None
    windows: tuple[Window, ...]
    revision: int


class Placement(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: PlacementId
    plant_id: PlantId
    room_id: RoomId
    x_m: float | None
    y_m: float | None
    canopy_height_m: float
    height_preset: HeightPreset
    height_source: HeightSource
    canopy_width_m: float | None
    window_id: WindowId | None
    spot_distance: SpotDistance | None
    spot_side: SpotSide | None
    effective_from: AwareDatetime
    recorded_at: AwareDatetime


class PlacementInput(BaseModel):
    model_config = ConfigDict(frozen=True)

    room_id: RoomId
    x_m: float | None
    y_m: float | None
    height_preset: HeightPreset | None = None  # None keeps height, preset and height_source
    canopy_height_m: float | None = None  # required when height_preset is exact
    canopy_width_m: float | None = None
    effective_from: AwareDatetime | None = (
        None  # default now; never earlier than the current placement
    )


class Plant(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: PlantId
    nickname: str
    species_key: SpeciesKey | None
    species_name: str | None
    species_confidence: float | None
    species_confirmed: bool
    medium: GrowingMedium
    pot_size: PotSize
    pot_diameter_cm: float | None
    pot_height_cm: float | None  # null: as deep as it is wide
    pot_material: PotMaterial
    drainage: Drainage
    saucer: bool | None
    plant_height_cm: float | None  # the plant's own height, pot excluded
    near_radiator: bool
    outdoor: bool
    rain_exposed: bool
    status: PlantStatus
    new_to_home_on: date | None
    added_by: MemberId
    added_at: AwareDatetime
    archived_at: AwareDatetime | None
    revision: int
    care_state_revision: int
    placement: Placement | None  # the current one


class NewPlant(BaseModel):
    model_config = ConfigDict(frozen=True)

    room_id: RoomId
    nickname: str | None = None  # default: species common name, else "Plant <n>"
    species_key: SpeciesKey | None = None
    species_name: str | None = None
    species_confidence: float | None = None
    medium: GrowingMedium = GrowingMedium.unknown
    pot_size: PotSize = PotSize.unknown
    pot_diameter_cm: float | None = None
    pot_height_cm: float | None = None
    pot_material: PotMaterial = PotMaterial.unknown
    drainage: Drainage = Drainage.unknown
    rain_exposed: bool = False
    near_radiator: bool = False
    new_to_home_on: date | None = None


class PlantFactsUpdate(
    BaseModel
):  # only fields in model_fields_set are applied; None clears a nullable field
    model_config = ConfigDict(frozen=True)

    nickname: str | None = None
    medium: GrowingMedium | None = None
    pot_size: PotSize | None = None
    pot_diameter_cm: float | None = None
    pot_height_cm: float | None = None
    pot_material: PotMaterial | None = None
    drainage: Drainage | None = None
    saucer: bool | None = None
    plant_height_cm: float | None = None
    near_radiator: bool | None = None
    rain_exposed: bool | None = None
    new_to_home_on: date | None = None


class PlantDefaults(BaseModel):  # "Same as the last plant"
    model_config = ConfigDict(frozen=True)

    room_id: RoomId
    medium: GrowingMedium
    pot_size: PotSize
    pot_diameter_cm: float | None
    pot_height_cm: float | None
    pot_material: PotMaterial
    drainage: Drainage


class WindowDistance(BaseModel):
    model_config = ConfigDict(frozen=True)

    window_id: WindowId
    room_id: RoomId
    distance_m: float  # canopy centre to the nearest point of the opening, horizontal
    opens_for_airing: bool


class Inventory(Protocol):
    async def rooms(self) -> tuple[Room, ...]: ...
    async def room(self, room_id: RoomId) -> Room: ...
    async def create_room(self, actor: Actor, geometry: RoomGeometry) -> Room: ...
    async def quick_room(
        self,
        actor: Actor,
        name: str,
        facing: Compass8,
        *,
        size: RoomSizePreset = RoomSizePreset.medium,
        window: WindowSizePreset,
        obstruction: ObstructionPreset,
    ) -> Room: ...
    async def quick_outdoor(
        self, actor: Actor, name: str, facing: Compass8, slab_above: bool, railing: Railing
    ) -> Room: ...
    async def save_room(
        self, actor: Actor, room_id: RoomId, expected_revision: int, geometry: RoomGeometry
    ) -> Room: ...
    async def plants(
        self, *, room_id: RoomId | None = None, include_archived: bool = False
    ) -> tuple[Plant, ...]: ...
    async def plant(self, plant_id: PlantId) -> Plant: ...
    async def plants_in_room(self, room_id: RoomId) -> tuple[Plant, ...]: ...
    async def create_plant(self, actor: Actor, new: NewPlant) -> Plant: ...
    async def last_plant_defaults(self, member_id: MemberId) -> PlantDefaults | None: ...
    async def update_facts(
        self,
        actor: Actor,
        plant_id: PlantId,
        update: PlantFactsUpdate,
        *,
        occurrence_id: OccurrenceId | None = None,
    ) -> Plant: ...
    async def set_species(
        self,
        actor: Actor,
        plant_id: PlantId,
        species_key: SpeciesKey | None,
        species_name: str | None,
        confidence: float | None,
        *,
        confirmed: bool = False,
    ) -> Plant: ...
    async def set_spot(
        self,
        actor: Actor,
        plant_id: PlantId,
        window_id: WindowId | None,
        distance: SpotDistance,
        side: SpotSide,
        *,
        occurrence_id: OccurrenceId | None = None,
    ) -> Placement: ...
    async def set_height(
        self,
        actor: Actor,
        plant_id: PlantId,
        preset: HeightPreset,
        exact_m: float | None = None,
        *,
        canopy_width_m: float | None = None,
        occurrence_id: OccurrenceId | None = None,
    ) -> Placement: ...
    async def place(
        self, actor: Actor, plant_id: PlantId, placement: PlacementInput
    ) -> Placement: ...
    async def placement_at(self, plant_id: PlantId, at: datetime) -> Placement | None: ...
    async def placements(
        self, plant_id: PlantId, *, since: datetime | None = None
    ) -> tuple[Placement, ...]: ...
    async def room_placements(
        self, room_id: RoomId, *, since: datetime | None = None
    ) -> tuple[Placement, ...]: ...
    async def neighbours(self, plant_id: PlantId, radius_m: float) -> tuple[PlantId, ...]: ...
    async def nearest_windows(self, plant_id: PlantId) -> tuple[WindowDistance, ...]: ...
    async def archive(self, actor: Actor, plant_id: PlantId) -> Plant: ...
    async def restore(self, actor: Actor, plant_id: PlantId) -> Plant: ...
    async def purge(self, actor: Actor, plant_id: PlantId) -> None: ...
    async def fact_states(self, plant_id: PlantId) -> Mapping[LazyFact, FactState]: ...
    async def next_missing_fact(self, plant_id: PlantId) -> LazyFact | None: ...
    async def set_fact_state(
        self,
        actor: Actor,
        plant_id: PlantId,
        fact: LazyFact,
        state: FactState,
        *,
        occurrence_id: OccurrenceId | None = None,
    ) -> None: ...
    async def missing_fact_count(self) -> int: ...
    async def can_edit_facts(self, actor: Actor, plant_id: PlantId) -> bool: ...


class Attachment(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: AttachmentId
    plant_id: PlantId | None  # None: an intake upload not yet linked to a plant
    blob_hash: str
    attached_at: AwareDatetime
    source: PhotoSource
    album_id: str | None
    view_type: ViewType
    uploader_id: MemberId


class StoredImage(BaseModel):
    model_config = ConfigDict(frozen=True)

    attachment_id: AttachmentId
    size: PhotoSize
    data: bytes
    media_type: str  # "image/jpeg" or "image/png"
    sha256: str
    width: int
    height: int


class StoreReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    referenced: int
    missing: tuple[str, ...]  # hashes whose original file is absent
    mismatched: tuple[str, ...]  # hashes whose file content does not match


class Photos(Protocol):
    async def add(
        self,
        actor: Actor,
        plant_id: PlantId | None,
        data: bytes,
        *,
        source: PhotoSource,
        operation_id: OperationId,
        album_id: str | None = None,
        view_type: ViewType = ViewType.unknown,
    ) -> Attachment: ...
    async def link(
        self, actor: Actor, attachment_ids: tuple[AttachmentId, ...], plant_id: PlantId
    ) -> tuple[Attachment, ...]: ...
    async def set_view_type(
        self, actor: Actor, attachment_id: AttachmentId, view_type: ViewType
    ) -> Attachment: ...
    async def attachment(self, attachment_id: AttachmentId) -> Attachment: ...
    async def attachments(
        self, plant_id: PlantId, *, limit: int = 50, before: datetime | None = None
    ) -> tuple[Attachment, ...]: ...
    async def stored(self, attachment_id: AttachmentId, size: PhotoSize) -> StoredImage: ...
    async def delete(self, actor: Actor, attachment_id: AttachmentId) -> None: ...
    async def can_delete(self, actor: Actor, attachment_id: AttachmentId) -> bool: ...
    async def verify_store(self) -> StoreReport: ...


class MessageMap(Protocol):
    async def record(self, chat_id: int, message_id: int, plant_id: PlantId) -> None: ...
    async def lookup(self, chat_id: int, message_id: int) -> PlantId | None: ...


class CareInput(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: CareKind
    happened_at: AwareDatetime | None = None
    member_id: MemberId | None = None  # who acted; default the actor's member
    amount_ml: int | None = None
    strength: FeedStrength | None = None  # feed only
    check_result: CheckResult | None = None  # pest_check only
    approximate: bool = False


class CareEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: CareEntryId
    plant_id: PlantId
    kind: CareKind
    happened_at: AwareDatetime
    recorded_at: AwareDatetime
    approximate: bool
    origin: CareOrigin
    member_id: MemberId
    recorded_by: MemberId
    occurrence_id: OccurrenceId | None
    batch_id: BatchId | None
    amount_ml: int | None
    strength: FeedStrength | None
    check_result: CheckResult | None
    voided_at: AwareDatetime | None
    voided_by: MemberId | None
    void_reason: VoidReason | None


class CareLogged(BaseModel):
    model_config = ConfigDict(frozen=True)

    entry: CareEntry
    resolved_occurrence_ids: tuple[OccurrenceId, ...]
    care_state_revision: int


class ReadingInput(BaseModel):
    model_config = ConfigDict(frozen=True)

    check_kind: CheckKind
    level: ReadingLevel | None = None  # exactly one of level and meter_value
    meter_value: float | None = None  # 1-10 meter; soil check kinds only
    happened_at: AwareDatetime | None = None
    member_id: MemberId | None = None


class Reading(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: ReadingId
    plant_id: PlantId
    check_kind: CheckKind
    level: ReadingLevel
    meaning: ReadingMeaning
    meter_value: float | None
    happened_at: AwareDatetime
    recorded_at: AwareDatetime
    member_id: MemberId
    recorded_by: MemberId
    occurrence_id: OccurrenceId | None
    voided_at: AwareDatetime | None
    voided_by: MemberId | None
    void_reason: VoidReason | None

    @property
    def ready(self) -> bool:  # meaning == ready
        return self.meaning is ReadingMeaning.ready


class ReadingRecorded(BaseModel):
    model_config = ConfigDict(frozen=True)

    reading: Reading
    opened_watering_id: OccurrenceId | None  # the must-do watering a ready reading opened
    resolved_occurrence_ids: tuple[OccurrenceId, ...]
    released_claim_ids: tuple[OccurrenceId, ...]
    care_state_revision: int


class UndoTarget(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal["care", "reading", "growth", "batch"]
    id: int | None = None  # care, reading, growth
    batch_id: BatchId | None = None  # batch


class UndoResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    undone: bool  # False: it was already voided (a second undo does nothing)
    plant_ids: tuple[
        PlantId, ...
    ]  # every plant the target's records belong to, ascending (a batch can span plants); filled also when undone is False
    reopened_occurrence_ids: tuple[OccurrenceId, ...]
    cancelled_occurrence_ids: tuple[OccurrenceId, ...]
    care_state_revision: int


class CareCycle(BaseModel):
    model_config = ConfigDict(frozen=True)

    started_by: CareEntry | None  # the cycle-starting watering, None: no cycle yet
    current_reading: Reading | None
    readings: tuple[Reading, ...]  # non-voided readings in the cycle, by happened_at


class CycleHistory(BaseModel):  # for the estimator's learned factor
    model_config = ConfigDict(frozen=True)

    watering: CareEntry
    next_watering: CareEntry | None
    readings: tuple[Reading, ...]


class EnvironmentEvent(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: EnvironmentEventId
    plant_id: PlantId
    kind: EnvironmentKind
    amount_mm: float | None
    period_start: AwareDatetime
    period_end: AwareDatetime
    happened_at: AwareDatetime
    recorded_at: AwareDatetime


class Care(Protocol):
    async def log_care(
        self,
        actor: Actor,
        plant_id: PlantId,
        care: CareInput,
        *,
        occurrence_id: OccurrenceId | None = None,
        operation_id: OperationId | None = None,
    ) -> CareLogged: ...
    async def log_intake_watering(
        self,
        actor: Actor,
        plant_id: PlantId,
        band: LastWateringBand,
        *,
        occurrence_id: OccurrenceId | None = None,
    ) -> CareEntry | None: ...
    async def record_reading(
        self,
        actor: Actor,
        plant_id: PlantId,
        reading: ReadingInput,
        *,
        occurrence_id: OccurrenceId | None = None,
        operation_id: OperationId | None = None,
    ) -> ReadingRecorded: ...
    async def undo(self, actor: Actor, target: UndoTarget) -> UndoResult: ...
    async def void(self, actor: Actor, target: UndoTarget) -> UndoResult: ...
    async def can_undo(self, actor: Actor, target: UndoTarget) -> bool: ...
    async def entries(
        self,
        plant_id: PlantId,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int | None = None,
        include_voided: bool = False,
    ) -> tuple[CareEntry, ...]: ...
    async def readings(
        self,
        plant_id: PlantId,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int | None = None,
        include_voided: bool = False,
    ) -> tuple[Reading, ...]: ...
    async def care_cycle(self, plant_id: PlantId) -> CareCycle: ...
    async def cycles(self, plant_id: PlantId, *, limit: int = 6) -> tuple[CycleHistory, ...]: ...
    async def last_watering(
        self, plant_id: PlantId, *, include_intake: bool = False
    ) -> CareEntry | None: ...
    async def record_environment_event(
        self,
        actor: Actor,
        plant_id: PlantId,
        kind: EnvironmentKind,
        *,
        amount_mm: float | None,
        period_start: datetime,
        period_end: datetime,
        dedupe_key: str,
    ) -> EnvironmentEvent | None: ...
    async def environment_events(
        self, plant_id: PlantId, *, since: datetime | None = None
    ) -> tuple[EnvironmentEvent, ...]: ...


class HealthLogEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: HealthLogId
    plant_id: PlantId
    kind: HealthLogKind
    old_status: PlantStatus | None
    new_status: PlantStatus | None
    source: StatusSource | None
    reason: str | None
    plan_kind: PlanKind | None
    payload: Mapping[str, Any] | None  # StagedPlan, SecondOpinion or WeeklyReview as JSON
    diagnosis_id: DiagnosisId | None
    protocol_id: ProtocolId | None
    actor_kind: ActorKind
    member_id: MemberId | None
    happened_at: AwareDatetime
    recorded_at: AwareDatetime


class Symptom(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: SymptomId
    plant_id: PlantId
    kind: SymptomKind
    note: str | None
    observed_at: AwareDatetime
    recorded_at: AwareDatetime
    member_id: MemberId
    closed_at: AwareDatetime | None
    closed_by: MemberId | None


class GrowthEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: GrowthEntryId
    plant_id: PlantId
    note: str | None
    happened_at: AwareDatetime
    recorded_at: AwareDatetime
    member_id: MemberId
    occurrence_id: OccurrenceId | None
    voided_at: AwareDatetime | None


class DiagnosisCause(BaseModel):
    model_config = ConfigDict(frozen=True)

    issue: IssueKey
    label: str
    evidence: str


class DiagnosisActionItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    action: DiagnosisAction
    wording: str


class FollowUpSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    due_in_days: int
    observation: ObservationKind
    what_to_look_for: str


class PlanStage(BaseModel):
    model_config = ConfigDict(frozen=True)

    day_offset: int
    action: DiagnosisAction
    wording: str
    observation: ObservationKind | None = None


class StagedPlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    stages: tuple[PlanStage, ...]
    standing_instructions: str


class DiagnosisContent(BaseModel):
    model_config = ConfigDict(frozen=True)

    summary: str
    causes: tuple[DiagnosisCause, ...]  # ranked, most likely first
    actions: tuple[DiagnosisActionItem, ...]
    do_not: tuple[str, ...]
    issue_key: IssueKey
    pest_type: PestType | None
    risks_noticed: tuple[StandingRiskKind, ...]
    suggested_status: PlantStatus | None
    follow_up: FollowUpSpec | None
    staged_plan: StagedPlan | None
    nutrient_deficiency: bool = False
    roots_sound: bool | None = None  # None: not known


class Diagnosis(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: DiagnosisId
    plant_id: PlantId
    analysis_id: AnalysisId | None
    content: DiagnosisContent
    follow_up_due_on: date | None
    recorded_at: AwareDatetime
    superseded_by: DiagnosisId | None
    closed_at: AwareDatetime | None


class SecondOpinion(BaseModel):
    model_config = ConfigDict(frozen=True)

    diagnosis_holds: bool
    revised_cause: DiagnosisCause | None
    revised_plan: StagedPlan | None
    notes: str


class WeeklyReview(BaseModel):
    model_config = ConfigDict(frozen=True)

    trend: ReviewTrend
    working: str
    change: str
    status_suggestion: PlantStatus | None


class PhotoComparisonRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: ComparisonId
    plant_id: PlantId
    earlier_attachment_id: AttachmentId
    later_attachment_id: AttachmentId
    outcome: ComparisonOutcome
    evidence: str
    recorded_at: AwareDatetime


class Health(Protocol):
    async def set_status(
        self,
        actor: Actor,
        plant_id: PlantId,
        status: PlantStatus,
        *,
        reason: str,
        source: StatusSource,
    ) -> Plant: ...
    async def status_history(
        self, plant_id: PlantId, *, since: datetime | None = None
    ) -> tuple[HealthLogEntry, ...]: ...
    async def last_improvement(self, plant_id: PlantId) -> datetime | None: ...
    async def record_symptom(
        self,
        actor: Actor,
        plant_id: PlantId,
        kind: SymptomKind,
        *,
        note: str | None = None,
        observed_at: datetime | None = None,
    ) -> Symptom: ...
    async def close_symptom(
        self,
        actor: Actor,
        symptom_id: SymptomId,
        *,
        closed_at: datetime | None = None,
        occurrence_id: OccurrenceId | None = None,
    ) -> Symptom: ...
    async def open_symptoms(self, plant_id: PlantId) -> tuple[Symptom, ...]: ...
    async def symptoms(
        self, plant_id: PlantId, *, since: datetime | None = None, include_closed: bool = False
    ) -> tuple[Symptom, ...]: ...
    async def record_growth(
        self,
        actor: Actor,
        plant_id: PlantId,
        *,
        note: str | None = None,
        happened_at: datetime | None = None,
        occurrence_id: OccurrenceId | None = None,
        operation_id: OperationId | None = None,
    ) -> GrowthEntry: ...
    async def growth(
        self, plant_id: PlantId, *, since: datetime | None = None
    ) -> tuple[GrowthEntry, ...]: ...
    async def record_diagnosis(
        self,
        actor: Actor,
        plant_id: PlantId,
        content: DiagnosisContent,
        *,
        analysis_id: AnalysisId | None,
    ) -> Diagnosis: ...
    async def open_diagnosis(self, plant_id: PlantId) -> Diagnosis | None: ...
    async def diagnoses(self, plant_id: PlantId) -> tuple[Diagnosis, ...]: ...
    async def close_diagnosis(self, actor: Actor, diagnosis_id: DiagnosisId) -> None: ...
    async def record_plan(
        self,
        actor: Actor,
        plant_id: PlantId,
        kind: PlanKind,
        plan: StagedPlan | SecondOpinion,
        *,
        diagnosis_id: DiagnosisId | None = None,
        protocol_id: ProtocolId | None = None,
    ) -> HealthLogEntry: ...
    async def latest_plan(
        self, plant_id: PlantId, kind: PlanKind | None = None
    ) -> HealthLogEntry | None: ...
    async def plans(
        self,
        plant_id: PlantId,
        *,
        since: datetime | None = None,
        kinds: tuple[PlanKind, ...] | None = None,
    ) -> tuple[HealthLogEntry, ...]: ...
    async def record_review(
        self, actor: Actor, plant_id: PlantId, review: WeeklyReview
    ) -> HealthLogEntry: ...
    async def latest_review(self, plant_id: PlantId) -> HealthLogEntry | None: ...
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
    ) -> PhotoComparisonRecord: ...
    async def photo_comparisons(self, plant_id: PlantId) -> tuple[PhotoComparisonRecord, ...]: ...


class Note(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: NoteId
    plant_id: PlantId
    text: str
    source: Literal["chat", "card"]
    member_id: MemberId
    created_at: AwareDatetime


class Notes(Protocol):
    async def add(
        self, actor: Actor, plant_id: PlantId, text: str, *, source: Literal["chat", "card"]
    ) -> Note: ...
    async def list(
        self, plant_id: PlantId, *, since: datetime | None = None
    ) -> tuple[Note, ...]: ...


class Claim(BaseModel):
    model_config = ConfigDict(frozen=True)

    member_id: MemberId
    claimed_at: AwareDatetime
    expires_at: AwareDatetime
    state: ClaimState


class Occurrence(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: OccurrenceId
    plant_id: PlantId
    kind: TaskKind
    origin: TaskOrigin
    state: TaskState
    due_on: date
    earliest_on: date  # the effective window (a snooze moves it)
    latest_on: date
    original_latest_on: date  # escalation counts from here
    snoozed_until: date | None
    source_ref: str | None
    observation: ObservationKind | None
    payload: Mapping[str, Any] | None
    issue_key: IssueKey | None
    predecessor_id: OccurrenceId | None
    created_at: AwareDatetime
    resolved_at: AwareDatetime | None
    resolved_by: MemberId | None
    resolved_via: ResolvedVia | None
    response: TaskResponse | None
    resolved_record: str | None
    cancelled_by: (
        MemberId | None
    )  # state cancelled: the member who cancelled it; None when the system cancelled it (and on every occurrence not cancelled)
    cancel_reason: str | None  # state cancelled: the reason given to cancel
    batch_id: BatchId | None
    claim: Claim | None

    def is_must_do(self, today: date) -> bool:
        """Open or snoozed and today >= latest_on (care-rules.md section 7)."""
        return self.state in (TaskState.open, TaskState.snoozed) and today >= self.latest_on

    def on_today_list(self, today: date) -> bool:
        """False for an early decision item (before its due day): care messages only (care-rules.md 7.2)."""
        return self.origin is not TaskOrigin.decision or today >= self.due_on

    def includes(self, day: date) -> bool:
        """The effective window holds the day: earliest_on <= day <= latest_on."""
        return self.earliest_on <= day <= self.latest_on


class NewOccurrence(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    kind: TaskKind
    origin: TaskOrigin
    due_on: date
    earliest_on: date
    latest_on: date
    idempotency_key: str
    source_ref: str | None = None
    observation: ObservationKind | None = None
    payload: Mapping[str, Any] | None = None
    issue_key: IssueKey | None = None
    predecessor_id: OccurrenceId | None = None


class CompletionInput(BaseModel):
    model_config = ConfigDict(frozen=True)

    response: TaskResponse
    check_kind: CheckKind | None = None  # response "reading": required
    level: ReadingLevel | None = None  # response "reading"
    meter_value: float | None = None
    observation: ObservationKind | None = None  # response "observed"
    attachment_id: AttachmentId | None = None  # response "photo_sent"
    amount_ml: int | None = None
    strength: FeedStrength | None = None  # feed: None means by the feed advice (Tasks rule 4)
    happened_at: AwareDatetime | None = None


class Completed(BaseModel):
    model_config = ConfigDict(frozen=True)

    outcome: Literal["completed"] = "completed"
    occurrence: Occurrence
    record_ref: str | None  # "care:<id>", "reading:<id>", ...; None for not_now / acknowledged
    care_state_revision: int


CompletionResult = Completed | AlreadyResolved | AdviceChanged


class BulkSkip(BaseModel):
    model_config = ConfigDict(frozen=True)

    occurrence_id: OccurrenceId
    reason: Literal["not_watering", "already_resolved", "advice_changed", "not_found"]


class BulkResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    batch_id: BatchId | None  # None when nothing was completed
    completed: tuple[Completed, ...]
    skipped: tuple[BulkSkip, ...]


class Tasks(Protocol):
    async def create(self, actor: Actor, new: NewOccurrence) -> Occurrence: ...
    async def redate(
        self,
        actor: Actor,
        occurrence_id: OccurrenceId,
        *,
        due_on: date,
        earliest_on: date,
        latest_on: date,
        reset_original: bool = False,
    ) -> Occurrence: ...
    async def supersede(
        self, actor: Actor, occurrence_id: OccurrenceId, *, by: OccurrenceId | None = None
    ) -> Occurrence: ...
    async def cancel(
        self, actor: Actor, occurrence_id: OccurrenceId, *, reason: str
    ) -> Occurrence: ...
    async def get(self, occurrence_id: OccurrenceId) -> Occurrence: ...
    async def open_for_plant(self, plant_id: PlantId) -> tuple[Occurrence, ...]: ...
    async def open_all(self) -> tuple[Occurrence, ...]: ...
    async def due_on(
        self, day: date, *, include_overdue: bool = True
    ) -> tuple[Occurrence, ...]: ...
    async def resolved_between(self, start: date, end: date) -> tuple[Occurrence, ...]: ...
    async def with_latest_between(self, start: date, end: date) -> tuple[Occurrence, ...]: ...
    async def batch(self, batch_id: BatchId) -> tuple[Occurrence, ...]: ...
    async def complete(
        self,
        actor: Actor,
        occurrence_id: OccurrenceId,
        seen_care_revision: int,
        response: CompletionInput,
        *,
        operation_id: OperationId,
        override_stale: bool = False,
    ) -> CompletionResult: ...
    async def complete_bulk(
        self, actor: Actor, occurrence_ids: tuple[OccurrenceId, ...], *, operation_id: OperationId
    ) -> BulkResult: ...
    async def snooze(
        self, actor: Actor, occurrence_id: OccurrenceId, until: date
    ) -> Occurrence: ...
    async def claim(self, actor: Actor, occurrence_id: OccurrenceId) -> Occurrence: ...
    async def release_claim(self, actor: Actor, occurrence_id: OccurrenceId) -> Occurrence: ...
    async def answer_claim(
        self,
        actor: Actor,
        occurrence_id: OccurrenceId,
        *,
        watered: bool,
        happened_at: datetime | None = None,
    ) -> CompletionResult: ...
    async def expire_claims(self, now: datetime) -> tuple[OccurrenceId, ...]: ...


@dataclass(frozen=True)
class ServicesBundle:
    users: Users
    household: Household
    inventory: Inventory
    care: Care
    health: Health
    notes: Notes
    tasks: Tasks
    photos: Photos
    message_map: MessageMap


# care-rules.md section 8: the responses each task kind accepts, in table order.
_W, _R, _D, _N = TaskResponse.watered, TaskResponse.reading, TaskResponse.done, TaskResponse.not_now
_NF, _FS = TaskResponse.nothing_found, TaskResponse.found_something
TASK_RESPONSES: Mapping[TaskKind, tuple[TaskResponse, ...]] = MappingProxyType(
    {
        TaskKind.water: (_W, _R),
        TaskKind.refill: (_W, _R),
        TaskKind.water_change: (_D,),
        TaskKind.flush: (_D,),
        TaskKind.check: (_R,),
        TaskKind.reservoir_check: (_R,),
        TaskKind.rotate: (_D,),
        TaskKind.clean_leaves: (_D,),
        TaskKind.mist: (_D,),
        TaskKind.humidity_care: (_D,),
        TaskKind.isolate: (_D,),
        TaskKind.set_traps: (_D,),
        TaskKind.feed: (_D,),
        TaskKind.pest_check: (_NF, _FS),
        TaskKind.pest_inspection: (_NF, _FS),
        TaskKind.repot_check: (_NF, _FS),
        TaskKind.pest_treatment: (_D,),
        TaskKind.follow_up: (TaskResponse.observed,),
        TaskKind.rescue_checkpoint: (TaskResponse.observed,),
        TaskKind.photo_request: (TaskResponse.photo_sent, _N),
        TaskKind.intake_question: (_N,),
        TaskKind.risk_fix: (_D, _N),
        TaskKind.seasonal_advice: (_D, _N),
    }
)

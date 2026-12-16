"""Tables owned by services (domain.md section 7). Only the services package touches them with SQL."""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Any

from sqlalchemy import CheckConstraint, Index, text
from sqlalchemy.orm import Mapped, mapped_column

from plantnurse.db.models.base import (
    CASCADE,
    SET_NULL,
    SQL_FALSE,
    SQL_ONE,
    SQL_TRUE,
    SQL_ZERO,
    Base,
    fk,
)
from plantnurse.db.types import EnumText, JsonText
from plantnurse.domain import enums as e

# -- members, invites, household -----------------------------------------------------------------


class UserRow(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_user_id: Mapped[int] = mapped_column(unique=True)
    display_name: Mapped[str]
    role: Mapped[e.Role] = mapped_column(EnumText(e.Role))
    language: Mapped[e.Language] = mapped_column(EnumText(e.Language), server_default="en")
    care_messages_on: Mapped[bool] = mapped_column(server_default=SQL_TRUE)
    urgent_alerts_on: Mapped[bool] = mapped_column(server_default=SQL_TRUE)
    joined_at: Mapped[datetime]
    removed_at: Mapped[datetime | None]
    removed_by: Mapped[int | None] = fk("users.id")


class InviteRow(Base):
    __tablename__ = "invites"

    id: Mapped[int] = mapped_column(primary_key=True)
    code_hash: Mapped[str] = mapped_column(unique=True)  # SHA-256 hex of the code
    created_by: Mapped[int] = fk("users.id")
    created_at: Mapped[datetime]
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    used_by: Mapped[int | None] = fk("users.id")
    revoked_at: Mapped[datetime | None]
    revoked_by: Mapped[int | None] = fk("users.id")


class LocationRow(Base):
    __tablename__ = "locations"

    id: Mapped[int] = mapped_column(primary_key=True)
    city: Mapped[str]
    region: Mapped[str | None]
    country: Mapped[str | None]
    latitude: Mapped[float]  # rounded to 0.01 degrees: city level only
    longitude: Mapped[float]
    elevation_m: Mapped[float]
    time_zone: Mapped[str]  # IANA
    created_at: Mapped[datetime]


class HouseholdRow(Base):
    __tablename__ = "household"
    __table_args__ = (CheckConstraint("id = 1", name="single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True)  # exactly one row, id 1
    care_round_time: Mapped[time]
    evening_reminder_time: Mapped[time]
    quiet_hours_start: Mapped[time]
    quiet_hours_end: Mapped[time]
    routine_cutoff_time: Mapped[time]
    evaluation_time: Mapped[time]
    preferred_care_days: Mapped[Any] = mapped_column(JsonText)  # ISO weekdays 1-7, ascending
    quiet_week_note_on: Mapped[bool]
    plantnet_on: Mapped[bool]
    art_on: Mapped[bool]
    spend_soft_threshold_usd: Mapped[str | None]  # decimal string
    location_id: Mapped[int | None] = fk("locations.id", SET_NULL)
    revision: Mapped[int] = mapped_column(server_default=SQL_ONE)
    updated_at: Mapped[datetime]


# -- rooms, windows, plants, placements ----------------------------------------------------------


class RoomRow(Base):
    __tablename__ = "rooms"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    kind: Mapped[e.RoomKind] = mapped_column(EnumText(e.RoomKind))
    width_m: Mapped[float]
    depth_m: Mapped[float]
    height_m: Mapped[float]
    rotation_deg: Mapped[float]  # 0 <= r < 360: the azimuth of the room's +y axis
    wall_reflectance: Mapped[e.WallReflectance] = mapped_column(EnumText(e.WallReflectance))
    # The six outdoor columns are set only for outdoor rooms.
    slab_above: Mapped[bool | None]
    slab_height_m: Mapped[float | None]
    slab_depth_m: Mapped[float | None]
    railing: Mapped[e.Railing | None] = mapped_column(EnumText(e.Railing))
    railing_height_m: Mapped[float | None]
    railing_distance_m: Mapped[float | None]
    revision: Mapped[int] = mapped_column(
        server_default=SQL_ONE
    )  # rises on any room or window change
    created_at: Mapped[datetime]


class WindowRow(Base):
    __tablename__ = "windows"

    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = fk("rooms.id", CASCADE)
    wall: Mapped[e.Wall] = mapped_column(EnumText(e.Wall))
    offset_m: Mapped[float]
    width_m: Mapped[float]
    height_m: Mapped[float]
    sill_m: Mapped[float]
    reveal_depth_m: Mapped[float] = mapped_column(server_default=text("0.2"))
    glazing: Mapped[e.GlazingPreset] = mapped_column(
        EnumText(e.GlazingPreset), server_default="double"
    )
    glazed_fraction: Mapped[float] = mapped_column(server_default=text("0.75"))
    opens_for_airing: Mapped[bool] = mapped_column(server_default=SQL_FALSE)
    obstruction: Mapped[Any] = mapped_column(JsonText)  # 24 elevations
    overhang_depth_m: Mapped[float | None]
    overhang_height_m: Mapped[float | None]  # height of the overhang's edge above the floor


class PlantRow(Base):
    __tablename__ = "plants"

    id: Mapped[int] = mapped_column(primary_key=True)
    nickname: Mapped[str]
    species_key: Mapped[str | None]
    species_name: Mapped[str | None]  # display name
    species_confidence: Mapped[float | None]
    species_confirmed: Mapped[bool] = mapped_column(server_default=SQL_FALSE)
    medium: Mapped[e.GrowingMedium] = mapped_column(
        EnumText(e.GrowingMedium), server_default="unknown"
    )
    pot_size: Mapped[e.PotSize] = mapped_column(EnumText(e.PotSize), server_default="unknown")
    pot_diameter_cm: Mapped[float | None]
    pot_height_cm: Mapped[float | None]  # null: as deep as it is wide
    pot_material: Mapped[e.PotMaterial] = mapped_column(
        EnumText(e.PotMaterial), server_default="unknown"
    )
    drainage: Mapped[e.Drainage] = mapped_column(EnumText(e.Drainage), server_default="unknown")
    saucer: Mapped[bool | None]
    plant_height_cm: Mapped[float | None]  # the plant's own height, pot excluded
    near_radiator: Mapped[bool] = mapped_column(server_default=SQL_FALSE)
    outdoor: Mapped[bool] = mapped_column(
        server_default=SQL_FALSE
    )  # equals the placement room's kind
    rain_exposed: Mapped[bool] = mapped_column(server_default=SQL_FALSE)
    status: Mapped[e.PlantStatus] = mapped_column(EnumText(e.PlantStatus), server_default="healthy")
    new_to_home_on: Mapped[date | None]
    added_by: Mapped[int] = fk("users.id")
    added_at: Mapped[datetime]
    archived_at: Mapped[datetime | None]
    revision: Mapped[int] = mapped_column(server_default=SQL_ONE)
    care_state_revision: Mapped[int] = mapped_column(server_default=SQL_ZERO)


class PlantPlacementRow(Base):
    """Append-only: a move or a geometry change adds a row."""

    __tablename__ = "plant_placements"
    __table_args__ = (
        Index("ix_plant_placements_plant_id_effective_from", "plant_id", "effective_from"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    plant_id: Mapped[int] = fk("plants.id", CASCADE)
    room_id: Mapped[int] = fk("rooms.id")
    x_m: Mapped[float | None]  # null x and y: the room is known, the position is not
    y_m: Mapped[float | None]
    canopy_height_m: Mapped[float]
    height_preset: Mapped[e.HeightPreset] = mapped_column(EnumText(e.HeightPreset))
    height_source: Mapped[e.HeightSource] = mapped_column(EnumText(e.HeightSource))
    canopy_width_m: Mapped[float | None]
    window_id: Mapped[int | None] = fk("windows.id", SET_NULL)
    spot_distance: Mapped[e.SpotDistance | None] = mapped_column(EnumText(e.SpotDistance))
    spot_side: Mapped[e.SpotSide | None] = mapped_column(EnumText(e.SpotSide))
    effective_from: Mapped[datetime]
    recorded_at: Mapped[datetime]
    recorded_by: Mapped[int | None] = fk("users.id")


class PlantFactRow(Base):
    __tablename__ = "plant_facts"

    plant_id: Mapped[int] = fk("plants.id", CASCADE, primary_key=True)
    fact: Mapped[e.LazyFact] = mapped_column(EnumText(e.LazyFact), primary_key=True)
    state: Mapped[e.FactState] = mapped_column(EnumText(e.FactState))
    updated_at: Mapped[datetime]


# -- photos and the message map ------------------------------------------------------------------


class PhotoBlobRow(Base):
    __tablename__ = "photo_blobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    hash: Mapped[str] = mapped_column(
        unique=True
    )  # SHA-256 of the stored, metadata-stripped original
    media_type: Mapped[str]
    width: Mapped[int]
    height: Mapped[int]
    byte_size: Mapped[int]
    hash_2576: Mapped[str | None]  # derived copies: null until made, regenerated on read
    hash_1568: Mapped[str | None]
    hash_thumbnail: Mapped[str | None]
    created_at: Mapped[datetime]


class PhotoAttachmentRow(Base):
    __tablename__ = "photo_attachments"

    id: Mapped[int] = mapped_column(primary_key=True)
    plant_id: Mapped[int | None] = fk("plants.id", CASCADE)  # null: an intake photo not yet linked
    blob_id: Mapped[int] = fk("photo_blobs.id", "RESTRICT")  # a blob goes only when unused
    attached_at: Mapped[datetime]
    source: Mapped[e.PhotoSource] = mapped_column(EnumText(e.PhotoSource))
    album_id: Mapped[str | None]
    view_type: Mapped[e.ViewType] = mapped_column(EnumText(e.ViewType), server_default="unknown")
    operation_id: Mapped[str | None] = mapped_column(unique=True)
    uploader_id: Mapped[int] = fk("users.id")


class MessagePlantRow(Base):
    __tablename__ = "message_plants"

    chat_id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(primary_key=True)
    plant_id: Mapped[int] = fk("plants.id", CASCADE)
    recorded_at: Mapped[datetime]


# -- care facts ----------------------------------------------------------------------------------


class CareEventRow(Base):
    __tablename__ = "care_events"
    __table_args__ = (Index("ix_care_events_plant_id_happened_at", "plant_id", "happened_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    plant_id: Mapped[int] = fk("plants.id", CASCADE)
    kind: Mapped[e.CareKind] = mapped_column(EnumText(e.CareKind))
    happened_at: Mapped[datetime]
    recorded_at: Mapped[datetime]
    approximate: Mapped[bool]
    origin: Mapped[e.CareOrigin] = mapped_column(EnumText(e.CareOrigin))
    member_id: Mapped[int] = fk("users.id")  # who acted
    recorded_by: Mapped[int] = fk("users.id")  # who entered it
    occurrence_id: Mapped[int | None] = fk("task_occurrences.id", SET_NULL)
    batch_id: Mapped[str | None]
    amount_ml: Mapped[int | None]
    strength: Mapped[e.FeedStrength | None] = mapped_column(EnumText(e.FeedStrength))
    check_result: Mapped[e.CheckResult | None] = mapped_column(EnumText(e.CheckResult))
    operation_id: Mapped[str | None] = mapped_column(unique=True)
    voided_at: Mapped[datetime | None]
    voided_by: Mapped[int | None] = fk("users.id")
    void_reason: Mapped[e.VoidReason | None] = mapped_column(EnumText(e.VoidReason))


class SoilReadingRow(Base):
    __tablename__ = "soil_readings"
    __table_args__ = (Index("ix_soil_readings_plant_id_happened_at", "plant_id", "happened_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    plant_id: Mapped[int] = fk("plants.id", CASCADE)
    check_kind: Mapped[e.CheckKind] = mapped_column(EnumText(e.CheckKind))
    level: Mapped[e.ReadingLevel] = mapped_column(EnumText(e.ReadingLevel))
    meaning: Mapped[e.ReadingMeaning] = mapped_column(EnumText(e.ReadingMeaning))
    ready: Mapped[bool]  # meaning = ready
    meter_value: Mapped[float | None]
    happened_at: Mapped[datetime]
    recorded_at: Mapped[datetime]
    member_id: Mapped[int] = fk("users.id")
    recorded_by: Mapped[int] = fk("users.id")
    occurrence_id: Mapped[int | None] = fk("task_occurrences.id", SET_NULL)
    operation_id: Mapped[str | None] = mapped_column(unique=True)
    voided_at: Mapped[datetime | None]
    voided_by: Mapped[int | None] = fk("users.id")
    void_reason: Mapped[e.VoidReason | None] = mapped_column(EnumText(e.VoidReason))


class EnvironmentEventRow(Base):
    """Inferred, never a reading: origin is always inferred and the actor the system (not stored)."""

    __tablename__ = "environment_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    plant_id: Mapped[int] = fk("plants.id", CASCADE)
    kind: Mapped[e.EnvironmentKind] = mapped_column(EnumText(e.EnvironmentKind))
    amount_mm: Mapped[float | None]
    period_start: Mapped[datetime]
    period_end: Mapped[datetime]
    happened_at: Mapped[datetime]
    recorded_at: Mapped[datetime]
    dedupe_key: Mapped[str] = mapped_column(unique=True)  # e.g. rain:<plant_id>:<local date>


class GrowthEntryRow(Base):
    __tablename__ = "growth_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    plant_id: Mapped[int] = fk("plants.id", CASCADE)
    note: Mapped[str | None]
    happened_at: Mapped[datetime]
    recorded_at: Mapped[datetime]
    member_id: Mapped[int] = fk("users.id")
    occurrence_id: Mapped[int | None] = fk("task_occurrences.id", SET_NULL)
    operation_id: Mapped[str | None] = mapped_column(unique=True)
    voided_at: Mapped[datetime | None]
    voided_by: Mapped[int | None] = fk("users.id")


class HealthLogRow(Base):
    __tablename__ = "health_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    plant_id: Mapped[int] = fk("plants.id", CASCADE)
    kind: Mapped[e.HealthLogKind] = mapped_column(EnumText(e.HealthLogKind))
    old_status: Mapped[e.PlantStatus | None] = mapped_column(EnumText(e.PlantStatus))
    new_status: Mapped[e.PlantStatus | None] = mapped_column(EnumText(e.PlantStatus))
    source: Mapped[e.StatusSource | None] = mapped_column(EnumText(e.StatusSource))
    reason: Mapped[str | None]
    plan_kind: Mapped[e.PlanKind | None] = mapped_column(EnumText(e.PlanKind))
    payload: Mapped[Any | None] = mapped_column(JsonText)  # a plan, a second opinion or a review
    diagnosis_id: Mapped[int | None] = fk("diagnoses.id", SET_NULL)
    protocol_id: Mapped[int | None] = fk("care_protocols.id", SET_NULL)  # the rescue episode
    actor_kind: Mapped[e.ActorKind] = mapped_column(EnumText(e.ActorKind))
    member_id: Mapped[int | None] = fk("users.id")
    happened_at: Mapped[datetime]
    recorded_at: Mapped[datetime]


class SymptomRow(Base):
    __tablename__ = "symptoms"

    id: Mapped[int] = mapped_column(primary_key=True)
    plant_id: Mapped[int] = fk("plants.id", CASCADE)
    kind: Mapped[e.SymptomKind] = mapped_column(EnumText(e.SymptomKind))
    note: Mapped[str | None]
    observed_at: Mapped[datetime]
    recorded_at: Mapped[datetime]
    member_id: Mapped[int] = fk("users.id")
    closed_at: Mapped[datetime | None]
    closed_recorded_at: Mapped[datetime | None]
    closed_by: Mapped[int | None] = fk("users.id")


class DiagnosisRow(Base):
    __tablename__ = "diagnoses"

    id: Mapped[int] = mapped_column(primary_key=True)
    plant_id: Mapped[int] = fk("plants.id", CASCADE)
    analysis_id: Mapped[int | None] = fk("analyses.id", SET_NULL)
    issue_key: Mapped[e.IssueKey] = mapped_column(EnumText(e.IssueKey))
    pest_type: Mapped[e.PestType | None] = mapped_column(EnumText(e.PestType))
    content: Mapped[Any] = mapped_column(JsonText)  # the DiagnosisContent of services.md
    suggested_status: Mapped[e.PlantStatus | None] = mapped_column(EnumText(e.PlantStatus))
    follow_up_due_on: Mapped[date | None]
    follow_up_observation: Mapped[e.ObservationKind | None] = mapped_column(
        EnumText(e.ObservationKind)
    )
    recorded_at: Mapped[datetime]
    superseded_by: Mapped[int | None] = fk("diagnoses.id", SET_NULL)
    closed_at: Mapped[datetime | None]


class PhotoComparisonRow(Base):
    __tablename__ = "photo_comparisons"

    id: Mapped[int] = mapped_column(primary_key=True)
    plant_id: Mapped[int] = fk("plants.id", CASCADE)
    earlier_attachment_id: Mapped[int] = fk("photo_attachments.id", CASCADE)
    later_attachment_id: Mapped[int] = fk("photo_attachments.id", CASCADE)
    outcome: Mapped[e.ComparisonOutcome] = mapped_column(
        EnumText(e.ComparisonOutcome)
    )  # never inconclusive
    evidence: Mapped[str]
    analysis_id: Mapped[int | None] = fk("analyses.id", SET_NULL)
    recorded_at: Mapped[datetime]


class NoteRow(Base):
    __tablename__ = "notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    plant_id: Mapped[int] = fk("plants.id", CASCADE)
    text: Mapped[str]
    source: Mapped[str]  # chat | card
    member_id: Mapped[int] = fk("users.id")
    created_at: Mapped[datetime]


# -- task occurrences and operations -------------------------------------------------------------


class TaskOccurrenceRow(Base):
    __tablename__ = "task_occurrences"
    __table_args__ = (Index("ix_task_occurrences_plant_id_state", "plant_id", "state"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    plant_id: Mapped[int] = fk("plants.id", CASCADE)
    kind: Mapped[e.TaskKind] = mapped_column(EnumText(e.TaskKind))
    origin: Mapped[e.TaskOrigin] = mapped_column(EnumText(e.TaskOrigin))
    state: Mapped[e.TaskState] = mapped_column(EnumText(e.TaskState))
    due_on: Mapped[date]
    earliest_on: Mapped[date]
    latest_on: Mapped[date]
    original_latest_on: Mapped[date]
    snoozed_until: Mapped[date | None]
    source_ref: Mapped[str | None]  # reading:<id>, diagnosis:<id>, decision:<id>, risk:<id>, ...
    observation: Mapped[e.ObservationKind | None] = mapped_column(EnumText(e.ObservationKind))
    payload: Mapped[Any | None] = mapped_column(JsonText)
    issue_key: Mapped[e.IssueKey | None] = mapped_column(EnumText(e.IssueKey))
    predecessor_id: Mapped[int | None] = fk("task_occurrences.id", SET_NULL)
    idempotency_key: Mapped[str] = mapped_column(unique=True)
    created_at: Mapped[datetime]
    created_by_kind: Mapped[e.ActorKind] = mapped_column(EnumText(e.ActorKind))
    resolved_at: Mapped[datetime | None]
    resolved_by: Mapped[int | None] = fk("users.id")
    resolved_via: Mapped[e.ResolvedVia | None] = mapped_column(EnumText(e.ResolvedVia))
    response: Mapped[e.TaskResponse | None] = mapped_column(EnumText(e.TaskResponse))
    resolved_record: Mapped[
        str | None
    ]  # care:<id>, reading:<id>, growth:<id>, attachment:<id>, fact:<name>
    batch_id: Mapped[str | None]
    claimant_id: Mapped[int | None] = fk("users.id")
    claimed_at: Mapped[datetime | None]
    claim_expires_at: Mapped[datetime | None]
    claim_state: Mapped[e.ClaimState | None] = mapped_column(EnumText(e.ClaimState))
    cancelled_by: Mapped[int | None] = fk("users.id")  # null on a cancelled row: the system did
    cancel_reason: Mapped[str | None]


class OperationRow(Base):
    """First result of Tasks.complete / complete_bulk by operation_id, written with the change."""

    __tablename__ = "operations"

    operation_id: Mapped[str] = mapped_column(primary_key=True)
    method: Mapped[str]  # Tasks.complete | Tasks.complete_bulk
    result: Mapped[Any] = mapped_column(JsonText)
    created_at: Mapped[datetime]

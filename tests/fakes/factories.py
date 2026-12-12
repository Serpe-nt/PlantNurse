"""Factories for DTOs and for records created through the fakes (T03).

Every default is a fixed value: no randomness, no current time. DTO builders (member, room, window,
plant, care_event, reading, occurrence, decision, nudge) return frozen models; create_plant makes a
plant through the service protocols by way of FakeEngineArrange.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from plantnurse.domain.engine import Decision
from plantnurse.domain.enums import (
    CareKind,
    CareOrigin,
    CheckKind,
    DecisionAction,
    DecisionSource,
    Drainage,
    GrowingMedium,
    HeightPreset,
    HeightSource,
    NudgeKind,
    NudgeState,
    PlantStatus,
    PotMaterial,
    PotSize,
    ReadingLevel,
    ReadingMeaning,
    Role,
    RoomKind,
    TaskKind,
    TaskOrigin,
    TaskState,
    Urgency,
    Wall,
    WallReflectance,
    WateringSensitivity,
)
from plantnurse.domain.ids import (
    CareEntryId,
    DecisionId,
    MemberId,
    NudgeId,
    OccurrenceId,
    PlantId,
    ReadingId,
    RoomId,
    SpeciesKey,
)
from plantnurse.domain.nudges import CareMessageContent, Nudge, NudgeContent
from plantnurse.domain.services import (
    CareEntry,
    Member,
    Occurrence,
    Placement,
    Plant,
    Reading,
    RoomGeometry,
    WindowInput,
)
from tests.fakes.engine import FakeEngineArrange

EPOCH = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)  # 06:00 in Berlin on 1 Dec 2026
TODAY = date(2026, 12, 1)


def member(
    member_id: int = 1,
    *,
    display_name: str = "Alex",
    role: Role = Role.admin,
    telegram_user_id: int | None = None,
    removed: bool = False,
) -> Member:
    return Member(
        id=MemberId(member_id),
        telegram_user_id=telegram_user_id if telegram_user_id is not None else 100000 + member_id,
        display_name=display_name,
        role=role,
        care_messages_on=True,
        urgent_alerts_on=True,
        joined_at=EPOCH,
        removed_at=EPOCH if removed else None,
    )


def window(
    *,
    wall: Wall = Wall.C,
    offset_m: float = 1.7,
    width_m: float = 1.6,
    height_m: float = 1.5,
    sill_m: float = 0.8,
    opens_for_airing: bool = False,
) -> WindowInput:
    return WindowInput(
        wall=wall,
        offset_m=offset_m,
        width_m=width_m,
        height_m=height_m,
        sill_m=sill_m,
        opens_for_airing=opens_for_airing,
    )


def room(
    name: str = "Room",
    *,
    width_m: float = 4.0,
    depth_m: float = 4.0,
    height_m: float = 2.6,
    rotation_deg: float = 0.0,
    windows: tuple[WindowInput, ...] | None = None,
) -> RoomGeometry:
    return RoomGeometry(
        name=name,
        kind=RoomKind.indoor,
        width_m=width_m,
        depth_m=depth_m,
        height_m=height_m,
        rotation_deg=rotation_deg,
        wall_reflectance=WallReflectance.light,
        windows=(window(),) if windows is None else windows,
    )


def plant(
    plant_id: int = 1,
    *,
    nickname: str = "Plant",
    medium: GrowingMedium = GrowingMedium.soil,
    status: PlantStatus = PlantStatus.healthy,
    outdoor: bool = False,
    room_id: int = 1,
    species_key: str | None = "monstera deliciosa",
    drainage: Drainage = Drainage.yes,
) -> Plant:
    """A Plant DTO (the class of a plant is the species profile's, not the plant's)."""
    return Plant(
        id=PlantId(plant_id),
        nickname=nickname,
        species_key=SpeciesKey(species_key) if species_key else None,
        species_name=None,
        species_confidence=None,
        species_confirmed=False,
        medium=medium,
        pot_size=PotSize.medium,
        pot_diameter_cm=None,
        pot_height_cm=None,
        pot_material=PotMaterial.unknown,
        drainage=drainage,
        saucer=None,
        plant_height_cm=None,
        near_radiator=False,
        outdoor=outdoor,
        rain_exposed=outdoor,
        status=status,
        new_to_home_on=None,
        added_by=MemberId(1),
        added_at=EPOCH,
        archived_at=None,
        revision=1,
        care_state_revision=0,
        placement=Placement(
            id=1,
            plant_id=PlantId(plant_id),
            room_id=RoomId(room_id),
            x_m=1.0,
            y_m=1.0,
            canopy_height_m=0.8,
            height_preset=HeightPreset.table,
            height_source=HeightSource.default,
            canopy_width_m=None,
            window_id=None,
            spot_distance=None,
            spot_side=None,
            effective_from=EPOCH,
            recorded_at=EPOCH,
        ),
    )


def care_event(
    entry_id: int = 1,
    plant_id: int = 1,
    *,
    kind: CareKind = CareKind.water,
    happened_at: datetime = EPOCH,
    origin: CareOrigin = CareOrigin.app,
    approximate: bool = False,
    member_id: int = 1,
) -> CareEntry:
    return CareEntry(
        id=CareEntryId(entry_id),
        plant_id=PlantId(plant_id),
        kind=kind,
        happened_at=happened_at,
        recorded_at=happened_at,
        approximate=approximate,
        origin=origin,
        member_id=MemberId(member_id),
        recorded_by=MemberId(member_id),
        occurrence_id=None,
        batch_id=None,
        amount_ml=None,
        strength=None,
        check_result=None,
        voided_at=None,
        voided_by=None,
        void_reason=None,
    )


def reading(
    reading_id: int = 1,
    plant_id: int = 1,
    *,
    check_kind: CheckKind = CheckKind.finger_depth,
    level: ReadingLevel = ReadingLevel.dry,
    meaning: ReadingMeaning = ReadingMeaning.ready,
    happened_at: datetime = EPOCH,
    member_id: int = 1,
) -> Reading:
    return Reading(
        id=ReadingId(reading_id),
        plant_id=PlantId(plant_id),
        check_kind=check_kind,
        level=level,
        meaning=meaning,
        meter_value=None,
        happened_at=happened_at,
        recorded_at=happened_at,
        member_id=MemberId(member_id),
        recorded_by=MemberId(member_id),
        occurrence_id=None,
        voided_at=None,
        voided_by=None,
        void_reason=None,
    )


def occurrence(
    occurrence_id: int = 1,
    plant_id: int = 1,
    *,
    kind: TaskKind = TaskKind.water,
    origin: TaskOrigin = TaskOrigin.decision,
    state: TaskState = TaskState.open,
    due_on: date = TODAY,
    earliest_days: int = -1,
    latest_days: int = 1,
) -> Occurrence:
    earliest, latest = due_on + timedelta(days=earliest_days), due_on + timedelta(days=latest_days)
    return Occurrence(
        id=OccurrenceId(occurrence_id),
        plant_id=PlantId(plant_id),
        kind=kind,
        origin=origin,
        state=state,
        due_on=due_on,
        earliest_on=earliest,
        latest_on=latest,
        original_latest_on=latest,
        snoozed_until=None,
        source_ref=None,
        observation=None,
        payload=None,
        issue_key=None,
        predecessor_id=None,
        created_at=EPOCH,
        resolved_at=None,
        resolved_by=None,
        resolved_via=None,
        response=None,
        resolved_record=None,
        cancelled_by=None,
        cancel_reason=None,
        batch_id=None,
        claim=None,
    )


def decision(
    decision_id: int = 1,
    plant_id: int = 1,
    *,
    action: DecisionAction = DecisionAction.water,
    local_date: date = TODAY,
    source: DecisionSource = DecisionSource.fallback,
    due_on: date | None = None,
    review_days: int = 7,
) -> Decision:
    return Decision(
        id=DecisionId(decision_id),
        plant_id=PlantId(plant_id),
        local_date=local_date,
        made_at=EPOCH,
        source=source,
        proposed_action=None,
        action=action,
        due_on=due_on or local_date,
        urgency=Urgency.routine,
        amount_ml=None,
        technique_hint=None,
        reason="Fixed factory decision.",
        confidence=None,
        review_on=local_date + timedelta(days=review_days),
        extra_tasks=(),
        status_suggestion=None,
        question=None,
        input_hash="0" * 64,
        plant_revision=1,
        care_state_revision=0,
        guard_overrides=(),
        clamped_fields=(),
        failure_kind=None,
        superseded_at=None,
    )


def nudge(
    nudge_id: int = 1,
    *,
    content: NudgeContent | None = None,
    local_date: date = TODAY,
    state: NudgeState = NudgeState.planned,
    plant_id: int | None = None,
) -> Nudge:
    body = (
        content if content is not None else CareMessageContent(local_date=local_date, weather=None)
    )
    return Nudge(
        id=NudgeId(nudge_id),
        kind=body.kind if hasattr(body, "kind") else NudgeKind.care_message,
        local_date=local_date,
        idempotency_key=f"factory:{nudge_id}",
        plant_id=PlantId(plant_id) if plant_id is not None else None,
        content=body,
        release_at=EPOCH + timedelta(hours=3),
        state=state,
        cancel_reason=None,
        acknowledged_at=None,
        acknowledged_by=None,
        created_at=EPOCH,
    )


async def create_plant(
    arrange: FakeEngineArrange,
    *,
    medium: GrowingMedium = GrowingMedium.soil,
    sensitivity: WateringSensitivity | None = WateringSensitivity.average,
    status: PlantStatus = PlantStatus.healthy,
    outdoor: bool = False,
) -> PlantId:
    """A plant created through the service protocols (medium, class, status, indoor or outdoor)."""
    return await arrange.plant(
        medium=medium, sensitivity=sensitivity, status=status, outdoor=outdoor
    )


def defaults() -> dict[str, Any]:
    """The fixed values the factories share, for tests that want to name them."""
    return {"epoch": EPOCH, "today": TODAY}

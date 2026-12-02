"""Minimal valid rows for the schema tests. Every factory takes the parent IDs it needs."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from typing import Any

from plantnurse.db.models import ai, art, care, core, engine, services, weather
from plantnurse.domain import enums as e

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
TODAY = date(2026, 12, 2)


def user(n: int = 1, role: e.Role = e.Role.admin) -> services.UserRow:
    return services.UserRow(
        telegram_user_id=1000 + n, display_name=f"member {n}", role=role, joined_at=NOW
    )


def plant(added_by: int, nickname: str = "fern") -> services.PlantRow:
    return services.PlantRow(nickname=nickname, added_by=added_by, added_at=NOW)


def room(name: str = "living room") -> services.RoomRow:
    return services.RoomRow(
        name=name,
        kind=e.RoomKind.indoor,
        width_m=4.0,
        depth_m=4.0,
        height_m=2.6,
        rotation_deg=0.0,
        wall_reflectance=e.WallReflectance.medium,
        created_at=NOW,
    )


def location() -> services.LocationRow:
    return services.LocationRow(
        city="Oslo",
        latitude=59.91,
        longitude=10.75,
        elevation_m=23.0,
        time_zone="Europe/Oslo",
        created_at=NOW,
    )


def household(id: int = 1) -> services.HouseholdRow:
    return services.HouseholdRow(
        id=id,
        care_round_time=time(9, 0),
        evening_reminder_time=time(19, 0),
        quiet_hours_start=time(22, 0),
        quiet_hours_end=time(7, 0),
        routine_cutoff_time=time(20, 0),
        evaluation_time=time(5, 0),
        preferred_care_days=[1, 2, 3, 4, 5, 6, 7],
        quiet_week_note_on=True,
        plantnet_on=False,
        art_on=False,
        updated_at=NOW,
    )


def invite(created_by: int, code_hash: str = "h1") -> services.InviteRow:
    return services.InviteRow(
        code_hash=code_hash, created_by=created_by, created_at=NOW, expires_at=NOW
    )


def blob(hash: str = "b1") -> services.PhotoBlobRow:
    return services.PhotoBlobRow(
        hash=hash, media_type="image/jpeg", width=10, height=10, byte_size=100, created_at=NOW
    )


def attachment(
    blob_id: int, uploader_id: int, plant_id: int | None = None, operation_id: str | None = None
) -> services.PhotoAttachmentRow:
    return services.PhotoAttachmentRow(
        plant_id=plant_id,
        blob_id=blob_id,
        attached_at=NOW,
        source=e.PhotoSource.timeline,
        operation_id=operation_id,
        uploader_id=uploader_id,
    )


def message_plant(plant_id: int, chat_id: int = 1, message_id: int = 1) -> services.MessagePlantRow:
    return services.MessagePlantRow(
        chat_id=chat_id, message_id=message_id, plant_id=plant_id, recorded_at=NOW
    )


def care_event(plant_id: int, member_id: int, **kw: Any) -> services.CareEventRow:
    values: dict[str, Any] = {
        "plant_id": plant_id,
        "kind": e.CareKind.water,
        "happened_at": NOW,
        "recorded_at": NOW,
        "approximate": False,
        "origin": e.CareOrigin.app,
        "member_id": member_id,
        "recorded_by": member_id,
    }
    return services.CareEventRow(**{**values, **kw})


def reading(plant_id: int, member_id: int, **kw: Any) -> services.SoilReadingRow:
    values: dict[str, Any] = {
        "plant_id": plant_id,
        "check_kind": e.CheckKind.top_2cm,
        "level": e.ReadingLevel.dry,
        "meaning": e.ReadingMeaning.ready,
        "ready": True,
        "happened_at": NOW,
        "recorded_at": NOW,
        "member_id": member_id,
        "recorded_by": member_id,
    }
    return services.SoilReadingRow(**{**values, **kw})


def growth(plant_id: int, member_id: int, **kw: Any) -> services.GrowthEntryRow:
    values: dict[str, Any] = {
        "plant_id": plant_id,
        "happened_at": NOW,
        "recorded_at": NOW,
        "member_id": member_id,
    }
    return services.GrowthEntryRow(**{**values, **kw})


def environment_event(plant_id: int, dedupe_key: str = "rain:1:2026-12-02") -> Any:
    return services.EnvironmentEventRow(
        plant_id=plant_id,
        kind=e.EnvironmentKind.rain,
        period_start=NOW,
        period_end=NOW,
        happened_at=NOW,
        recorded_at=NOW,
        dedupe_key=dedupe_key,
    )


def occurrence(plant_id: int, key: str = "k1", **kw: Any) -> services.TaskOccurrenceRow:
    values: dict[str, Any] = {
        "plant_id": plant_id,
        "kind": e.TaskKind.water,
        "origin": e.TaskOrigin.decision,
        "state": e.TaskState.open,
        "due_on": TODAY,
        "earliest_on": TODAY,
        "latest_on": TODAY,
        "original_latest_on": TODAY,
        "idempotency_key": key,
        "created_at": NOW,
        "created_by_kind": e.ActorKind.system,
    }
    return services.TaskOccurrenceRow(**{**values, **kw})


def decision(plant_id: int) -> engine.DecisionRow:
    return engine.DecisionRow(
        plant_id=plant_id,
        local_date=TODAY,
        made_at=NOW,
        source=e.DecisionSource.ai,
        action=e.DecisionAction.skip,
        due_on=TODAY,
        urgency=e.Urgency.routine,
        reason="fine",
        review_on=TODAY,
        extra_tasks=[],
        input_hash="x",
        plant_revision=1,
        care_state_revision=0,
        guard_overrides=[],
        clamped_fields=[],
    )


def job_run(run_key: str = "job:1") -> engine.JobRunRow:
    return engine.JobRunRow(
        job="job",
        run_key=run_key,
        scheduled_for=NOW,
        started_at=NOW,
        outcome=e.JobOutcome.running,
    )


def nudge(key: str = "n1", plant_id: int | None = None) -> engine.NudgeRow:
    return engine.NudgeRow(
        kind=e.NudgeKind.care_message,
        local_date=TODAY,
        idempotency_key=key,
        plant_id=plant_id,
        content={"items": []},
        release_at=NOW,
        state=e.NudgeState.planned,
        created_at=NOW,
    )


def nudge_page(
    nudge_id: int, member_id: int, page_no: int = 1, message_id: int = 1
) -> engine.NudgePageRow:
    return engine.NudgePageRow(
        nudge_id=nudge_id,
        member_id=member_id,
        page_no=page_no,
        chat_id=1000 + member_id,
        message_id=message_id,
        occurrence_ids=[],
        sent_at=NOW,
    )


def delivery(nudge_id: int, member_id: int) -> engine.DeliveryRow:
    return engine.DeliveryRow(nudge_id=nudge_id, member_id=member_id, state=e.DeliveryState.pending)


def package_state(package: str = "engine", key: str = "k") -> core.PackageStateRow:
    return core.PackageStateRow(package=package, key=key, value="1", updated_at=NOW)


def risk(plant_id: int, closed: bool = False) -> care.StandingRiskRow:
    return care.StandingRiskRow(
        plant_id=plant_id,
        kind=e.StandingRiskKind.no_drainage,
        trigger={},
        opened_at=NOW,
        closed_at=NOW if closed else None,
    )


def analysis(cache_key: str = "c1", plant_id: int | None = None) -> ai.AnalysisRow:
    return ai.AnalysisRow(
        cache_key=cache_key,
        route=e.Route.identify,
        model="m",
        served_model="m",
        effort=e.Effort.low,
        prompt_version_shared="1",
        prompt_version_route="1",
        schema_hash="s",
        image_hashes=[],
        plant_id=plant_id,
        result={},
        applied=False,
        superseded=False,
        created_at=NOW,
    )


def species_profile(
    species_key: str = "monstera deliciosa", version: int = 1, is_current: bool = True
) -> ai.SpeciesProfileRow:
    return ai.SpeciesProfileRow(
        species_key=species_key,
        version=version,
        is_current=is_current,
        level=e.ProfileLevel.species,
        source=e.ProfileSource.seed,
        profile={},
        light_class=e.LightClass.medium,
        sun_tolerance=e.SunTolerance.low,
        watering_sensitivity=e.WateringSensitivity.average,
        reviewed=True,
        flags=[],
        created_at=NOW,
    )


def conversation(member_id: int, plant_id: int | None = None) -> ai.ConversationRow:
    return ai.ConversationRow(member_id=member_id, plant_id=plant_id, created_at=NOW)


def chat_message(conversation_id: int) -> ai.ChatMessageRow:
    return ai.ChatMessageRow(
        conversation_id=conversation_id,
        session_id="s",
        role=e.ChatRole.user,
        text="hello",
        refused=False,
        created_at=NOW,
    )


def art_asset(
    key: str = "species/monstera", version: int = 1, state: e.ArtState = e.ArtState.approved
) -> art.ArtAssetRow:
    return art.ArtAssetRow(
        key=key,
        version=version,
        kind=e.ArtKind.species_illustration,
        style_version="1",
        state=state,
        prompt_hash="p",
        cost_usd="0.04",
        created_at=NOW,
    )


def heatmap(room_id: int, key: str = "k") -> weather.HeatmapRow:
    return weather.HeatmapRow(
        room_id=room_id,
        key=key,
        state=e.HeatmapState.queued,
        rerun_queued=False,
        requested_at=NOW,
    )

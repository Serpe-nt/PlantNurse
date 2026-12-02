"""Columns that carry the settled care rules and the homes of the state later tasks rely on."""

from __future__ import annotations

import pytest

from plantnurse.db.models import Base

# domain.md section 8, every row that names a table and column: (table, columns).
STATE_HOMES: dict[str, tuple[str, tuple[str, ...]]] = {
    "FSM storage: flow state and data": ("fsm_state", ("state", "data", "destiny")),
    "evaluation progress per date": ("evaluation_progress", ("local_date", "plant_id", "state")),
    "job runs with run keys": ("job_runs", ("job", "run_key", "outcome")),
    "pest and recovery protocol state": ("care_protocols", ("kind", "state", "data")),
    "rescue episode": ("care_protocols", ("kind", "id")),
    "risk dismissal reason": ("standing_risks", ("close_note",)),
    "notes": ("notes", ("text", "plant_id")),
    "growth entries": ("growth_entries", ("note", "plant_id")),
    "window opens for airing": ("windows", ("opens_for_airing",)),
    "intake photos not yet linked": ("photo_attachments", ("plant_id",)),
    "served model per AI call": ("ai_calls", ("served_model",)),
    "urgent alert already sent": ("nudges", ("idempotency_key",)),
    "claim holder and expiry": (
        "task_occurrences",
        ("claimant_id", "claim_expires_at", "claim_state"),
    ),
    "snooze-until and original latest day": (
        "task_occurrences",
        ("snoozed_until", "original_latest_on"),
    ),
    "who cancelled an occurrence": ("task_occurrences", ("cancelled_by",)),
    "first result of a completion by operation_id": ("operations", ("operation_id", "result")),
    "batch IDs, care entries": ("care_events", ("batch_id",)),
    "batch IDs, occurrences": ("task_occurrences", ("batch_id",)),
    "lazy-fact answers": ("plant_facts", ("plant_id", "fact", "state")),
    "render cache entries per plant and attachment": (
        "render_cache",
        ("plant_id", "attachment_ids"),
    ),
}


def columns(table: str) -> set[str]:
    return {c.name for c in Base.metadata.tables[table].columns}


@pytest.mark.parametrize("home", list(STATE_HOMES))
def test_state_has_a_home(home: str) -> None:
    table, wanted = STATE_HOMES[home]
    assert set(wanted) <= columns(table)


@pytest.mark.parametrize("table", ["care_events", "soil_readings"])
def test_facts_carry_both_times_member_origin_and_void(table: str) -> None:
    assert {"happened_at", "recorded_at", "member_id", "recorded_by"} <= columns(table)
    assert {"voided_at", "voided_by", "void_reason"} <= columns(table)


def test_care_events_have_an_origin() -> None:
    # domain.md gives readings no origin column: a reading is always a person's, never inferred.
    assert {"origin", "approximate"} <= columns("care_events")
    assert "origin" not in columns("soil_readings")


def test_readings_store_kind_level_and_ready_flag() -> None:
    assert {"check_kind", "level", "meaning", "ready", "meter_value"} <= columns("soil_readings")


def test_occurrences_carry_the_settled_task_rules() -> None:
    assert {
        "original_latest_on",
        "latest_on",
        "snoozed_until",
        "claimant_id",
        "claim_expires_at",
        "batch_id",
        "predecessor_id",
        "idempotency_key",
    } <= columns("task_occurrences")


def test_plants_have_revisions() -> None:
    assert {"revision", "care_state_revision"} <= columns("plants")
    assert "learned_factor" not in columns("plants")  # the estimator's learning is derived


def test_nudge_tables_exist() -> None:
    assert {"nudges", "nudge_pages", "deliveries"} <= set(Base.metadata.tables)

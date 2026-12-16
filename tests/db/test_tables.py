"""Table ownership: the mapping equals the contract's owner table and the models agree with it."""

from __future__ import annotations

import importlib

import pytest

from plantnurse.db.models import Base
from plantnurse.domain.tables import TABLE_OWNERS

EXPECTED_OWNERS = {
    **dict.fromkeys(["outbox", "outbox_deliveries", "package_state"], "foundation"),
    **dict.fromkeys(
        [
            "users", "invites", "household", "locations", "rooms", "windows", "plants",
            "plant_placements", "plant_facts", "photo_blobs", "photo_attachments",
            "message_plants", "care_events", "soil_readings", "environment_events",
            "growth_entries", "health_log", "symptoms", "diagnoses", "photo_comparisons",
            "notes", "task_occurrences", "operations",
        ],
        "services",
    ),
    **dict.fromkeys(
        [
            "weather_hourly", "weather_archive_hourly", "sun_positions", "light_tables",
            "room_light_tables", "light_daily", "light_monthly", "heatmaps",
        ],
        "weather",
    ),
    **dict.fromkeys(
        ["decisions", "evaluation_progress", "job_runs", "nudges", "nudge_pages", "deliveries"],
        "engine",
    ),
    **dict.fromkeys(["standing_risks", "care_protocols"], "care"),
    **dict.fromkeys(
        [
            "species_profiles", "species_synonyms", "analyses", "dossiers", "conversations",
            "chat_messages", "chat_suggestions", "ai_calls", "translations",
        ],
        "ai",
    ),
    "render_cache": "render",
    "art_assets": "art",
    "fsm_state": "bot",
}  # fmt: skip

MODEL_MODULE = {"foundation": "core"}  # every other owner has a module of its own name


def test_table_owners_are_the_contract_mapping() -> None:
    assert TABLE_OWNERS == EXPECTED_OWNERS


def test_every_model_table_is_owned_exactly_once() -> None:
    assert set(Base.metadata.tables) == set(TABLE_OWNERS)


@pytest.mark.parametrize("owner", sorted(set(EXPECTED_OWNERS.values())))
def test_each_owners_models_live_in_its_own_module(owner: str) -> None:
    module = importlib.import_module(f"plantnurse.db.models.{MODEL_MODULE.get(owner, owner)}")
    declared = {
        cls.__tablename__
        for cls in vars(module).values()
        if isinstance(cls, type) and issubclass(cls, Base) and cls.__module__ == module.__name__
    }
    assert declared == {t for t, o in TABLE_OWNERS.items() if o == owner}

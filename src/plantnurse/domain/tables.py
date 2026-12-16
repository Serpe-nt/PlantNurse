"""Which package owns each table (domain.md section 7). Only the owner reads or writes it with SQL."""

from __future__ import annotations

_OWNED: dict[str, tuple[str, ...]] = {
    "foundation": ("outbox", "outbox_deliveries", "package_state"),
    "services": (
        "users",
        "invites",
        "household",
        "locations",
        "rooms",
        "windows",
        "plants",
        "plant_placements",
        "plant_facts",
        "photo_blobs",
        "photo_attachments",
        "message_plants",
        "care_events",
        "soil_readings",
        "environment_events",
        "growth_entries",
        "health_log",
        "symptoms",
        "diagnoses",
        "photo_comparisons",
        "notes",
        "task_occurrences",
        "operations",
    ),
    "weather": (
        "weather_hourly",
        "weather_archive_hourly",
        "sun_positions",
        "light_tables",
        "room_light_tables",
        "light_daily",
        "light_monthly",
        "heatmaps",
    ),
    "engine": (
        "decisions",
        "evaluation_progress",
        "job_runs",
        "nudges",
        "nudge_pages",
        "deliveries",
    ),
    "care": ("standing_risks", "care_protocols"),
    "ai": (
        "species_profiles",
        "species_synonyms",
        "analyses",
        "dossiers",
        "conversations",
        "chat_messages",
        "chat_suggestions",
        "ai_calls",
        "translations",
    ),
    "render": ("render_cache",),
    "art": ("art_assets",),
    "bot": ("fsm_state",),
}

TABLE_OWNERS: dict[str, str] = {
    table: owner for owner, tables in _OWNED.items() for table in tables
}

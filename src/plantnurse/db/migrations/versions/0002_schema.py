"""schema: every application table, index and constraint (domain.md section 7)

Revision ID: 0002_schema
Revises: 0001_core
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_schema"
down_revision: str | None = "0001_core"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "fsm_state",
        sa.Column("bot_id", sa.Integer(), nullable=False),
        sa.Column("chat_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("thread_id", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "business_connection_id", sa.Text(), server_default=sa.text("('')"), nullable=False
        ),
        sa.Column("destiny", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=True),
        sa.Column("data", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.String(length=27), nullable=False),
        sa.PrimaryKeyConstraint(
            "bot_id",
            "chat_id",
            "user_id",
            "thread_id",
            "business_connection_id",
            "destiny",
            name=op.f("pk_fsm_state"),
        ),
    )
    op.create_index("ix_fsm_state_chat_id", "fsm_state", ["chat_id"], unique=False)

    op.create_table(
        "job_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("job", sa.Text(), nullable=False),
        sa.Column("run_key", sa.Text(), nullable=False),
        sa.Column("scheduled_for", sa.String(length=27), nullable=False),
        sa.Column("started_at", sa.String(length=27), nullable=False),
        sa.Column("finished_at", sa.String(length=27), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_runs")),
        sa.UniqueConstraint("run_key", name=op.f("uq_job_runs_run_key")),
    )
    op.create_table(
        "locations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("city", sa.Text(), nullable=False),
        sa.Column("region", sa.Text(), nullable=True),
        sa.Column("country", sa.Text(), nullable=True),
        sa.Column("latitude", sa.Double(), nullable=False),
        sa.Column("longitude", sa.Double(), nullable=False),
        sa.Column("elevation_m", sa.Double(), nullable=False),
        sa.Column("time_zone", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(length=27), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_locations")),
    )
    op.create_table(
        "operations",
        sa.Column("operation_id", sa.Text(), nullable=False),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("result", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(length=27), nullable=False),
        sa.PrimaryKeyConstraint("operation_id", name=op.f("pk_operations")),
    )
    op.create_table(
        "photo_blobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("hash", sa.Text(), nullable=False),
        sa.Column("media_type", sa.Text(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("hash_2576", sa.Text(), nullable=True),
        sa.Column("hash_1568", sa.Text(), nullable=True),
        sa.Column("hash_thumbnail", sa.Text(), nullable=True),
        sa.Column("created_at", sa.String(length=27), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_photo_blobs")),
        sa.UniqueConstraint("hash", name=op.f("uq_photo_blobs_hash")),
    )
    op.create_table(
        "render_cache",
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("renderer", sa.Text(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=True),
        sa.Column("attachment_ids", sa.Text(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("telegram_file_id", sa.Text(), nullable=True),
        sa.Column("created_at", sa.String(length=27), nullable=False),
        sa.Column("last_used_at", sa.String(length=27), nullable=False),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_render_cache")),
    )
    op.create_table(
        "rooms",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("width_m", sa.Double(), nullable=False),
        sa.Column("depth_m", sa.Double(), nullable=False),
        sa.Column("height_m", sa.Double(), nullable=False),
        sa.Column("rotation_deg", sa.Double(), nullable=False),
        sa.Column("wall_reflectance", sa.Text(), nullable=False),
        sa.Column("slab_above", sa.Boolean(), nullable=True),
        sa.Column("slab_height_m", sa.Double(), nullable=True),
        sa.Column("slab_depth_m", sa.Double(), nullable=True),
        sa.Column("railing", sa.Text(), nullable=True),
        sa.Column("railing_height_m", sa.Double(), nullable=True),
        sa.Column("railing_distance_m", sa.Double(), nullable=True),
        sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.String(length=27), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rooms")),
    )
    op.create_table(
        "species_profiles",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("species_key", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column("level", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("profile", sa.Text(), nullable=False),
        sa.Column("light_class", sa.Text(), nullable=False),
        sa.Column("sun_tolerance", sa.Text(), nullable=False),
        sa.Column("watering_sensitivity", sa.Text(), nullable=False),
        sa.Column("reviewed", sa.Boolean(), nullable=False),
        sa.Column("flags", sa.Text(), nullable=False),
        sa.Column("prompt_version_shared", sa.Text(), nullable=True),
        sa.Column("prompt_version_route", sa.Text(), nullable=True),
        sa.Column("schema_hash", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("admin_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.String(length=27), nullable=False),
        sa.Column("superseded_at", sa.String(length=27), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_species_profiles")),
        sa.UniqueConstraint(
            "species_key", "version", name=op.f("uq_species_profiles_species_key_version")
        ),
    )
    op.create_index(
        "uq_species_profiles_current",
        "species_profiles",
        ["species_key"],
        unique=True,
        sqlite_where=sa.text("is_current = 1"),
    )

    op.create_table(
        "species_synonyms",
        sa.Column("synonym", sa.Text(), nullable=False),
        sa.Column("species_key", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("synonym", name=op.f("pk_species_synonyms")),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("telegram_user_id", sa.Integer(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("care_messages_on", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("urgent_alerts_on", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("joined_at", sa.String(length=27), nullable=False),
        sa.Column("removed_at", sa.String(length=27), nullable=True),
        sa.Column("removed_by", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["removed_by"], ["users.id"], name=op.f("fk_users_removed_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("telegram_user_id", name=op.f("uq_users_telegram_user_id")),
    )
    op.create_table(
        "art_assets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("style_version", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("path", sa.Text(), nullable=True),
        sa.Column("sha256", sa.Text(), nullable=True),
        sa.Column("prompt_hash", sa.Text(), nullable=False),
        sa.Column("cost_usd", sa.Text(), nullable=False),
        sa.Column("telegram_file_id", sa.Text(), nullable=True),
        sa.Column("created_at", sa.String(length=27), nullable=False),
        sa.Column("decided_by", sa.Integer(), nullable=True),
        sa.Column("decided_at", sa.String(length=27), nullable=True),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["users.id"], name=op.f("fk_art_assets_decided_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_art_assets")),
        sa.UniqueConstraint("key", "version", name=op.f("uq_art_assets_key_version")),
    )
    op.create_index(
        "uq_art_assets_pending",
        "art_assets",
        ["key"],
        unique=True,
        sqlite_where=sa.text("state = 'pending'"),
    )

    op.create_table(
        "heatmaps",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("room_id", sa.Integer(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("rerun_queued", sa.Boolean(), nullable=False),
        sa.Column("result", sa.LargeBinary(), nullable=True),
        sa.Column("requested_at", sa.String(length=27), nullable=False),
        sa.Column("started_at", sa.String(length=27), nullable=True),
        sa.Column("finished_at", sa.String(length=27), nullable=True),
        sa.ForeignKeyConstraint(
            ["room_id"], ["rooms.id"], name=op.f("fk_heatmaps_room_id_rooms"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_heatmaps")),
        sa.UniqueConstraint("room_id", "key", name=op.f("uq_heatmaps_room_id_key")),
    )
    op.create_table(
        "household",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("care_round_time", sa.String(length=5), nullable=False),
        sa.Column("evening_reminder_time", sa.String(length=5), nullable=False),
        sa.Column("quiet_hours_start", sa.String(length=5), nullable=False),
        sa.Column("quiet_hours_end", sa.String(length=5), nullable=False),
        sa.Column("routine_cutoff_time", sa.String(length=5), nullable=False),
        sa.Column("evaluation_time", sa.String(length=5), nullable=False),
        sa.Column("preferred_care_days", sa.Text(), nullable=False),
        sa.Column("quiet_week_note_on", sa.Boolean(), nullable=False),
        sa.Column("plantnet_on", sa.Boolean(), nullable=False),
        sa.Column("art_on", sa.Boolean(), nullable=False),
        sa.Column("spend_soft_threshold_usd", sa.Text(), nullable=True),
        sa.Column("location_id", sa.Integer(), nullable=True),
        sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("updated_at", sa.String(length=27), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_household_single_row")),
        sa.ForeignKeyConstraint(
            ["location_id"],
            ["locations.id"],
            name=op.f("fk_household_location_id_locations"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_household")),
    )
    op.create_table(
        "invites",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("code_hash", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(length=27), nullable=False),
        sa.Column("expires_at", sa.String(length=27), nullable=False),
        sa.Column("used_at", sa.String(length=27), nullable=True),
        sa.Column("used_by", sa.Integer(), nullable=True),
        sa.Column("revoked_at", sa.String(length=27), nullable=True),
        sa.Column("revoked_by", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_invites_created_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["revoked_by"], ["users.id"], name=op.f("fk_invites_revoked_by_users")
        ),
        sa.ForeignKeyConstraint(["used_by"], ["users.id"], name=op.f("fk_invites_used_by_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invites")),
        sa.UniqueConstraint("code_hash", name=op.f("uq_invites_code_hash")),
    )
    op.create_table(
        "light_monthly",
        sa.Column("geometry_hash", sa.Text(), nullable=False),
        sa.Column("location_id", sa.Integer(), nullable=False),
        sa.Column("archive_revision", sa.Integer(), nullable=False),
        sa.Column("model_key", sa.Text(), nullable=False),
        sa.Column("months", sa.Text(), nullable=False),
        sa.Column("computed_at", sa.String(length=27), nullable=False),
        sa.ForeignKeyConstraint(
            ["location_id"],
            ["locations.id"],
            name=op.f("fk_light_monthly_location_id_locations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "geometry_hash",
            "location_id",
            "archive_revision",
            "model_key",
            name=op.f("pk_light_monthly"),
        ),
    )
    op.create_table(
        "plants",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("nickname", sa.Text(), nullable=False),
        sa.Column("species_key", sa.Text(), nullable=True),
        sa.Column("species_name", sa.Text(), nullable=True),
        sa.Column("species_confidence", sa.Double(), nullable=True),
        sa.Column("species_confirmed", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("medium", sa.Text(), server_default="unknown", nullable=False),
        sa.Column("pot_size", sa.Text(), server_default="unknown", nullable=False),
        sa.Column("pot_diameter_cm", sa.Double(), nullable=True),
        sa.Column("pot_material", sa.Text(), server_default="unknown", nullable=False),
        sa.Column("drainage", sa.Text(), server_default="unknown", nullable=False),
        sa.Column("saucer", sa.Boolean(), nullable=True),
        sa.Column("near_radiator", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("outdoor", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("rain_exposed", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("status", sa.Text(), server_default="healthy", nullable=False),
        sa.Column("new_to_home_on", sa.String(length=10), nullable=True),
        sa.Column("added_by", sa.Integer(), nullable=False),
        sa.Column("added_at", sa.String(length=27), nullable=False),
        sa.Column("archived_at", sa.String(length=27), nullable=True),
        sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("care_state_revision", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.ForeignKeyConstraint(["added_by"], ["users.id"], name=op.f("fk_plants_added_by_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_plants")),
    )
    op.create_table(
        "room_light_tables",
        sa.Column("geometry_hash", sa.Text(), nullable=False),
        sa.Column("model_key", sa.Text(), nullable=False),
        sa.Column("room_id", sa.Integer(), nullable=True),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("built_at", sa.String(length=27), nullable=False),
        sa.ForeignKeyConstraint(
            ["room_id"],
            ["rooms.id"],
            name=op.f("fk_room_light_tables_room_id_rooms"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("geometry_hash", "model_key", name=op.f("pk_room_light_tables")),
    )
    op.create_table(
        "sun_positions",
        sa.Column("location_id", sa.Integer(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("scheme", sa.Text(), nullable=False),
        sa.Column("model_version", sa.Text(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.String(length=27), nullable=False),
        sa.ForeignKeyConstraint(
            ["location_id"],
            ["locations.id"],
            name=op.f("fk_sun_positions_location_id_locations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "location_id", "year", "scheme", "model_version", name=op.f("pk_sun_positions")
        ),
    )
    op.create_table(
        "weather_archive_hourly",
        sa.Column("location_id", sa.Integer(), nullable=False),
        sa.Column("hour_end", sa.String(length=27), nullable=False),
        sa.Column("beam_horizontal", sa.Double(), nullable=False),
        sa.Column("dni", sa.Double(), nullable=False),
        sa.Column("dhi", sa.Double(), nullable=False),
        sa.Column("ghi", sa.Double(), nullable=False),
        sa.Column("temperature_c", sa.Double(), nullable=True),
        sa.Column("snow_depth_m", sa.Double(), nullable=True),
        sa.ForeignKeyConstraint(
            ["location_id"],
            ["locations.id"],
            name=op.f("fk_weather_archive_hourly_location_id_locations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("location_id", "hour_end", name=op.f("pk_weather_archive_hourly")),
    )
    op.create_table(
        "weather_hourly",
        sa.Column("location_id", sa.Integer(), nullable=False),
        sa.Column("hour_end", sa.String(length=27), nullable=False),
        sa.Column("is_forecast", sa.Boolean(), nullable=False),
        sa.Column("fetched_at", sa.String(length=27), nullable=False),
        sa.Column("direct_radiation", sa.Double(), nullable=True),
        sa.Column("direct_normal_irradiance", sa.Double(), nullable=True),
        sa.Column("diffuse_radiation", sa.Double(), nullable=True),
        sa.Column("shortwave_radiation", sa.Double(), nullable=True),
        sa.Column("cloud_cover", sa.Double(), nullable=True),
        sa.Column("temperature_c", sa.Double(), nullable=True),
        sa.Column("relative_humidity", sa.Double(), nullable=True),
        sa.Column("precipitation_mm", sa.Double(), nullable=True),
        sa.Column("wind_speed_ms", sa.Double(), nullable=True),
        sa.Column("wind_gusts_ms", sa.Double(), nullable=True),
        sa.Column("snow_depth_m", sa.Double(), nullable=True),
        sa.ForeignKeyConstraint(
            ["location_id"],
            ["locations.id"],
            name=op.f("fk_weather_hourly_location_id_locations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("location_id", "hour_end", name=op.f("pk_weather_hourly")),
    )
    op.create_table(
        "windows",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("room_id", sa.Integer(), nullable=False),
        sa.Column("wall", sa.Text(), nullable=False),
        sa.Column("offset_m", sa.Double(), nullable=False),
        sa.Column("width_m", sa.Double(), nullable=False),
        sa.Column("height_m", sa.Double(), nullable=False),
        sa.Column("sill_m", sa.Double(), nullable=False),
        sa.Column("reveal_depth_m", sa.Double(), server_default=sa.text("(0.2)"), nullable=False),
        sa.Column("glazing", sa.Text(), server_default="double", nullable=False),
        sa.Column("glazed_fraction", sa.Double(), server_default=sa.text("(0.75)"), nullable=False),
        sa.Column("opens_for_airing", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("obstruction", sa.Text(), nullable=False),
        sa.Column("overhang_depth_m", sa.Double(), nullable=True),
        sa.Column("overhang_height_m", sa.Double(), nullable=True),
        sa.ForeignKeyConstraint(
            ["room_id"], ["rooms.id"], name=op.f("fk_windows_room_id_rooms"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_windows")),
    )
    op.create_table(
        "analyses",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("cache_key", sa.Text(), nullable=False),
        sa.Column("route", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("served_model", sa.Text(), nullable=False),
        sa.Column("effort", sa.Text(), nullable=False),
        sa.Column("prompt_version_shared", sa.Text(), nullable=False),
        sa.Column("prompt_version_route", sa.Text(), nullable=False),
        sa.Column("schema_hash", sa.Text(), nullable=False),
        sa.Column("image_hashes", sa.Text(), nullable=False),
        sa.Column("caption_hash", sa.Text(), nullable=True),
        sa.Column("extra_key", sa.Text(), nullable=True),
        sa.Column("plant_id", sa.Integer(), nullable=True),
        sa.Column("plant_revision", sa.Integer(), nullable=True),
        sa.Column("result", sa.Text(), nullable=False),
        sa.Column("applied", sa.Boolean(), nullable=False),
        sa.Column("superseded", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.String(length=27), nullable=False),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_analyses_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_analyses")),
        sa.UniqueConstraint("cache_key", name=op.f("uq_analyses_cache_key")),
    )
    op.create_index("ix_analyses_plant_id", "analyses", ["plant_id"], unique=False)

    op.create_table(
        "conversations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("member_id", sa.Integer(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=True),
        sa.Column("rolling_summary", sa.Text(), nullable=True),
        sa.Column("summary_updated_at", sa.String(length=27), nullable=True),
        sa.Column("session_id", sa.Text(), nullable=True),
        sa.Column("session", sa.Text(), nullable=True),
        sa.Column("last_activity_at", sa.String(length=27), nullable=True),
        sa.Column("created_at", sa.String(length=27), nullable=False),
        sa.ForeignKeyConstraint(
            ["member_id"], ["users.id"], name=op.f("fk_conversations_member_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_conversations_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conversations")),
    )
    op.create_index(
        "uq_conversations_general",
        "conversations",
        ["member_id"],
        unique=True,
        sqlite_where=sa.text("plant_id IS NULL"),
    )
    op.create_index(
        "uq_conversations_member_plant",
        "conversations",
        ["member_id", "plant_id"],
        unique=True,
        sqlite_where=sa.text("plant_id IS NOT NULL"),
    )

    op.create_table(
        "decisions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=False),
        sa.Column("local_date", sa.String(length=10), nullable=False),
        sa.Column("made_at", sa.String(length=27), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("proposed_action", sa.Text(), nullable=True),
        sa.Column("due_on", sa.String(length=10), nullable=False),
        sa.Column("urgency", sa.Text(), nullable=False),
        sa.Column("amount_ml", sa.Integer(), nullable=True),
        sa.Column("technique_hint", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Double(), nullable=True),
        sa.Column("review_on", sa.String(length=10), nullable=False),
        sa.Column("extra_tasks", sa.Text(), nullable=False),
        sa.Column("status_suggestion", sa.Text(), nullable=True),
        sa.Column("question", sa.Text(), nullable=True),
        sa.Column("input_hash", sa.Text(), nullable=False),
        sa.Column("plant_revision", sa.Integer(), nullable=False),
        sa.Column("care_state_revision", sa.Integer(), nullable=False),
        sa.Column("guard_overrides", sa.Text(), nullable=False),
        sa.Column("clamped_fields", sa.Text(), nullable=False),
        sa.Column("failure_kind", sa.Text(), nullable=True),
        sa.Column("superseded_at", sa.String(length=27), nullable=True),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_decisions_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_decisions")),
    )
    op.create_index(
        "ix_decisions_plant_id_local_date", "decisions", ["plant_id", "local_date"], unique=False
    )

    op.create_table(
        "dossiers",
        sa.Column("plant_id", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("text_hash", sa.Text(), nullable=False),
        sa.Column("standing_instructions", sa.Text(), nullable=True),
        sa.Column("health_digest", sa.Text(), nullable=True),
        sa.Column("inputs_hash", sa.Text(), nullable=False),
        sa.Column("built_at", sa.String(length=27), nullable=False),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_dossiers_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("plant_id", name=op.f("pk_dossiers")),
    )
    op.create_table(
        "environment_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("amount_mm", sa.Double(), nullable=True),
        sa.Column("period_start", sa.String(length=27), nullable=False),
        sa.Column("period_end", sa.String(length=27), nullable=False),
        sa.Column("happened_at", sa.String(length=27), nullable=False),
        sa.Column("recorded_at", sa.String(length=27), nullable=False),
        sa.Column("dedupe_key", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_environment_events_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_environment_events")),
        sa.UniqueConstraint("dedupe_key", name=op.f("uq_environment_events_dedupe_key")),
    )
    op.create_table(
        "evaluation_progress",
        sa.Column("local_date", sa.String(length=10), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("updated_at", sa.String(length=27), nullable=False),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_evaluation_progress_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("local_date", "plant_id", name=op.f("pk_evaluation_progress")),
    )
    op.create_table(
        "light_daily",
        sa.Column("plant_id", sa.Integer(), nullable=False),
        sa.Column("local_date", sa.String(length=10), nullable=False),
        sa.Column("dli_level", sa.Double(), nullable=False),
        sa.Column("dli_tilted", sa.Double(), nullable=False),
        sa.Column("beam", sa.Double(), nullable=False),
        sa.Column("sky", sa.Double(), nullable=False),
        sa.Column("ground", sa.Double(), nullable=False),
        sa.Column("reflected", sa.Double(), nullable=False),
        sa.Column("direct_sun_hours", sa.Double(), nullable=False),
        sa.Column("peak_umol", sa.Double(), nullable=False),
        sa.Column("exceedance", sa.Text(), nullable=False),
        sa.Column("geometry_hashes", sa.Text(), nullable=False),
        sa.Column("model_key", sa.Text(), nullable=False),
        sa.Column("computed_at", sa.String(length=27), nullable=False),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_light_daily_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("plant_id", "local_date", name=op.f("pk_light_daily")),
    )
    op.create_table(
        "light_tables",
        sa.Column("geometry_hash", sa.Text(), nullable=False),
        sa.Column("model_key", sa.Text(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=True),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("built_at", sa.String(length=27), nullable=False),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_light_tables_plant_id_plants"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("geometry_hash", "model_key", name=op.f("pk_light_tables")),
    )
    op.create_table(
        "message_plants",
        sa.Column("chat_id", sa.Integer(), nullable=False),
        sa.Column("message_id", sa.Integer(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=False),
        sa.Column("recorded_at", sa.String(length=27), nullable=False),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_message_plants_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("chat_id", "message_id", name=op.f("pk_message_plants")),
    )
    op.create_table(
        "notes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("member_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(length=27), nullable=False),
        sa.ForeignKeyConstraint(["member_id"], ["users.id"], name=op.f("fk_notes_member_id_users")),
        sa.ForeignKeyConstraint(
            ["plant_id"], ["plants.id"], name=op.f("fk_notes_plant_id_plants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notes")),
    )
    op.create_table(
        "nudges",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("local_date", sa.String(length=10), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("release_at", sa.String(length=27), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        sa.Column("acknowledged_at", sa.String(length=27), nullable=True),
        sa.Column("acknowledged_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.String(length=27), nullable=False),
        sa.ForeignKeyConstraint(
            ["acknowledged_by"], ["users.id"], name=op.f("fk_nudges_acknowledged_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["plant_id"], ["plants.id"], name=op.f("fk_nudges_plant_id_plants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_nudges")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_nudges_idempotency_key")),
    )
    op.create_table(
        "photo_attachments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=True),
        sa.Column("blob_id", sa.Integer(), nullable=False),
        sa.Column("attached_at", sa.String(length=27), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("album_id", sa.Text(), nullable=True),
        sa.Column("view_type", sa.Text(), server_default="unknown", nullable=False),
        sa.Column("operation_id", sa.Text(), nullable=True),
        sa.Column("uploader_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["blob_id"],
            ["photo_blobs.id"],
            name=op.f("fk_photo_attachments_blob_id_photo_blobs"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_photo_attachments_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["uploader_id"], ["users.id"], name=op.f("fk_photo_attachments_uploader_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_photo_attachments")),
        sa.UniqueConstraint("operation_id", name=op.f("uq_photo_attachments_operation_id")),
    )
    op.create_table(
        "plant_facts",
        sa.Column("plant_id", sa.Integer(), nullable=False),
        sa.Column("fact", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.String(length=27), nullable=False),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_plant_facts_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("plant_id", "fact", name=op.f("pk_plant_facts")),
    )
    op.create_table(
        "plant_placements",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=False),
        sa.Column("room_id", sa.Integer(), nullable=False),
        sa.Column("x_m", sa.Double(), nullable=True),
        sa.Column("y_m", sa.Double(), nullable=True),
        sa.Column("canopy_height_m", sa.Double(), nullable=False),
        sa.Column("height_preset", sa.Text(), nullable=False),
        sa.Column("height_source", sa.Text(), nullable=False),
        sa.Column("canopy_width_m", sa.Double(), nullable=True),
        sa.Column("window_id", sa.Integer(), nullable=True),
        sa.Column("spot_distance", sa.Text(), nullable=True),
        sa.Column("spot_side", sa.Text(), nullable=True),
        sa.Column("effective_from", sa.String(length=27), nullable=False),
        sa.Column("recorded_at", sa.String(length=27), nullable=False),
        sa.Column("recorded_by", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_plant_placements_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by"], ["users.id"], name=op.f("fk_plant_placements_recorded_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["room_id"], ["rooms.id"], name=op.f("fk_plant_placements_room_id_rooms")
        ),
        sa.ForeignKeyConstraint(
            ["window_id"],
            ["windows.id"],
            name=op.f("fk_plant_placements_window_id_windows"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_plant_placements")),
    )
    op.create_index(
        "ix_plant_placements_plant_id_effective_from",
        "plant_placements",
        ["plant_id", "effective_from"],
        unique=False,
    )

    op.create_table(
        "symptoms",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("observed_at", sa.String(length=27), nullable=False),
        sa.Column("recorded_at", sa.String(length=27), nullable=False),
        sa.Column("member_id", sa.Integer(), nullable=False),
        sa.Column("closed_at", sa.String(length=27), nullable=True),
        sa.Column("closed_recorded_at", sa.String(length=27), nullable=True),
        sa.Column("closed_by", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["closed_by"], ["users.id"], name=op.f("fk_symptoms_closed_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["member_id"], ["users.id"], name=op.f("fk_symptoms_member_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_symptoms_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_symptoms")),
    )
    op.create_table(
        "task_occurrences",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("due_on", sa.String(length=10), nullable=False),
        sa.Column("earliest_on", sa.String(length=10), nullable=False),
        sa.Column("latest_on", sa.String(length=10), nullable=False),
        sa.Column("original_latest_on", sa.String(length=10), nullable=False),
        sa.Column("snoozed_until", sa.String(length=10), nullable=True),
        sa.Column("source_ref", sa.Text(), nullable=True),
        sa.Column("observation", sa.Text(), nullable=True),
        sa.Column("payload", sa.Text(), nullable=True),
        sa.Column("issue_key", sa.Text(), nullable=True),
        sa.Column("predecessor_id", sa.Integer(), nullable=True),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(length=27), nullable=False),
        sa.Column("created_by_kind", sa.Text(), nullable=False),
        sa.Column("resolved_at", sa.String(length=27), nullable=True),
        sa.Column("resolved_by", sa.Integer(), nullable=True),
        sa.Column("resolved_via", sa.Text(), nullable=True),
        sa.Column("response", sa.Text(), nullable=True),
        sa.Column("resolved_record", sa.Text(), nullable=True),
        sa.Column("batch_id", sa.Text(), nullable=True),
        sa.Column("claimant_id", sa.Integer(), nullable=True),
        sa.Column("claimed_at", sa.String(length=27), nullable=True),
        sa.Column("claim_expires_at", sa.String(length=27), nullable=True),
        sa.Column("claim_state", sa.Text(), nullable=True),
        sa.Column("cancelled_by", sa.Integer(), nullable=True),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["cancelled_by"], ["users.id"], name=op.f("fk_task_occurrences_cancelled_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["claimant_id"], ["users.id"], name=op.f("fk_task_occurrences_claimant_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_task_occurrences_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["predecessor_id"],
            ["task_occurrences.id"],
            name=op.f("fk_task_occurrences_predecessor_id_task_occurrences"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by"], ["users.id"], name=op.f("fk_task_occurrences_resolved_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_task_occurrences")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_task_occurrences_idempotency_key")),
    )
    op.create_index(
        "ix_task_occurrences_plant_id_state",
        "task_occurrences",
        ["plant_id", "state"],
        unique=False,
    )

    op.create_table(
        "ai_calls",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("route", sa.Text(), nullable=False),
        sa.Column("requested_model", sa.Text(), nullable=False),
        sa.Column("served_model", sa.Text(), nullable=True),
        sa.Column("fallback_served", sa.Boolean(), nullable=False),
        sa.Column("effort", sa.Text(), nullable=False),
        sa.Column("is_batch", sa.Boolean(), nullable=False),
        sa.Column("batch_custom_id", sa.Text(), nullable=True),
        sa.Column("prompt_version_shared", sa.Text(), nullable=False),
        sa.Column("prompt_version_route", sa.Text(), nullable=False),
        sa.Column("schema_hash", sa.Text(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cache_write_5m_tokens", sa.Integer(), nullable=False),
        sa.Column("cache_write_1h_tokens", sa.Integer(), nullable=False),
        sa.Column("cache_read_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_micros", sa.Integer(), nullable=False),
        sa.Column("cost_unknown", sa.Boolean(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("ttft_ms", sa.Integer(), nullable=True),
        sa.Column("stop_reason", sa.Text(), nullable=True),
        sa.Column("refusal_category", sa.Text(), nullable=True),
        sa.Column("error_kind", sa.Text(), nullable=True),
        sa.Column("response_id", sa.Text(), nullable=True),
        sa.Column("clamped_fields", sa.Text(), nullable=False),
        sa.Column("diagnostics", sa.Text(), nullable=True),
        sa.Column("plant_id", sa.Integer(), nullable=True),
        sa.Column("member_id", sa.Integer(), nullable=True),
        sa.Column("conversation_id", sa.Integer(), nullable=True),
        sa.Column("session_id", sa.Text(), nullable=True),
        sa.Column("started_at", sa.String(length=27), nullable=False),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_ai_calls_conversation_id_conversations"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["member_id"],
            ["users.id"],
            name=op.f("fk_ai_calls_member_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_ai_calls_plant_id_plants"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_calls")),
    )
    op.create_index(
        "ix_ai_calls_route_started_at", "ai_calls", ["route", "started_at"], unique=False
    )
    op.create_index("ix_ai_calls_started_at", "ai_calls", ["started_at"], unique=False)

    op.create_table(
        "care_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("happened_at", sa.String(length=27), nullable=False),
        sa.Column("recorded_at", sa.String(length=27), nullable=False),
        sa.Column("approximate", sa.Boolean(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column("member_id", sa.Integer(), nullable=False),
        sa.Column("recorded_by", sa.Integer(), nullable=False),
        sa.Column("occurrence_id", sa.Integer(), nullable=True),
        sa.Column("batch_id", sa.Text(), nullable=True),
        sa.Column("amount_ml", sa.Integer(), nullable=True),
        sa.Column("strength", sa.Text(), nullable=True),
        sa.Column("check_result", sa.Text(), nullable=True),
        sa.Column("operation_id", sa.Text(), nullable=True),
        sa.Column("voided_at", sa.String(length=27), nullable=True),
        sa.Column("voided_by", sa.Integer(), nullable=True),
        sa.Column("void_reason", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["member_id"], ["users.id"], name=op.f("fk_care_events_member_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["occurrence_id"],
            ["task_occurrences.id"],
            name=op.f("fk_care_events_occurrence_id_task_occurrences"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_care_events_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by"], ["users.id"], name=op.f("fk_care_events_recorded_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["voided_by"], ["users.id"], name=op.f("fk_care_events_voided_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_care_events")),
        sa.UniqueConstraint("operation_id", name=op.f("uq_care_events_operation_id")),
    )
    op.create_index(
        "ix_care_events_plant_id_happened_at",
        "care_events",
        ["plant_id", "happened_at"],
        unique=False,
    )

    op.create_table(
        "chat_suggestions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("conversation_id", sa.Integer(), nullable=False),
        sa.Column("member_id", sa.Integer(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(length=27), nullable=False),
        sa.Column("resolved_at", sa.String(length=27), nullable=True),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_chat_suggestions_conversation_id_conversations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["member_id"], ["users.id"], name=op.f("fk_chat_suggestions_member_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_chat_suggestions_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_suggestions")),
    )
    op.create_table(
        "deliveries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("nudge_id", sa.Integer(), nullable=False),
        sa.Column("member_id", sa.Integer(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("last_attempt_at", sa.String(length=27), nullable=True),
        sa.Column("sent_at", sa.String(length=27), nullable=True),
        sa.ForeignKeyConstraint(
            ["member_id"], ["users.id"], name=op.f("fk_deliveries_member_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["nudge_id"],
            ["nudges.id"],
            name=op.f("fk_deliveries_nudge_id_nudges"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_deliveries")),
        sa.UniqueConstraint("nudge_id", "member_id", name=op.f("uq_deliveries_nudge_id_member_id")),
    )
    op.create_table(
        "diagnoses",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=False),
        sa.Column("analysis_id", sa.Integer(), nullable=True),
        sa.Column("issue_key", sa.Text(), nullable=False),
        sa.Column("pest_type", sa.Text(), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("suggested_status", sa.Text(), nullable=True),
        sa.Column("follow_up_due_on", sa.String(length=10), nullable=True),
        sa.Column("follow_up_observation", sa.Text(), nullable=True),
        sa.Column("recorded_at", sa.String(length=27), nullable=False),
        sa.Column("superseded_by", sa.Integer(), nullable=True),
        sa.Column("closed_at", sa.String(length=27), nullable=True),
        sa.ForeignKeyConstraint(
            ["analysis_id"],
            ["analyses.id"],
            name=op.f("fk_diagnoses_analysis_id_analyses"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_diagnoses_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["superseded_by"],
            ["diagnoses.id"],
            name=op.f("fk_diagnoses_superseded_by_diagnoses"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_diagnoses")),
    )
    op.create_table(
        "growth_entries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("happened_at", sa.String(length=27), nullable=False),
        sa.Column("recorded_at", sa.String(length=27), nullable=False),
        sa.Column("member_id", sa.Integer(), nullable=False),
        sa.Column("occurrence_id", sa.Integer(), nullable=True),
        sa.Column("operation_id", sa.Text(), nullable=True),
        sa.Column("voided_at", sa.String(length=27), nullable=True),
        sa.Column("voided_by", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["member_id"], ["users.id"], name=op.f("fk_growth_entries_member_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["occurrence_id"],
            ["task_occurrences.id"],
            name=op.f("fk_growth_entries_occurrence_id_task_occurrences"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_growth_entries_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["voided_by"], ["users.id"], name=op.f("fk_growth_entries_voided_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_growth_entries")),
        sa.UniqueConstraint("operation_id", name=op.f("uq_growth_entries_operation_id")),
    )
    op.create_table(
        "nudge_pages",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("nudge_id", sa.Integer(), nullable=False),
        sa.Column("member_id", sa.Integer(), nullable=False),
        sa.Column("page_no", sa.Integer(), nullable=False),
        sa.Column("chat_id", sa.Integer(), nullable=False),
        sa.Column("message_id", sa.Integer(), nullable=False),
        sa.Column("occurrence_ids", sa.Text(), nullable=False),
        sa.Column("sent_at", sa.String(length=27), nullable=False),
        sa.ForeignKeyConstraint(
            ["member_id"], ["users.id"], name=op.f("fk_nudge_pages_member_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["nudge_id"],
            ["nudges.id"],
            name=op.f("fk_nudge_pages_nudge_id_nudges"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_nudge_pages")),
        sa.UniqueConstraint(
            "nudge_id",
            "member_id",
            "page_no",
            name=op.f("uq_nudge_pages_nudge_id_member_id_page_no"),
        ),
    )
    op.create_index(
        "ix_nudge_pages_chat_id_message_id", "nudge_pages", ["chat_id", "message_id"], unique=False
    )

    op.create_table(
        "photo_comparisons",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=False),
        sa.Column("earlier_attachment_id", sa.Integer(), nullable=False),
        sa.Column("later_attachment_id", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=False),
        sa.Column("analysis_id", sa.Integer(), nullable=True),
        sa.Column("recorded_at", sa.String(length=27), nullable=False),
        sa.ForeignKeyConstraint(
            ["analysis_id"],
            ["analyses.id"],
            name=op.f("fk_photo_comparisons_analysis_id_analyses"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["earlier_attachment_id"],
            ["photo_attachments.id"],
            name=op.f("fk_photo_comparisons_earlier_attachment_id_photo_attachments"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["later_attachment_id"],
            ["photo_attachments.id"],
            name=op.f("fk_photo_comparisons_later_attachment_id_photo_attachments"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_photo_comparisons_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_photo_comparisons")),
    )
    op.create_table(
        "soil_readings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=False),
        sa.Column("check_kind", sa.Text(), nullable=False),
        sa.Column("level", sa.Text(), nullable=False),
        sa.Column("meaning", sa.Text(), nullable=False),
        sa.Column("ready", sa.Boolean(), nullable=False),
        sa.Column("meter_value", sa.Double(), nullable=True),
        sa.Column("happened_at", sa.String(length=27), nullable=False),
        sa.Column("recorded_at", sa.String(length=27), nullable=False),
        sa.Column("member_id", sa.Integer(), nullable=False),
        sa.Column("recorded_by", sa.Integer(), nullable=False),
        sa.Column("occurrence_id", sa.Integer(), nullable=True),
        sa.Column("operation_id", sa.Text(), nullable=True),
        sa.Column("voided_at", sa.String(length=27), nullable=True),
        sa.Column("voided_by", sa.Integer(), nullable=True),
        sa.Column("void_reason", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["member_id"], ["users.id"], name=op.f("fk_soil_readings_member_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["occurrence_id"],
            ["task_occurrences.id"],
            name=op.f("fk_soil_readings_occurrence_id_task_occurrences"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_soil_readings_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by"], ["users.id"], name=op.f("fk_soil_readings_recorded_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["voided_by"], ["users.id"], name=op.f("fk_soil_readings_voided_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_soil_readings")),
        sa.UniqueConstraint("operation_id", name=op.f("uq_soil_readings_operation_id")),
    )
    op.create_index(
        "ix_soil_readings_plant_id_happened_at",
        "soil_readings",
        ["plant_id", "happened_at"],
        unique=False,
    )

    op.create_table(
        "care_protocols",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("pest_type", sa.Text(), nullable=True),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("started_at", sa.String(length=27), nullable=False),
        sa.Column("ended_at", sa.String(length=27), nullable=True),
        sa.Column("data", sa.Text(), nullable=False),
        sa.Column("source_diagnosis_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_care_protocols_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_diagnosis_id"],
            ["diagnoses.id"],
            name=op.f("fk_care_protocols_source_diagnosis_id_diagnoses"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_care_protocols")),
    )
    op.create_table(
        "chat_messages",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("conversation_id", sa.Integer(), nullable=False),
        sa.Column("session_id", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("image_refs", sa.Text(), nullable=True),
        sa.Column("served_model", sa.Text(), nullable=True),
        sa.Column("refused", sa.Boolean(), nullable=False),
        sa.Column("replay", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("ai_call_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.String(length=27), nullable=False),
        sa.ForeignKeyConstraint(
            ["ai_call_id"],
            ["ai_calls.id"],
            name=op.f("fk_chat_messages_ai_call_id_ai_calls"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_chat_messages_conversation_id_conversations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_messages")),
    )
    op.create_table(
        "standing_risks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("trigger", sa.Text(), nullable=False),
        sa.Column("opened_at", sa.String(length=27), nullable=False),
        sa.Column("closed_at", sa.String(length=27), nullable=True),
        sa.Column("close_reason", sa.Text(), nullable=True),
        sa.Column("close_note", sa.Text(), nullable=True),
        sa.Column("closed_by", sa.Integer(), nullable=True),
        sa.Column("fix_occurrence_id", sa.Integer(), nullable=True),
        sa.Column("source_diagnosis_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["closed_by"], ["users.id"], name=op.f("fk_standing_risks_closed_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["fix_occurrence_id"],
            ["task_occurrences.id"],
            name=op.f("fk_standing_risks_fix_occurrence_id_task_occurrences"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_standing_risks_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_diagnosis_id"],
            ["diagnoses.id"],
            name=op.f("fk_standing_risks_source_diagnosis_id_diagnoses"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_standing_risks")),
    )
    op.create_index(
        "uq_standing_risks_open",
        "standing_risks",
        ["plant_id", "kind"],
        unique=True,
        sqlite_where=sa.text("closed_at IS NULL"),
    )

    op.create_table(
        "health_log",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plant_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("old_status", sa.Text(), nullable=True),
        sa.Column("new_status", sa.Text(), nullable=True),
        sa.Column("source", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("plan_kind", sa.Text(), nullable=True),
        sa.Column("payload", sa.Text(), nullable=True),
        sa.Column("diagnosis_id", sa.Integer(), nullable=True),
        sa.Column("protocol_id", sa.Integer(), nullable=True),
        sa.Column("actor_kind", sa.Text(), nullable=False),
        sa.Column("member_id", sa.Integer(), nullable=True),
        sa.Column("happened_at", sa.String(length=27), nullable=False),
        sa.Column("recorded_at", sa.String(length=27), nullable=False),
        sa.ForeignKeyConstraint(
            ["diagnosis_id"],
            ["diagnoses.id"],
            name=op.f("fk_health_log_diagnosis_id_diagnoses"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["member_id"], ["users.id"], name=op.f("fk_health_log_member_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["plant_id"],
            ["plants.id"],
            name=op.f("fk_health_log_plant_id_plants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["protocol_id"],
            ["care_protocols.id"],
            name=op.f("fk_health_log_protocol_id_care_protocols"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_health_log")),
    )


def downgrade() -> None:
    op.drop_table("health_log")
    op.drop_table("standing_risks")
    op.drop_table("chat_messages")
    op.drop_table("care_protocols")
    op.drop_table("soil_readings")
    op.drop_table("photo_comparisons")
    op.drop_table("nudge_pages")
    op.drop_table("growth_entries")
    op.drop_table("diagnoses")
    op.drop_table("deliveries")
    op.drop_table("chat_suggestions")
    op.drop_table("care_events")
    op.drop_table("ai_calls")
    op.drop_table("task_occurrences")
    op.drop_table("symptoms")
    op.drop_table("plant_placements")
    op.drop_table("plant_facts")
    op.drop_table("photo_attachments")
    op.drop_table("nudges")
    op.drop_table("notes")
    op.drop_table("message_plants")
    op.drop_table("light_tables")
    op.drop_table("light_daily")
    op.drop_table("evaluation_progress")
    op.drop_table("environment_events")
    op.drop_table("dossiers")
    op.drop_table("decisions")
    op.drop_table("conversations")
    op.drop_table("analyses")
    op.drop_table("windows")
    op.drop_table("weather_hourly")
    op.drop_table("weather_archive_hourly")
    op.drop_table("sun_positions")
    op.drop_table("room_light_tables")
    op.drop_table("plants")
    op.drop_table("light_monthly")
    op.drop_table("invites")
    op.drop_table("household")
    op.drop_table("heatmaps")
    op.drop_table("art_assets")
    op.drop_table("users")
    op.drop_table("species_synonyms")
    op.drop_table("species_profiles")
    op.drop_table("rooms")
    op.drop_table("render_cache")
    op.drop_table("photo_blobs")
    op.drop_table("operations")
    op.drop_table("locations")
    op.drop_table("job_runs")
    op.drop_table("fsm_state")

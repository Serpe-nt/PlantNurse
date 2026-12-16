"""Tables owned by ai (domain.md section 7). Only the ai package touches them with SQL."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from plantnurse.db.models.base import (
    CASCADE,
    SET_NULL,
    SQL_TRUE,
    SQL_ZERO,
    Base,
    fk,
)
from plantnurse.db.types import EnumText, JsonText
from plantnurse.domain import enums as e


class SpeciesProfileRow(Base):
    __tablename__ = "species_profiles"
    __table_args__ = (
        UniqueConstraint("species_key", "version"),
        Index(
            "uq_species_profiles_current",
            "species_key",
            unique=True,
            sqlite_where=text("is_current = 1"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    species_key: Mapped[str]
    version: Mapped[int]
    is_current: Mapped[bool]
    level: Mapped[e.ProfileLevel] = mapped_column(EnumText(e.ProfileLevel))
    source: Mapped[e.ProfileSource] = mapped_column(EnumText(e.ProfileSource))
    profile: Mapped[Any] = mapped_column(JsonText)  # the SpeciesProfile of ai-routes.md
    light_class: Mapped[e.LightClass] = mapped_column(EnumText(e.LightClass))
    sun_tolerance: Mapped[e.SunTolerance] = mapped_column(EnumText(e.SunTolerance))
    watering_sensitivity: Mapped[e.WateringSensitivity] = mapped_column(
        EnumText(e.WateringSensitivity)
    )
    reviewed: Mapped[bool]
    flags: Mapped[Any] = mapped_column(JsonText)
    prompt_version_shared: Mapped[str | None]
    prompt_version_route: Mapped[str | None]
    schema_hash: Mapped[str | None]
    model: Mapped[str | None]
    admin_note: Mapped[str | None]
    created_at: Mapped[datetime]
    superseded_at: Mapped[datetime | None]


class SpeciesSynonymRow(Base):
    __tablename__ = "species_synonyms"

    synonym: Mapped[str] = mapped_column(primary_key=True)
    species_key: Mapped[str]
    source: Mapped[str]


class AnalysisRow(Base):
    __tablename__ = "analyses"
    __table_args__ = (Index("ix_analyses_plant_id", "plant_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    cache_key: Mapped[str] = mapped_column(unique=True)
    route: Mapped[e.Route] = mapped_column(EnumText(e.Route))
    model: Mapped[str]
    served_model: Mapped[str]
    effort: Mapped[e.Effort] = mapped_column(EnumText(e.Effort))
    prompt_version_shared: Mapped[str]
    prompt_version_route: Mapped[str]
    schema_hash: Mapped[str]
    image_hashes: Mapped[Any] = mapped_column(JsonText)  # ordered
    caption_hash: Mapped[str | None]
    extra_key: Mapped[Any | None] = mapped_column(JsonText)
    plant_id: Mapped[int | None] = fk("plants.id", CASCADE)
    plant_revision: Mapped[int | None]
    result: Mapped[Any] = mapped_column(JsonText)
    applied: Mapped[bool]
    superseded: Mapped[bool]
    created_at: Mapped[datetime]


class DossierRow(Base):
    __tablename__ = "dossiers"

    plant_id: Mapped[int] = fk("plants.id", CASCADE, primary_key=True)
    text: Mapped[str]
    text_hash: Mapped[str]
    standing_instructions: Mapped[str | None]
    health_digest: Mapped[str | None]
    inputs_hash: Mapped[str]
    built_at: Mapped[datetime]


class ConversationRow(Base):
    """One per member per plant, and exactly one general conversation (no plant) per member."""

    __tablename__ = "conversations"
    __table_args__ = (
        Index(
            "uq_conversations_general",
            "member_id",
            unique=True,
            sqlite_where=text("plant_id IS NULL"),
        ),
        Index(
            "uq_conversations_member_plant",
            "member_id",
            "plant_id",
            unique=True,
            sqlite_where=text("plant_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = fk("users.id")
    plant_id: Mapped[int | None] = fk("plants.id", CASCADE)
    rolling_summary: Mapped[str | None]
    summary_updated_at: Mapped[datetime | None]
    session_id: Mapped[str | None]
    session: Mapped[Any | None] = mapped_column(JsonText)  # snapshot of A, R, B, S, opening G, ...
    last_activity_at: Mapped[datetime | None]
    created_at: Mapped[datetime]


class ChatMessageRow(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = fk("conversations.id", CASCADE)
    session_id: Mapped[str]
    role: Mapped[e.ChatRole] = mapped_column(EnumText(e.ChatRole))
    text: Mapped[str]
    image_refs: Mapped[Any | None] = mapped_column(JsonText)
    served_model: Mapped[str | None]
    refused: Mapped[bool]
    replay: Mapped[bool] = mapped_column(server_default=SQL_TRUE)
    ai_call_id: Mapped[int | None] = fk("ai_calls.id", SET_NULL)
    created_at: Mapped[datetime]


class ChatSuggestionRow(Base):
    __tablename__ = "chat_suggestions"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = fk("conversations.id", CASCADE)
    member_id: Mapped[int] = fk("users.id")
    plant_id: Mapped[int | None] = fk("plants.id", CASCADE)
    kind: Mapped[e.SuggestionKind] = mapped_column(EnumText(e.SuggestionKind))
    payload: Mapped[Any] = mapped_column(JsonText)
    fingerprint: Mapped[str]
    state: Mapped[e.SuggestionState] = mapped_column(EnumText(e.SuggestionState))
    created_at: Mapped[datetime]
    resolved_at: Mapped[datetime | None]


class TranslationRow(Base):
    """One English text in one language: queued (text None), translated, or failed (i18n.md section 5)."""

    __tablename__ = "translations"
    __table_args__ = (UniqueConstraint("language", "source_hash", "glossary_version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    language: Mapped[e.Language] = mapped_column(EnumText(e.Language))
    source_hash: Mapped[str]  # SHA-256 hex of the English text
    glossary_version: Mapped[int]
    source: Mapped[str]  # the English text
    text: Mapped[str | None]  # None while queued, and after it failed
    model: Mapped[str | None]
    attempts: Mapped[int] = mapped_column(server_default=SQL_ZERO)
    created_at: Mapped[datetime]
    translated_at: Mapped[datetime | None]


class AiCallRow(Base):
    __tablename__ = "ai_calls"
    __table_args__ = (
        Index("ix_ai_calls_started_at", "started_at"),
        Index("ix_ai_calls_route_started_at", "route", "started_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    route: Mapped[e.Route] = mapped_column(EnumText(e.Route))
    requested_model: Mapped[str]
    served_model: Mapped[str | None]
    fallback_served: Mapped[bool]
    effort: Mapped[e.Effort] = mapped_column(EnumText(e.Effort))
    is_batch: Mapped[bool]
    batch_custom_id: Mapped[str | None]
    prompt_version_shared: Mapped[str]
    prompt_version_route: Mapped[str]
    schema_hash: Mapped[str | None]
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    cache_write_5m_tokens: Mapped[int]
    cache_write_1h_tokens: Mapped[int]
    cache_read_tokens: Mapped[int]
    cost_micros: Mapped[int]
    cost_unknown: Mapped[bool]
    latency_ms: Mapped[int | None]
    ttft_ms: Mapped[int | None]
    stop_reason: Mapped[str | None]
    refusal_category: Mapped[str | None]
    error_kind: Mapped[str | None]
    response_id: Mapped[str | None]
    clamped_fields: Mapped[Any] = mapped_column(JsonText)
    diagnostics: Mapped[Any | None] = mapped_column(JsonText)
    plant_id: Mapped[int | None] = fk("plants.id", SET_NULL)
    member_id: Mapped[int | None] = fk("users.id", SET_NULL)
    conversation_id: Mapped[int | None] = fk("conversations.id", SET_NULL)
    session_id: Mapped[str | None]
    started_at: Mapped[datetime]

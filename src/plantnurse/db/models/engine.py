"""Tables owned by the engine (domain.md section 7). Only the engine package touches them with SQL."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from plantnurse.db.models.base import (
    CASCADE,
    SQL_ZERO,
    Base,
    fk,
)
from plantnurse.db.types import EnumText, JsonText
from plantnurse.domain import enums as e


class DecisionRow(Base):
    __tablename__ = "decisions"
    __table_args__ = (Index("ix_decisions_plant_id_local_date", "plant_id", "local_date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    plant_id: Mapped[int] = fk("plants.id", CASCADE)
    local_date: Mapped[date]  # the date it was made for
    made_at: Mapped[datetime]
    source: Mapped[e.DecisionSource] = mapped_column(EnumText(e.DecisionSource))
    action: Mapped[e.DecisionAction] = mapped_column(EnumText(e.DecisionAction))  # after guards
    proposed_action: Mapped[e.DecisionAction | None] = mapped_column(
        EnumText(e.DecisionAction)
    )  # before guards
    due_on: Mapped[date]
    urgency: Mapped[e.Urgency] = mapped_column(EnumText(e.Urgency))
    amount_ml: Mapped[int | None]
    technique_hint: Mapped[str | None]
    reason: Mapped[str]
    confidence: Mapped[float | None]
    review_on: Mapped[date]
    extra_tasks: Mapped[Any] = mapped_column(JsonText)
    status_suggestion: Mapped[e.PlantStatus | None] = mapped_column(EnumText(e.PlantStatus))
    question: Mapped[str | None]
    input_hash: Mapped[str]
    plant_revision: Mapped[int]
    care_state_revision: Mapped[int]
    guard_overrides: Mapped[Any] = mapped_column(JsonText)
    clamped_fields: Mapped[Any] = mapped_column(JsonText)
    failure_kind: Mapped[str | None]
    superseded_at: Mapped[datetime | None]


class EvaluationProgressRow(Base):
    __tablename__ = "evaluation_progress"

    local_date: Mapped[date] = mapped_column(primary_key=True)
    plant_id: Mapped[int] = fk("plants.id", CASCADE, primary_key=True)
    state: Mapped[e.EvalState] = mapped_column(EnumText(e.EvalState))
    attempts: Mapped[int] = mapped_column(server_default=SQL_ZERO)
    updated_at: Mapped[datetime]


class JobRunRow(Base):
    __tablename__ = "job_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    job: Mapped[str]
    run_key: Mapped[str] = mapped_column(unique=True)
    scheduled_for: Mapped[datetime]
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]
    # A JobOutcome (plantnurse.container): resolved lazily, see EnumText.
    outcome: Mapped[Any] = mapped_column(EnumText("plantnurse.container:JobOutcome"))
    attempts: Mapped[int] = mapped_column(server_default=SQL_ZERO)
    note: Mapped[str | None]


class NudgeRow(Base):
    """One row per logical message; the per-recipient state is in deliveries and nudge_pages."""

    __tablename__ = "nudges"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[e.NudgeKind] = mapped_column(EnumText(e.NudgeKind))
    local_date: Mapped[date]
    idempotency_key: Mapped[str] = mapped_column(unique=True)
    plant_id: Mapped[int | None] = fk("plants.id", CASCADE)  # single-plant alerts, claim questions
    content: Mapped[Any] = mapped_column(JsonText)
    release_at: Mapped[datetime]
    state: Mapped[e.NudgeState] = mapped_column(EnumText(e.NudgeState))
    cancel_reason: Mapped[e.DeliveryReason | None] = mapped_column(EnumText(e.DeliveryReason))
    acknowledged_at: Mapped[datetime | None]
    acknowledged_by: Mapped[int | None] = fk("users.id")
    created_at: Mapped[datetime]


class NudgePageRow(Base):
    """A sent page of a nudge for one recipient; only sent pages are recorded."""

    __tablename__ = "nudge_pages"
    __table_args__ = (
        UniqueConstraint("nudge_id", "member_id", "page_no"),
        Index("ix_nudge_pages_chat_id_message_id", "chat_id", "message_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    nudge_id: Mapped[int] = fk("nudges.id", CASCADE)
    member_id: Mapped[int] = fk("users.id")
    page_no: Mapped[int]
    chat_id: Mapped[int]
    message_id: Mapped[int]
    occurrence_ids: Mapped[Any] = mapped_column(JsonText)  # the item IDs pinned to this page
    sent_at: Mapped[datetime]


class DeliveryRow(Base):
    __tablename__ = "deliveries"
    __table_args__ = (UniqueConstraint("nudge_id", "member_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    nudge_id: Mapped[int] = fk("nudges.id", CASCADE)
    member_id: Mapped[int] = fk("users.id")
    state: Mapped[e.DeliveryState] = mapped_column(EnumText(e.DeliveryState))
    reason: Mapped[e.DeliveryReason | None] = mapped_column(EnumText(e.DeliveryReason))
    attempts: Mapped[int] = mapped_column(server_default=SQL_ZERO)
    last_attempt_at: Mapped[datetime | None]
    sent_at: Mapped[datetime | None]

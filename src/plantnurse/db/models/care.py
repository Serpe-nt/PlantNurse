"""Tables owned by care (domain.md section 7). Only the care package touches them with SQL."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Index, text
from sqlalchemy.orm import Mapped, mapped_column

from plantnurse.db.models.base import (
    CASCADE,
    SET_NULL,
    Base,
    fk,
)
from plantnurse.db.types import EnumText, JsonText
from plantnurse.domain import enums as e


class StandingRiskRow(Base):
    __tablename__ = "standing_risks"
    __table_args__ = (
        Index(
            "uq_standing_risks_open",
            "plant_id",
            "kind",
            unique=True,
            sqlite_where=text("closed_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    plant_id: Mapped[int] = fk("plants.id", CASCADE)
    kind: Mapped[e.StandingRiskKind] = mapped_column(EnumText(e.StandingRiskKind))
    trigger: Mapped[Any] = mapped_column(JsonText)  # the facts that opened it
    opened_at: Mapped[datetime]
    closed_at: Mapped[datetime | None]
    close_reason: Mapped[e.RiskCloseReason | None] = mapped_column(EnumText(e.RiskCloseReason))
    close_note: Mapped[str | None]  # the admin's dismissal reason
    closed_by: Mapped[int | None] = fk("users.id")
    fix_occurrence_id: Mapped[int | None] = fk("task_occurrences.id", SET_NULL)
    source_diagnosis_id: Mapped[int | None] = fk("diagnoses.id", SET_NULL)


class CareProtocolRow(Base):
    """Pest and recovery state; a recovery protocol is a rescue episode (its id is the episode_id)."""

    __tablename__ = "care_protocols"

    id: Mapped[int] = mapped_column(primary_key=True)
    plant_id: Mapped[int] = fk("plants.id", CASCADE)
    kind: Mapped[e.ProtocolKind] = mapped_column(EnumText(e.ProtocolKind))
    pest_type: Mapped[e.PestType | None] = mapped_column(EnumText(e.PestType))
    state: Mapped[e.ProtocolState] = mapped_column(EnumText(e.ProtocolState))
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime | None]
    data: Mapped[Any] = mapped_column(
        JsonText
    )  # rounds, inspections, stall clock, rescue plan, ...
    source_diagnosis_id: Mapped[int | None] = fk("diagnoses.id", SET_NULL)

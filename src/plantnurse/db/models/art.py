"""Tables owned by art (domain.md section 7). Only the art package touches them with SQL."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from plantnurse.db.models.base import (
    Base,
    fk,
)
from plantnurse.db.types import EnumText
from plantnurse.domain import enums as e


class ArtAssetRow(Base):
    __tablename__ = "art_assets"
    __table_args__ = (
        UniqueConstraint("key", "version"),
        Index(
            "uq_art_assets_pending",
            "key",
            unique=True,
            sqlite_where=text("state = 'pending'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str]
    version: Mapped[int]
    kind: Mapped[e.ArtKind] = mapped_column(EnumText(e.ArtKind))
    style_version: Mapped[str]
    state: Mapped[e.ArtState] = mapped_column(EnumText(e.ArtState))
    path: Mapped[str | None]  # relative to DATA_DIR; null for failed and rejected rows
    sha256: Mapped[str | None]
    prompt_hash: Mapped[str]
    cost_usd: Mapped[str]  # a decimal string
    telegram_file_id: Mapped[str | None]
    created_at: Mapped[datetime]
    decided_by: Mapped[int | None] = fk("users.id")
    decided_at: Mapped[datetime | None]

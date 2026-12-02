"""Tables owned by render (domain.md section 7). Only the render package touches them with SQL."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Integer, text
from sqlalchemy.orm import Mapped, mapped_column

from plantnurse.db.models.base import (
    Base,
)
from plantnurse.db.types import EnumText, JsonText
from plantnurse.domain import enums as e


class RenderCacheRow(Base):
    __tablename__ = "render_cache"

    key: Mapped[str] = mapped_column(primary_key=True)
    renderer: Mapped[e.RenderKind] = mapped_column(EnumText(e.RenderKind))
    path: Mapped[str]  # relative to DATA_DIR
    # A plain integer with no foreign key: the row outlives a purge until Render's plant_purged
    # subscriber removes it and its file.
    plant_id: Mapped[int | None] = mapped_column(Integer)
    attachment_ids: Mapped[Any] = mapped_column(JsonText, server_default=text("'[]'"))
    telegram_file_id: Mapped[str | None]
    created_at: Mapped[datetime]
    last_used_at: Mapped[datetime]

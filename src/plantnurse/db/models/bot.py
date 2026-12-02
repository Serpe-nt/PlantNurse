"""Tables owned by bot (domain.md section 7). Only the bot package touches them with SQL."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Index, text
from sqlalchemy.orm import Mapped, mapped_column

from plantnurse.db.models.base import (
    SQL_ZERO,
    Base,
)
from plantnurse.db.types import JsonText


class FsmStateRow(Base):
    """aiogram storage. Destinies: default (flow state), nav (screens, back stack), out (TelegramOut)."""

    __tablename__ = "fsm_state"
    __table_args__ = (Index("ix_fsm_state_chat_id", "chat_id"),)

    bot_id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(primary_key=True)
    thread_id: Mapped[int] = mapped_column(primary_key=True, server_default=SQL_ZERO)
    business_connection_id: Mapped[str] = mapped_column(primary_key=True, server_default=text("''"))
    destiny: Mapped[str] = mapped_column(primary_key=True)
    state: Mapped[str | None]
    data: Mapped[Any] = mapped_column(JsonText)
    updated_at: Mapped[datetime]

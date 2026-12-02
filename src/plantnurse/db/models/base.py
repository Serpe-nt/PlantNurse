"""Declarative base, naming convention, annotation map and column helpers.

`Mapped[datetime]` is a UTC instant, `Mapped[date]` a local day, `Mapped[time]` a local clock time,
`Mapped[str]` text; enums and JSON take an explicit `EnumText(X)` / `JsonText` column type.
"""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Any

from sqlalchemy import ForeignKey, Integer, MetaData, Text, text
from sqlalchemy.orm import DeclarativeBase, MappedColumn, mapped_column

from plantnurse.db.types import LocalDate, LocalTime, UtcDateTime

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {datetime: UtcDateTime, date: LocalDate, time: LocalTime, str: Text}


CASCADE = "CASCADE"
SET_NULL = "SET NULL"
SQL_TRUE = text("1")
SQL_FALSE = text("0")
SQL_ZERO = text("0")
SQL_ONE = text("1")


def fk(target: str, ondelete: str | None = None, **kwargs: Any) -> MappedColumn[Any]:
    """An integer foreign key column; nullability comes from the `Mapped[...]` annotation."""
    return mapped_column(Integer, ForeignKey(target, ondelete=ondelete), **kwargs)


__all__ = ["Base", "UtcDateTime"]

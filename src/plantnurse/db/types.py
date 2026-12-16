"""Column types: UTC instants, local dates and times, canonical JSON, enums stored as text."""

from __future__ import annotations

import importlib
import json
from datetime import UTC, date, datetime, time
from enum import Enum
from typing import Any

from sqlalchemy import String, Text
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator

from plantnurse.domain.canonical import canonical_json


class UtcDateTime(TypeDecorator[datetime]):
    """Aware UTC instants stored as fixed-width ISO text (sorts and compares correctly).

    Refuses naive datetimes on write; reads return aware UTC datetimes.
    """

    impl = String(27)
    cache_ok = True
    _FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> str | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("naive datetime refused: store aware UTC")
        return value.astimezone(UTC).strftime(self._FORMAT)

    def process_result_value(self, value: Any, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        # fromisoformat is about 40x faster than strptime; values are always written in _FORMAT
        return datetime.fromisoformat(value).astimezone(UTC)


class LocalDate(TypeDecorator[date]):
    """A household-local calendar day as `YYYY-MM-DD` text."""

    impl = String(10)
    cache_ok = True

    def process_bind_param(self, value: date | None, dialect: Dialect) -> str | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            raise ValueError("a date is required, not a datetime")
        return value.isoformat()

    def process_result_value(self, value: Any, dialect: Dialect) -> date | None:
        return None if value is None else date.fromisoformat(value)


class LocalTime(TypeDecorator[time]):
    """A local clock time as `HH:MM` text."""

    impl = String(5)
    cache_ok = True

    def process_bind_param(self, value: time | None, dialect: Dialect) -> str | None:
        if value is None:
            return None
        if value.tzinfo is not None or value.second or value.microsecond:
            raise ValueError("a naive HH:MM time is required")
        return value.strftime("%H:%M")

    def process_result_value(self, value: Any, dialect: Dialect) -> time | None:
        return None if value is None else time.fromisoformat(value)


class JsonText(TypeDecorator[Any]):
    """JSON stored as canonical JSON text (sorted keys, no whitespace). None is SQL NULL."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Dialect) -> str | None:
        return None if value is None else canonical_json(value).decode("utf-8")

    def process_result_value(self, value: Any, dialect: Dialect) -> Any:
        return None if value is None else json.loads(value)


class EnumText(TypeDecorator[Any]):
    """A StrEnum stored as its value in a text column (no database check constraint).

    `enum_cls` may be a "module:Name" path, resolved on first use, for an enum whose module cannot
    be imported while the table models load (JobOutcome).
    """

    impl = Text
    cache_ok = True

    def __init__(self, enum_cls: type[Enum] | str) -> None:
        super().__init__()
        self.enum_cls = enum_cls

    @property
    def _enum(self) -> type[Enum]:
        if isinstance(self.enum_cls, str):
            module, _, name = self.enum_cls.partition(":")
            resolved: type[Enum] = getattr(importlib.import_module(module), name)
            return resolved
        return self.enum_cls

    def process_bind_param(self, value: Any, dialect: Dialect) -> str | None:
        return None if value is None else str(self._enum(value).value)

    def process_result_value(self, value: Any, dialect: Dialect) -> Any:
        return None if value is None else self._enum(value)

"""Builds a valid instance of a DTO from its field types, for round-trip tests."""

from __future__ import annotations

import enum
import inspect
import types
import typing
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, get_args, get_origin

from pydantic import AwareDatetime, BaseModel

from plantnurse.domain.enums import TaskKind

NOW = datetime(2026, 3, 29, 9, 30, tzinfo=UTC)
OVERRIDES: dict[tuple[str, str], Any] = {("ExtraTask", "kind"): TaskKind.rotate}


def value_for(tp: Any, owner: str = "", field: str = "", pick: int = 0) -> Any:
    if (owner, field) in OVERRIDES:
        return OVERRIDES[owner, field]
    if hasattr(tp, "__supertype__"):  # NewType
        return value_for(tp.__supertype__)
    origin, args = get_origin(tp), get_args(tp)
    if origin is typing.Annotated:
        return value_for(args[0], owner, field, pick)
    if origin in (typing.Union, types.UnionType):
        members = [a for a in args if a is not type(None)]
        return value_for(members[pick % len(members)], owner, field)
    if origin is typing.Literal:
        return args[pick % len(args)]
    if origin is tuple:
        return (value_for(args[0], owner, field),)
    if origin is not None and issubclass(origin, typing.Mapping):
        return {"k": 1}
    if inspect.isclass(tp):
        if issubclass(tp, BaseModel):
            return sample(tp)
        if issubclass(tp, enum.Enum):
            return list(tp)[pick % len(tp)]
        simple: dict[Any, Any] = {
            bool: True,
            int: 3,
            float: 1.5,
            str: "x",
            bytes: b"x",
            datetime: NOW,
            AwareDatetime: NOW,
            date: date(2026, 3, 29),
            Decimal: Decimal("1.25"),
        }
        if tp in simple:
            return simple[tp]
    if tp is Any:
        return {"a": 1}
    raise TypeError(f"no sample for {tp!r} ({owner}.{field})")


def sample(model: type[BaseModel], pick: int = 0) -> Any:
    """pick chooses the member of every union and literal (0 is the first)."""
    data = {
        name: value_for(info.annotation, model.__name__, name, pick)
        for name, info in model.model_fields.items()
    }
    return model.model_validate(data)

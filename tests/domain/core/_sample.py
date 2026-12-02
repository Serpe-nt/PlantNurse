"""Builds a valid instance of any DTO from its field types, for round-trip tests."""

from __future__ import annotations

import enum
import inspect
import types
import typing
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Any, get_args, get_origin

from pydantic import AwareDatetime, BaseModel

from plantnurse.domain.enums import TaskKind

NOW = datetime(2026, 3, 29, 9, 30, tzinfo=UTC)
OVERRIDES: dict[tuple[str, str], Any] = {("ExtraTask", "kind"): TaskKind.rotate}


def value_for(tp: Any, owner: str = "", field: str = "") -> Any:
    if (owner, field) in OVERRIDES:
        return OVERRIDES[owner, field]
    if hasattr(tp, "__supertype__"):  # NewType
        return value_for(tp.__supertype__)
    origin = get_origin(tp)
    args = get_args(tp)
    if origin is typing.Annotated:
        return value_for(args[0], owner, field)
    if origin in (typing.Union, types.UnionType):
        members = [a for a in args if a is not type(None)]
        return value_for(members[0], owner, field)
    if origin is typing.Literal:
        return args[0]
    if origin is tuple:
        if len(args) == 2 and args[1] is Ellipsis:
            return (value_for(args[0], owner, field),)
        return tuple(value_for(a, owner, field) for a in args)
    if origin is not None and issubclass(origin, typing.Mapping):
        return {"k": value_for(args[1])}
    if inspect.isclass(tp):
        if issubclass(tp, BaseModel):
            return sample(tp)
        if issubclass(tp, enum.Enum):
            return next(iter(tp))
        if tp is bool:
            return True
        if tp is int:
            return 3
        if tp is float:
            return 1.5
        if tp is str:
            return "x"
        if tp is bytes:
            return b"x"
        if tp is datetime or tp is AwareDatetime:
            return NOW
        if tp is date:
            return date(2026, 3, 29)
        if tp is time:
            return time(8, 0)
        if tp is Decimal:
            return Decimal("1.25")
    if tp is Any:
        return {"a": 1}
    raise TypeError(f"no sample for {tp!r} ({owner}.{field})")


def sample(model: type[BaseModel]) -> Any:
    data = {
        name: value_for(info.annotation, model.__name__, name)
        for name, info in model.model_fields.items()
    }
    return model.model_validate(data)

"""Every DTO round-trips through JSON; the unions pick the right member back."""

from __future__ import annotations

import importlib
import inspect
from datetime import datetime
from typing import Any

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from plantnurse.events import Event
from tests.domain.core._contracts import MODULES
from tests.domain.core._sample import sample

MODS = list(MODULES.values())


def _models(module: str) -> list[type[BaseModel]]:
    mod = importlib.import_module(module)
    return [
        cls
        for _, cls in inspect.getmembers(mod, inspect.isclass)
        if issubclass(cls, BaseModel) and cls.__module__ == module
    ]


@pytest.mark.parametrize("module", MODS)
def test_every_model_round_trips_and_is_frozen(module: str) -> None:
    models = _models(module)
    assert len(models) >= 3
    for cls in models:
        m = sample(cls)
        assert cls.model_validate_json(m.model_dump_json()) == m, cls.__name__
        field = next(iter(cls.model_fields))
        with pytest.raises(ValidationError):
            setattr(m, field, getattr(m, field))


@pytest.mark.parametrize("module", MODS)
def test_naive_datetimes_are_refused(module: str) -> None:
    refused = 0
    for cls in _models(module):
        info = {
            n: i for n, i in cls.model_fields.items() if "datetime" in str(i.annotation).lower()
        }
        if not info:
            continue
        data = sample(cls).model_dump()
        name = next(iter(info))
        if not isinstance(data[name], datetime):
            continue
        data[name] = data[name].replace(tzinfo=None)
        with pytest.raises(ValidationError):
            cls.model_validate(data)
        refused += 1
    assert refused > 0


UNIONS = [
    ("plantnurse.domain.services", "CompletionCheck"),
    ("plantnurse.domain.services", "CompletionResult"),
    ("plantnurse.domain.nudges", "NudgeContent"),
    ("plantnurse.domain.nudges", "AlertPayload"),
    ("plantnurse.domain.nudges", "NoticePayload"),
    ("plantnurse.domain.nudges", "DeliveryOutcome"),
]


@pytest.mark.parametrize(("module", "alias"), UNIONS)
def test_unions_return_the_same_member(module: str, alias: str) -> None:
    import typing

    union: Any = getattr(importlib.import_module(module), alias)
    adapter = TypeAdapter(union)
    members = [a for a in typing.get_args(union) if inspect.isclass(a) and issubclass(a, BaseModel)]
    if not members:  # Annotated[A | B, Field(...)]
        members = list(typing.get_args(typing.get_args(union)[0]))
    assert len(members) >= 3
    for cls in members:
        m = sample(cls)
        back = adapter.validate_json(m.model_dump_json())
        assert type(back) is cls
        assert back == m


def test_events_rebuild_from_the_stored_payload() -> None:
    from plantnurse.events import event_class

    mod = importlib.import_module("plantnurse.domain.events")
    for _, cls in inspect.getmembers(mod, inspect.isclass):
        if issubclass(cls, Event) and cls is not Event:
            e = sample(cls)
            payload = e.model_dump(mode="json", exclude={"event_id", "occurred_at"})
            back = event_class(cls.event_type).model_validate(
                {**payload, "event_id": 7, "occurred_at": e.occurred_at}
            )
            assert back == e.model_copy(update={"event_id": 7})

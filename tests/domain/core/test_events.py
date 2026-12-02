"""events.md section 2: one class per event, with the payload fields the class blocks list."""

from __future__ import annotations

import importlib
import inspect
import re

from plantnurse.events import Event, event_class
from tests.domain.core import _contracts as c

BASE = ["event_id", "occurred_at"]
ROW = re.compile(r"^\| `(\w+)` \|", re.M)


def _contract_events() -> dict[str, tuple[str, list[str]]]:
    """event name -> (class name, payload field names), from the class blocks."""
    out: dict[str, tuple[str, list[str]]] = {}
    for block in c.BLOCK.findall(c.text("events.md")):
        lines = block.splitlines()
        for i, line in enumerate(lines):
            m = re.match(r"^class (\w+)\(Event\):\s*# (\w+)\s*$", line)
            if not m:
                continue
            fields = []
            for body in lines[i + 1 :]:
                if body and not body.startswith(" "):
                    break
                f = re.match(r"^    (\w+)\s*:", body)
                if f:
                    fields.append(f.group(1))
            out[m.group(2)] = (m.group(1), fields)
    return out


def _pascal(name: str) -> str:
    return "".join(p.capitalize() for p in name.split("_")) + "Event"


def test_every_table_row_has_exactly_one_class() -> None:
    mod = importlib.import_module("plantnurse.domain.events")
    table_names = set(ROW.findall(c.text("events.md").split("## 2. Events", 1)[1]))
    declared = _contract_events()
    assert table_names == set(declared), table_names ^ set(declared)
    classes = [
        cls
        for _, cls in inspect.getmembers(mod, inspect.isclass)
        if issubclass(cls, Event) and cls is not Event and cls.__module__ == mod.__name__
    ]
    by_type: dict[str, list[type[Event]]] = {}
    for cls in classes:
        by_type.setdefault(cls.event_type, []).append(cls)
    assert all(len(v) == 1 for v in by_type.values())
    assert set(by_type) == set(declared)
    for name, (cls_name, fields) in declared.items():
        cls = by_type[name][0]
        assert cls.__name__ == cls_name == _pascal(name)
        assert list(cls.model_fields) == [*BASE, *fields], name
        assert event_class(name) is cls
        assert cls.model_config.get("frozen") is True


def test_the_count_matches_the_contract() -> None:
    assert len(_contract_events()) == 62

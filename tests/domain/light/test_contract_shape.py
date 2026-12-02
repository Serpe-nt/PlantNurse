"""The code mirrors the contracts: protocols, method names, DTOs, field order, frozen models."""

from __future__ import annotations

import importlib
import re
from pathlib import Path
from typing import Any, Protocol

import pytest
from pydantic import BaseModel, ValidationError

CONTRACTS = Path(__file__).resolve().parents[3] / "docs" / "contracts"
MODULES = {
    "light-weather.md": "plantnurse.domain.light_weather",
    "render.md": "plantnurse.domain.render",
    "art.md": "plantnurse.domain.art",
}
_BLOCK = re.compile(r"```python\n(.*?)```", re.S)
_HEADING = re.compile(r"^## Protocol: (\w+)\s*$", re.M)
_CLASS = re.compile(r"^class (\w+)\((\w+)\):\s*(?:#.*)?$", re.M)


def _text(name: str) -> str:
    return (CONTRACTS / name).read_text(encoding="utf-8")


def _protocols(name: str) -> list[tuple[str, set[str]]]:
    text = _text(name)
    out = []
    for head in _HEADING.finditer(text):
        block = _BLOCK.search(text, head.end())
        assert block, f"no code block after protocol {head.group(1)}"
        out.append((head.group(1), set(re.findall(r"\bdef (\w+)", block.group(1)))))
    return out


def _dtos(name: str) -> list[tuple[str, list[str]]]:
    """Every BaseModel class in the contract's Python blocks with its field names in order."""
    out = []
    for block in _BLOCK.findall(_text(name)):
        for match in _CLASS.finditer(block):
            if match.group(2) != "BaseModel":
                continue
            fields = []
            for line in block[match.end() :].splitlines()[1:]:
                if line and not line.startswith(" "):
                    break
                field = re.match(r"^    (\w+)\s*:", line)
                if field:
                    fields.append(field.group(1))
            out.append((match.group(1), fields))
    return out


CASES = list(MODULES.items())


@pytest.mark.parametrize(("contract", "module"), CASES)
def test_every_protocol_heading_has_a_matching_class(contract: str, module: str) -> None:
    mod = importlib.import_module(module)
    protocols = _protocols(contract)
    assert protocols
    for name, methods in protocols:
        cls = getattr(mod, name)
        assert Protocol in cls.__mro__, name
        declared = {m for m in vars(cls) if not m.startswith("_")}
        assert declared == methods, name


@pytest.mark.parametrize(("contract", "module"), CASES)
def test_every_dto_exists_with_its_fields_and_is_frozen(contract: str, module: str) -> None:
    mod = importlib.import_module(module)
    dtos = _dtos(contract)
    assert dtos
    for name, fields in dtos:
        cls: Any = getattr(mod, name)
        assert issubclass(cls, BaseModel), name
        assert list(cls.model_fields) == fields, name
        assert cls.model_config.get("frozen") is True, name
        with pytest.raises(ValidationError):
            setattr(cls.model_construct(), fields[0], None)


def test_expected_protocols_are_present() -> None:
    names = {n for c in MODULES for n, _ in _protocols(c)}
    assert names == {"Weather", "Light", "Render", "ArtLibrary"}


def test_fixture_is_read_in_place_and_never_copied() -> None:
    root = CONTRACTS.parents[1]
    assert (CONTRACTS / "fixtures" / "room_frame_east_west.json").exists()
    copies = [
        p
        for top in ("tests", "webapp")
        if (root / top).is_dir()
        for p in (root / top).rglob("room_frame_east_west.json")
        if "node_modules" not in p.parts
    ]
    assert copies == []

"""The code mirrors the contracts: protocols, signatures, DTOs, field order, frozen models."""

from __future__ import annotations

import ast
import dataclasses
import importlib
import inspect
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol

import pytest
from pydantic import BaseModel, ValidationError

from tests.domain.ai_bot import _contracts as c

CASES = list(c.MODULES.items())
NAIVE = datetime(2026, 1, 1, 12, 0)  # noqa: DTZ001 - naive on purpose


def _norm(annotation: Any) -> str | None:
    """Annotation as normalised source text; quotes dropped so "X" and X compare equal."""
    if annotation is None or annotation is inspect.Parameter.empty:
        return None
    text = annotation if isinstance(annotation, str) else ast.unparse(annotation)
    return ast.unparse(ast.parse(text, mode="eval")).replace("'", "").replace('"', "")


def _contract_params(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[tuple[Any, ...]]:
    a = fn.args
    positional = [*a.posonlyargs, *a.args]
    defaults: list[ast.expr | None] = [None] * (len(positional) - len(a.defaults)) + list(
        a.defaults
    )
    out: list[tuple[Any, ...]] = [
        (arg.arg, "positional", _norm(arg.annotation), d)
        for arg, d in zip(positional, defaults, strict=True)
    ]
    out += [
        (arg.arg, "keyword", _norm(arg.annotation), d)
        for arg, d in zip(a.kwonlyargs, a.kw_defaults, strict=True)
    ]
    return out


def _code_params(fn: Any) -> list[tuple[Any, ...]]:
    out: list[tuple[Any, ...]] = []
    for p in inspect.signature(fn).parameters.values():
        assert p.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
        kind = "keyword" if p.kind is inspect.Parameter.KEYWORD_ONLY else "positional"
        out.append((p.name, kind, _norm(p.annotation), p.default))
    return out


def _is_property(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any(ast.unparse(d) == "property" for d in fn.decorator_list)


def _protocols(contract: str) -> dict[str, ast.ClassDef]:
    return {n: node for n, node in c.classes(contract).items() if c.is_protocol(node)}


def test_every_protocol_heading_is_a_protocol_class() -> None:
    seen = set()
    for contract, module in CASES:
        mod = importlib.import_module(module)
        in_contract = _protocols(contract)
        for name in c.protocol_headings(contract):
            assert name in in_contract, f"{name} has no class in a contract block"
            seen.add(name)
            assert getattr(getattr(mod, name), "_is_protocol", False), name
    assert seen == {
        "PlantIntelligence",
        "SpeciesKnowledge",
        "DecisionAdvisor",
        "PhotoComparison",
        "Chat",
        "Router",
        "LedgerQueries",
        "BotExtensions",
        "BotRegistry",
        "BotDrain",
    }


@pytest.mark.parametrize(("contract", "module"), CASES)
def test_protocol_method_names_equal_the_contract(contract: str, module: str) -> None:
    mod = importlib.import_module(module)
    for name, node in _protocols(contract).items():
        cls = getattr(mod, name)
        assert issubclass(cls, Protocol), name
        declared = {m.name for m in c.methods(node)}
        actual = {
            n
            for n, v in vars(cls).items()
            if (inspect.isfunction(v) or isinstance(v, property)) and not n.startswith("__")
        }
        assert actual == declared, f"{name}: {actual ^ declared}"


@pytest.mark.parametrize(("contract", "module"), CASES)
def test_protocol_signatures_match(contract: str, module: str) -> None:
    """Names, kinds, annotations, defaults, async or not, and return types equal the block."""
    mod = importlib.import_module(module)
    checked = 0
    for name, node in _protocols(contract).items():
        cls = getattr(mod, name)
        for fn in c.methods(node):
            real = vars(cls)[fn.name]
            if _is_property(fn):
                assert isinstance(real, property), f"{name}.{fn.name} is not a property"
                real = real.fget
            else:
                assert not isinstance(real, property), f"{name}.{fn.name} is a property"
            assert inspect.iscoroutinefunction(real) == isinstance(fn, ast.AsyncFunctionDef), (
                f"{name}.{fn.name}: async mismatch"
            )
            want, got = _contract_params(fn), _code_params(real)
            assert [w[:3] for w in want] == [g[:3] for g in got], f"{name}.{fn.name}"
            assert _norm(fn.returns) == _norm(inspect.signature(real).return_annotation), (
                f"{name}.{fn.name}: return type"
            )
            for (pname, _, _, expr), (_, _, _, value) in zip(want, got, strict=True):
                if expr is None:
                    assert value is inspect.Parameter.empty, f"{name}.{fn.name}({pname}) default"
                else:
                    assert value == eval(ast.unparse(expr), vars(mod)), (
                        f"{name}.{fn.name}({pname}) default"
                    )
            checked += 1
    assert checked > 5


def test_signature_check_catches_a_drift() -> None:
    def a(self: Any, limit: int = 10) -> None: ...

    def b(self: Any, limit: int = 20) -> None: ...

    assert _code_params(a) != _code_params(b)
    assert _norm('"X | None"') == _norm("X | None")


@pytest.mark.parametrize(("contract", "module"), CASES)
def test_every_class_exists_with_its_fields_and_is_frozen(contract: str, module: str) -> None:
    mod = importlib.import_module(module)
    models = enums = dataclasses_ = 0
    for name, node in c.classes(contract).items():
        if c.is_protocol(node):
            continue
        cls = getattr(mod, name)
        bases = c.base_names(node)
        if "StrEnum" in bases:
            assert issubclass(cls, StrEnum), name
            want = {
                ast.unparse(s.targets[0]): ast.literal_eval(s.value)
                for s in node.body
                if isinstance(s, ast.Assign)
            }
            assert {m.name: m.value for m in cls} == want, name
            enums += 1
        elif any(ast.unparse(d).startswith("dataclass") for d in node.decorator_list):
            assert dataclasses.is_dataclass(cls), name
            assert [f.name for f in dataclasses.fields(cls)] == c.fields(node), name
            assert vars(cls)["__dataclass_params__"].frozen, f"{name} is not frozen"
            dataclasses_ += 1
        elif "ABC" in bases:
            assert inspect.isabstract(cls), name
        else:
            assert issubclass(cls, BaseModel), name
            assert list(cls.model_fields) == c.fields(node), name
            assert cls.model_config.get("frozen") is True, f"{name} is not frozen"
            first = next(iter(cls.model_fields), None)
            if first:
                with pytest.raises(ValidationError):
                    setattr(cls.model_construct(), first, None)
            models += 1
    assert models > 5
    assert enums or dataclasses_ or module.endswith(".ai")


@pytest.mark.parametrize(("contract", "module"), CASES)
def test_assigned_names_exist(contract: str, module: str) -> None:
    mod = importlib.import_module(module)
    for name in c.ASSIGNED[contract]:
        assert hasattr(mod, name), name


@pytest.mark.parametrize(("contract", "module"), CASES)
def test_every_instant_field_refuses_a_naive_datetime(contract: str, module: str) -> None:
    mod = importlib.import_module(module)
    seen = 0
    for name, node in c.classes(contract).items():
        for stmt in node.body:
            if not (isinstance(stmt, ast.AnnAssign) and "datetime" in ast.unparse(stmt.annotation)):
                continue
            field = ast.unparse(stmt.target)
            cls = getattr(mod, name)
            if dataclasses.is_dataclass(
                cls
            ):  # no validation on a dataclass: the type must say aware
                (f,) = (f for f in dataclasses.fields(cls) if f.name == field)
                assert "AwareDatetime" in str(f.type), (name, field)
                seen += 1
                continue
            assert issubclass(cls, BaseModel), name
            with pytest.raises(ValidationError) as err:
                cls.model_validate({field: NAIVE})
            assert any(
                e["loc"] == (field,) and e["type"] == "timezone_aware" for e in err.value.errors()
            ), (name, field)
            seen += 1
    assert seen > 0 or module.endswith("bot_framework")


def test_modules_import_only_foundation_and_domain() -> None:
    allowed = {
        "plantnurse.domain",
        "plantnurse.events",
        "plantnurse.container",
        "plantnurse.clock",
        "plantnurse.config",
        "plantnurse.state",  # StateHandle lives here (app.md section 7)
    }
    for module in c.MODULES.values():
        tree = ast.parse(inspect.getsource(importlib.import_module(module)))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.module.startswith("plantnurse")
            ):
                assert node.module in allowed or node.module.startswith("plantnurse.domain."), (
                    module,
                    node.module,
                )
    ai_tree = ast.parse(inspect.getsource(importlib.import_module("plantnurse.domain.ai")))
    for node in ast.walk(ai_tree):
        if isinstance(node, ast.ImportFrom):
            assert node.module is not None
            assert not node.module.startswith(("anthropic", "aiogram")), node.module
        if isinstance(node, ast.Import):
            assert all(not a.name.startswith(("anthropic", "aiogram")) for a in node.names)

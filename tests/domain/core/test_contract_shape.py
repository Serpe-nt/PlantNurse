"""The code mirrors the contracts: protocols, signatures, DTOs, field order, frozen models."""

from __future__ import annotations

import ast
import importlib
import inspect
from typing import Any, Protocol

import pytest
from pydantic import BaseModel

from tests.domain.core import _contracts as c

CASES = list(c.MODULES.items())
EXTRA_PROTOCOLS = {"engine.md": ["CareWindowsPart"]}  # a seam: no heading, still a Protocol


def _norm(annotation: Any) -> str | None:
    if annotation is None or annotation is inspect.Parameter.empty:
        return None
    text = annotation if isinstance(annotation, str) else ast.unparse(annotation)
    return ast.unparse(ast.parse(text, mode="eval"))


def _contract_signature(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[tuple[Any, ...]]:
    a = fn.args
    out: list[tuple[Any, ...]] = []
    positional = [*a.posonlyargs, *a.args]
    defaults: list[ast.expr | None] = [None] * (len(positional) - len(a.defaults)) + list(
        a.defaults
    )
    for arg, default in zip(positional, defaults, strict=True):
        out.append((arg.arg, "positional", _norm(arg.annotation), default))
    for arg, default in zip(a.kwonlyargs, a.kw_defaults, strict=True):
        out.append((arg.arg, "keyword", _norm(arg.annotation), default))
    return out


def _code_signature(fn: Any) -> list[tuple[Any, ...]]:
    out: list[tuple[Any, ...]] = []
    for p in inspect.signature(fn).parameters.values():
        kind = "keyword" if p.kind is inspect.Parameter.KEYWORD_ONLY else "positional"
        assert p.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
        out.append((p.name, kind, _norm(p.annotation), p.default))
    return out


@pytest.mark.parametrize(("contract", "module"), CASES)
def test_every_protocol_has_a_matching_class(contract: str, module: str) -> None:
    mod = importlib.import_module(module)
    in_contract = c.classes(contract)
    for name in [*c.protocol_names(contract), *EXTRA_PROTOCOLS.get(contract, [])]:
        node = in_contract[name]
        assert c.is_protocol(node), f"{name} is not a Protocol in the contract"
        cls = getattr(mod, name)
        assert issubclass(cls, Protocol), name
        assert getattr(cls, "_is_protocol", False), name
        declared = {m.name for m in c.methods(node)}
        actual = {
            n for n, v in vars(cls).items() if inspect.isfunction(v) and not n.startswith("__")
        }
        assert actual == declared, f"{name}: {actual ^ declared}"


@pytest.mark.parametrize(("contract", "module"), CASES)
def test_protocol_signatures_match(contract: str, module: str) -> None:
    mod = importlib.import_module(module)
    in_contract = c.classes(contract)
    for name in [*c.protocol_names(contract), *EXTRA_PROTOCOLS.get(contract, [])]:
        cls = getattr(mod, name)
        for fn in c.methods(in_contract[name]):
            real = getattr(cls, fn.name)
            assert inspect.iscoroutinefunction(real) == isinstance(fn, ast.AsyncFunctionDef), (
                f"{name}.{fn.name}: async mismatch"
            )
            want = _contract_signature(fn)
            got = _code_signature(real)
            assert (
                [w[:3] for w in want[:1]]
                == [g[:3] for g in got[:1]]
                == [("self", "positional", None)]
            )
            assert [w[:3] for w in want] == [g[:3] for g in got], f"{name}.{fn.name}"
            assert _norm(fn.returns) == _norm(inspect.signature(real).return_annotation), (
                f"{name}.{fn.name}: return type"
            )
            for (pname, _, _, expr), (_, _, _, value) in zip(want, got, strict=True):
                if expr is None:
                    assert value is inspect.Parameter.empty, (
                        f"{name}.{fn.name}({pname}) has a default the contract lacks"
                    )
                else:
                    expected = eval(ast.unparse(expr), vars(mod))
                    assert value == expected, f"{name}.{fn.name}({pname}) default"


def test_job_runner_is_the_containers() -> None:
    from plantnurse import container
    from plantnurse.domain import engine

    assert engine.JobRunner is container.JobRunner
    assert engine.JobOutcome is container.JobOutcome


@pytest.mark.parametrize(("contract", "module"), CASES)
def test_every_dto_exists_with_its_fields_and_is_frozen(contract: str, module: str) -> None:
    if contract == "events.md":
        pytest.skip("events are checked in test_events.py (ExpiredClaim below)")
    mod = importlib.import_module(module)
    seen = 0
    for name, node in c.classes(contract).items():
        if not any(isinstance(b, ast.Name) and b.id == "BaseModel" for b in node.bases):
            continue
        cls = getattr(mod, name)
        assert issubclass(cls, BaseModel)
        assert list(cls.model_fields) == c.fields(node), name
        assert cls.model_config.get("frozen") is True, f"{name} is not frozen"
        seen += 1
    assert seen > 0


def test_expired_claim_is_frozen() -> None:
    from plantnurse.domain.events import ExpiredClaim

    assert list(ExpiredClaim.model_fields) == ["occurrence_id", "plant_id", "member_id"]
    assert ExpiredClaim.model_config.get("frozen") is True


def test_every_instant_field_is_aware() -> None:
    """README: every datetime in a DTO is AwareDatetime, so naive values are refused."""
    from datetime import datetime

    from plantnurse.domain.services import Evidence

    with pytest.raises(ValueError, match="timezone"):
        Evidence.model_validate(
            {
                "kind": next(iter(Evidence.model_fields["kind"].annotation)),  # type: ignore[call-overload]
                "summary": "x",
                "happened_at": datetime(2026, 1, 1, 8, 0),  # noqa: DTZ001 - naive on purpose
                "member_id": None,
                "is_estimate": False,
                "record_ref": None,
            }
        )


def test_modules_import_only_foundation_and_domain() -> None:
    allowed = {
        "plantnurse.domain",
        "plantnurse.events",
        "plantnurse.container",
        "plantnurse.clock",
        "plantnurse.config",
    }
    for module in c.MODULES.values():
        mod = importlib.import_module(module)
        tree = ast.parse(inspect.getsource(mod))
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

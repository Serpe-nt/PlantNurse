"""Every protocol of the five edge contracts has a fake, a conformance suite and a subclass that runs it."""

from __future__ import annotations

import importlib
import inspect
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CONTRACTS = ("light-weather", "ai-routes", "render", "art", "bot-framework")
HEADING = re.compile(r"^## Protocol: (\w+)\s*$", re.MULTILINE)


def _protocols() -> list[tuple[str, str]]:
    found = []
    for name in CONTRACTS:
        text = (ROOT / "docs" / "contracts" / f"{name}.md").read_text(encoding="utf-8")
        found += [(name.replace("-", "_"), p) for p in HEADING.findall(text)]
    return found


def test_the_contracts_still_declare_protocols() -> None:
    assert len(_protocols()) == 14


@pytest.mark.parametrize(("module", "protocol"), _protocols())
def test_fake_and_suite_exist(module: str, protocol: str) -> None:
    fakes = importlib.import_module(f"tests.fakes.{module}")
    suites = importlib.import_module(f"tests.contracts.{module}")
    assert hasattr(fakes, f"Fake{protocol}"), f"tests/fakes/{module}.py has no Fake{protocol}"
    suite = getattr(suites, f"{protocol}Conformance", None)
    assert inspect.isclass(suite), f"tests/contracts/{module}.py has no {protocol}Conformance"
    assert not suite.__name__.startswith("Test")


@pytest.mark.parametrize(("module", "protocol"), _protocols())
def test_the_suite_runs_against_the_fake(module: str, protocol: str) -> None:
    suites = importlib.import_module(f"tests.contracts.{module}")
    runner = importlib.import_module("tests.contracts.test_fakes_edges")
    suite = getattr(suites, f"{protocol}Conformance")
    subclasses = [
        c
        for _, c in inspect.getmembers(runner, inspect.isclass)
        if c is not suite and issubclass(c, suite)
    ]
    assert subclasses, f"no test class in test_fakes_edges.py runs {suite.__name__}"

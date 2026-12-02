"""Every protocol of the four core contracts has a fake and a conformance suite (T03)."""

from __future__ import annotations

import importlib
import re
from pathlib import Path

import pytest

CONTRACTS = Path(__file__).resolve().parents[2] / "docs" / "contracts"
MODULES = {
    "services": "services",
    "engine": "engine",
    "nudges": "nudges",
    "care-advisor": "care_advisor",
}
# A protocol with more than one suite lists every suite name here.
SUITES = {"Engine": ("EngineGuardsConformance", "EngineWindowsConformance")}
HEADING = re.compile(r"^## Protocol: (\w+)\s*$", re.MULTILINE)


def protocols() -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for contract, module in MODULES.items():
        text = (CONTRACTS / f"{contract}.md").read_text()
        found.extend((module, name) for name in HEADING.findall(text))
    return found


def missing(module: str, name: str) -> list[str]:
    """What the protocol lacks: its fake and its conformance suite(s)."""
    fakes = importlib.import_module(f"tests.fakes.{module}")
    suites = importlib.import_module(f"tests.contracts.{module}")
    lacking = []
    if not hasattr(fakes, f"Fake{name}"):
        lacking.append(f"tests.fakes.{module}.Fake{name}")
    for suite in SUITES.get(name, (f"{name}Conformance",)):
        if not hasattr(suites, suite):
            lacking.append(f"tests.contracts.{module}.{suite}")
    return lacking


def test_the_contracts_list_the_expected_protocols() -> None:
    names = {name for _, name in protocols()}
    assert len(names) == 18
    assert {"Users", "Tasks", "Engine", "CareGuard", "DecisionStore", "JobRunner"} <= names
    assert {"NudgeStore", "UrgentAlerts", "AdminNotices", "NudgeSink", "CareAdvisor"} <= names


@pytest.mark.parametrize(("module", "name"), protocols())
def test_every_protocol_has_a_fake_and_a_suite(module: str, name: str) -> None:
    assert missing(module, name) == []


def test_the_check_fails_when_a_fake_or_a_suite_is_missing() -> None:
    assert missing("services", "NoSuchProtocol") == [
        "tests.fakes.services.FakeNoSuchProtocol",
        "tests.contracts.services.NoSuchProtocolConformance",
    ]
    assert missing("engine", "Engine") == []


def test_every_suite_is_subclassed_by_the_fake_tests() -> None:
    source = (Path(__file__).resolve().parents[1] / "contracts" / "test_fakes_core.py").read_text()
    for _module, name in protocols():
        for suite in SUITES.get(name, (f"{name}Conformance",)):
            assert re.search(rf"\({suite}\)", source), f"{suite} is not run against its fake"

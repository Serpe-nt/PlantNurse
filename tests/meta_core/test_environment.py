"""The test network rule, the conftest and the determinism of the fakes (T03)."""

from __future__ import annotations

import ast
import re
import socket
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path

import pytest
from pytest_socket import SocketConnectBlockedError

from plantnurse.clock import ManualClock
from tests.fakes import factories
from tests.fakes.household import load_household
from tests.fakes.plugin_core import START, build_world

ROOT = Path(__file__).resolve().parents[2]
CORE_FAKES = (
    "services",
    "engine",
    "nudges",
    "care_advisor",
    "factories",
    "household",
    "plugin_core",
)


@pytest.mark.filterwarnings("ignore::UserWarning")
def test_a_connection_to_another_address_is_blocked() -> None:
    with pytest.raises(SocketConnectBlockedError):
        socket.create_connection(("192.0.2.1", 80), timeout=1)
    with pytest.raises(SocketConnectBlockedError):
        socket.create_connection(("93.184.216.34", 443), timeout=1)


def test_loopback_stays_open() -> None:
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        with socket.create_connection(server.getsockname(), timeout=1):
            pass


def test_the_conftest_imports_the_edge_plugin_only_when_it_exists() -> None:
    tree = ast.parse((ROOT / "tests" / "conftest.py").read_text())
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    } | {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert not any("plugin_edges" in name for name in imported)  # loaded by name, after find_spec
    source = (ROOT / "tests" / "conftest.py").read_text()
    assert "find_spec(name) is not None" in source


@pytest.mark.parametrize("name", CORE_FAKES)
def test_no_fake_reads_the_wall_clock_or_randomness(name: str) -> None:
    source = (ROOT / "tests" / "fakes" / f"{name}.py").read_text()
    banned = r"\b(random\.|secrets\.|uuid\.|uuid4|datetime\.now\(|datetime\.utcnow|date\.today\(|time\.time\(|time\.monotonic|os\.urandom)"
    assert re.findall(banned, source) == []


def test_factories_return_the_same_values_every_time() -> None:
    assert factories.plant(1) == factories.plant(1)
    assert factories.occurrence(2, 1) == factories.occurrence(2, 1)
    assert factories.nudge(3) == factories.nudge(3)
    assert factories.decision(4, 1) == factories.decision(4, 1)
    assert factories.plant(1) != factories.plant(2)


async def test_two_worlds_made_at_different_times_hold_the_same_ids() -> None:

    ids: list[Mapping[str, int]] = []
    for shift in (timedelta(0), timedelta(days=400)):
        world = build_world(ManualClock(START + shift))
        ids.append(
            await load_household(world.services.bundle, await world.admin(), species=world.profiles)
        )
    assert ids[0] == ids[1]

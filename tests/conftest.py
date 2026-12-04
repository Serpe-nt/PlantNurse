"""Shared test configuration (T03).

- The network is blocked for every test with pytest-socket: loopback (127.0.0.1 and ::1) and
  Unix-domain sockets stay open, so asyncio's socket pair and T01's local-server tests work; any
  other address is refused.
- Tests marked live are skipped unless --run-live is given; with it, they get the network (light-006, ai-006).
- The fixtures of tests.fakes.plugin_core load as a plugin; tests.fakes.plugin_edges loads too, if
  that module exists (T04 writes it).
"""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator

import pytest
from pytest_socket import enable_socket, socket_allow_hosts

LOOPBACK = ["127.0.0.1", "::1"]


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--run-live", action="store_true", default=False, help="run live tests")


def pytest_configure(config: pytest.Config) -> None:
    for name in ("tests.fakes.plugin_core", "tests.fakes.plugin_edges"):
        if importlib.util.find_spec(name) is not None:
            config.pluginmanager.import_plugin(name)
    if config.getoption("--run-live") and config.option.markexpr == "not live":
        config.option.markexpr = ""  # the default addopts deselect live tests; the flag lifts that


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--run-live"):
        return
    skip = pytest.mark.skip(reason="live test: pass --run-live to run it")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _no_network(request: pytest.FixtureRequest) -> Iterator[None]:
    if request.config.getoption("--run-live") and request.node.get_closest_marker("live"):
        yield  # a live test run with --run-live reaches its API
        return
    socket_allow_hosts(LOOPBACK, allow_unix_socket=True)
    yield
    enable_socket()

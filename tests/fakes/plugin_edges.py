"""Pytest fixtures for the edge fakes. Load with `pytest_plugins` in a package conftest (or tests/conftest.py,
which is the Chief's): `recording_transport`, `fake_claude`, `fake_light`, `fake_weather`, `fake_intelligence`.
Each builds on a `ManualClock` fixture named `edge_clock` that tests may override.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from plantnurse.clock import ManualClock
from tests.fakes.ai_routes import FakeAI, build_fake_ai
from tests.fakes.claude_client import FakeClaudeClient
from tests.fakes.light_weather import FakeLight, FakeWeather
from tests.fakes.telegram import RecordingSession


@pytest.fixture
def edge_clock() -> ManualClock:
    return ManualClock(datetime(2026, 6, 15, 12, 0, tzinfo=UTC))


@pytest.fixture
def recording_transport(edge_clock: ManualClock) -> RecordingSession:
    return RecordingSession(edge_clock)


@pytest.fixture
def fake_claude() -> FakeClaudeClient:
    return FakeClaudeClient()


@pytest.fixture
def fake_light(edge_clock: ManualClock) -> FakeLight:
    return FakeLight(edge_clock)


@pytest.fixture
def fake_weather(edge_clock: ManualClock) -> FakeWeather:
    return FakeWeather(edge_clock)


@pytest.fixture
def fake_intelligence(edge_clock: ManualClock) -> FakeAI:
    return build_fake_ai(edge_clock)

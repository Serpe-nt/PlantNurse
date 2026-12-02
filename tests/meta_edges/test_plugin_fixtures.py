"""The five fixtures of tests/fakes/plugin_edges.py load and build working fakes."""

from __future__ import annotations

import pytest
from anthropic import APIConnectionError

from tests.fakes.ai_routes import FakeAI
from tests.fakes.claude_client import FakeClaudeClient
from tests.fakes.light_weather import FakeLight, FakeWeather
from tests.fakes.telegram import RecordingSession


async def test_the_five_fixtures_build_their_fakes(
    recording_transport: RecordingSession,
    fake_claude: FakeClaudeClient,
    fake_light: FakeLight,
    fake_weather: FakeWeather,
    fake_intelligence: FakeAI,
) -> None:
    assert recording_transport.calls == []
    assert fake_claude.requests == []
    assert fake_light.thresholds is not None
    assert fake_weather.calls is not None
    plant = await fake_intelligence.arrange.plant("Fern")
    assert (await fake_intelligence.intelligence.dossier_text(plant)).plant_id == plant


async def test_the_fixture_client_can_be_switched_off(fake_claude: FakeClaudeClient) -> None:
    fake_claude.set_available(False)
    with pytest.raises(APIConnectionError):
        await fake_claude.messages.count_tokens(model="m", messages=[])

"""One typed assignment per fake: mypy checks each fake against its protocol (the test itself only builds them)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from plantnurse.clock import ManualClock
from plantnurse.domain.ai import (
    Chat,
    DecisionAdvisor,
    LedgerQueries,
    PhotoComparison,
    PlantIntelligence,
    Router,
    SpeciesKnowledge,
)
from plantnurse.domain.art import ArtLibrary
from plantnurse.domain.bot_framework import BotDrain, BotExtensions, BotRegistry
from plantnurse.domain.light_weather import Light, Weather
from plantnurse.domain.render import Render
from tests.fakes.ai_routes import build_fake_ai
from tests.fakes.art import FakeArtLibrary
from tests.fakes.bot_framework import FakeBotDrain, FakeBotRegistry
from tests.fakes.light_weather import FakeLight, FakeWeather
from tests.fakes.render import FakeRender


def test_fakes_satisfy_their_protocols(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 6, 15, 12, 0, tzinfo=UTC))
    ai = build_fake_ai(clock)
    weather: Weather = FakeWeather(clock)
    light: Light = FakeLight(clock)
    intelligence: PlantIntelligence = ai.intelligence
    species: SpeciesKnowledge = ai.species
    advisor: DecisionAdvisor = ai.advisor
    comparison: PhotoComparison = ai.comparison
    chat: Chat = ai.chat
    router: Router = ai.router
    ledger: LedgerQueries = ai.ledger
    render: Render = FakeRender(clock, tmp_path)
    art: ArtLibrary = FakeArtLibrary(clock, tmp_path)
    registry = FakeBotRegistry()
    bot_registry: BotRegistry = registry
    extensions: BotExtensions = registry.extensions("plants")
    drain: BotDrain = FakeBotDrain(clock)
    assert all(
        x is not None
        for x in (
            weather,
            light,
            intelligence,
            species,
            advisor,
            comparison,
            chat,
            router,
            ledger,
            render,
            art,
            bot_registry,
            extensions,
            drain,
        )
    )

"""Every edge conformance suite run against its fake (tests/fakes). A real implementation runs the same
suites from its own tests folder with the recipe in tests/contracts/README.md."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from plantnurse.clock import ManualClock
from plantnurse.domain.ai import (
    Chat,
    DecisionAdvisor,
    LedgerQueries,
    PhotoComparison,
    PlantIntelligence,
    Router,
    SpeciesKnowledge,
    Translations,
)
from plantnurse.domain.art import ArtLibrary
from plantnurse.domain.bot_framework import BotDrain, BotExtensions, BotRegistry
from plantnurse.domain.light_weather import Light, Weather
from plantnurse.domain.render import Render
from tests.contracts.ai_routes import (
    ChatConformance,
    DecisionAdvisorConformance,
    LedgerQueriesConformance,
    PhotoComparisonConformance,
    PlantIntelligenceConformance,
    RouterConformance,
    SpeciesKnowledgeConformance,
    TranslationsConformance,
)
from tests.contracts.art import ArtLibraryConformance
from tests.contracts.bot_framework import (
    BotDrainConformance,
    BotExtensionsConformance,
    BotRegistryConformance,
)
from tests.contracts.light_weather import LightConformance, WeatherConformance
from tests.contracts.render import RenderConformance
from tests.contracts.subject import Subject
from tests.fakes.ai_routes import build_fake_ai
from tests.fakes.art import FakeArtLibrary
from tests.fakes.bot_framework import FakeBotDrain, FakeBotRegistry
from tests.fakes.light_weather import FakeLight, FakeWeather
from tests.fakes.render import FakeRender

START = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)


class TestFakeWeather(WeatherConformance):
    @pytest.fixture
    def subject(self) -> Subject[Weather]:
        clock = ManualClock(START)
        fake = FakeWeather(clock)
        impl: Weather = fake
        return Subject(impl=impl, clock=clock, arrange=fake.arrange)


class TestFakeLight(LightConformance):
    @pytest.fixture
    def subject(self) -> Subject[Light]:
        clock = ManualClock(START)
        fake = FakeLight(clock)
        impl: Light = fake
        return Subject(impl=impl, clock=clock, arrange=fake.arrange)


def _ai_subject(pick: str) -> Subject[Any]:
    clock = ManualClock(START)
    ai = build_fake_ai(clock)
    return Subject(impl=getattr(ai, pick), clock=clock, arrange=ai.arrange)


class TestFakePlantIntelligence(PlantIntelligenceConformance):
    @pytest.fixture
    def subject(self) -> Subject[PlantIntelligence]:
        return _ai_subject("intelligence")


class TestFakeSpeciesKnowledge(SpeciesKnowledgeConformance):
    @pytest.fixture
    def subject(self) -> Subject[SpeciesKnowledge]:
        return _ai_subject("species")


class TestFakeDecisionAdvisor(DecisionAdvisorConformance):
    @pytest.fixture
    def subject(self) -> Subject[DecisionAdvisor]:
        return _ai_subject("advisor")


class TestFakePhotoComparison(PhotoComparisonConformance):
    @pytest.fixture
    def subject(self) -> Subject[PhotoComparison]:
        return _ai_subject("comparison")


class TestFakeChat(ChatConformance):
    @pytest.fixture
    def subject(self) -> Subject[Chat]:
        return _ai_subject("chat")


class TestFakeRouter(RouterConformance):
    @pytest.fixture
    def subject(self) -> Subject[Router]:
        return _ai_subject("router")


class TestFakeLedgerQueries(LedgerQueriesConformance):
    @pytest.fixture
    def subject(self) -> Subject[LedgerQueries]:
        return _ai_subject("ledger")


class TestFakeTranslations(TranslationsConformance):
    @pytest.fixture
    def subject(self) -> Subject[Translations]:
        return _ai_subject("translations")


class TestFakeRender(RenderConformance):
    @pytest.fixture
    def subject(self, tmp_path: Path) -> Subject[Render]:
        clock = ManualClock(START)
        fake = FakeRender(clock, tmp_path)
        impl: Render = fake
        return Subject(impl=impl, clock=clock, arrange=fake.arrange)


class TestFakeArtLibrary(ArtLibraryConformance):
    @pytest.fixture
    def subject(self, tmp_path: Path) -> Subject[ArtLibrary]:
        clock = ManualClock(START)
        fake = FakeArtLibrary(clock, tmp_path)
        impl: ArtLibrary = fake
        return Subject(impl=impl, clock=clock, arrange=fake.arrange)


class TestFakeBotExtensions(BotExtensionsConformance):
    @pytest.fixture
    def subject(self) -> Subject[BotExtensions]:
        registry = FakeBotRegistry()
        return Subject(
            impl=registry.extensions("plants"), clock=ManualClock(START), arrange=registry
        )


class TestFakeBotRegistry(BotRegistryConformance):
    @pytest.fixture
    def subject(self) -> Subject[BotRegistry]:
        registry: BotRegistry = FakeBotRegistry()
        return Subject(impl=registry, clock=ManualClock(START), arrange=None)


class TestFakeBotDrain(BotDrainConformance):
    @pytest.fixture
    def subject(self) -> Subject[BotDrain]:
        clock = ManualClock(START)
        drain: BotDrain = FakeBotDrain(clock)
        return Subject(impl=drain, clock=clock, arrange=None)

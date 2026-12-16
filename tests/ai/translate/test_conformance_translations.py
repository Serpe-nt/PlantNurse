"""The Translations conformance suite (tests/contracts/ai_routes.py) against the real store."""

from __future__ import annotations

import pytest

from plantnurse.ai.translations import SqlTranslations
from plantnurse.clock import ManualClock
from plantnurse.domain.ai import Translations
from plantnurse.domain.enums import Language, Route
from tests.contracts.ai_routes import TranslationsConformance
from tests.contracts.subject import Subject
from tests.fakes.claude_client import FakeClaudeClient


class TranslationsArrange:
    """Only the hooks the Translations suite uses."""

    def __init__(self, translations: SqlTranslations, fake: FakeClaudeClient) -> None:
        self._translations = translations
        self._fake = fake

    async def store_translation(self, lang: Language, english: str, text: str) -> None:
        await self._translations.store(lang, english, text, "claude-haiku-5-5")

    async def queued_translations(self, lang: Language) -> tuple[str, ...]:
        return tuple(row.source for row in await self._translations.queued(lang))

    def api_calls(self, route: Route | str) -> int:
        return self._fake.calls(str(route))


class TestTranslationsConformance(TranslationsConformance):
    @pytest.fixture
    def subject(
        self, translations: SqlTranslations, manual_clock: ManualClock, fake: FakeClaudeClient
    ) -> Subject[Translations]:
        arrange = TranslationsArrange(translations, fake)
        return Subject(impl=translations, clock=manual_clock, arrange=arrange)

"""Acceptance 16: the SpeciesKnowledge conformance suite (tests/contracts/ai_routes.py) against the real
implementation on a migrated SQLite file, with the shared fake client behind the real gateway."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from plantnurse.ai.species import SqlSpeciesKnowledge
from plantnurse.clock import ManualClock
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import SpeciesKnowledge
from plantnurse.domain.enums import Route
from tests.ai.species.conftest import Emitted
from tests.contracts.ai_routes import SpeciesKnowledgeConformance
from tests.contracts.subject import Subject
from tests.fakes.ai_routes import ADMIN, HELPER, HELPER2
from tests.fakes.claude_client import Answer, FakeClaudeClient


class SpeciesArrange:
    """Only the hooks the SpeciesKnowledge suite uses: actors, scripts, call counts, events."""

    def __init__(self, fake: FakeClaudeClient, emitted: Emitted) -> None:
        self._fake = fake
        self._emitted = emitted

    def actor(self, name: str) -> Actor:
        return {"admin": ADMIN, "helper": HELPER, "helper2": HELPER2}[name]

    def script(
        self,
        route: Route | str,
        answer: Answer,
        *,
        repeat: bool = False,
        match: Callable[[dict[str, Any]], bool] | None = None,
    ) -> None:
        self._fake.script(str(route), answer, repeat=repeat, match=match)

    def api_calls(self, route: Route | str) -> int:
        return self._fake.calls(str(route))

    def events(self, event_type: str) -> tuple[dict[str, Any], ...]:
        return tuple(self._emitted.of(event_type))


class TestSpeciesKnowledgeConformance(SpeciesKnowledgeConformance):
    @pytest.fixture
    def subject(
        self,
        species: SqlSpeciesKnowledge,
        manual_clock: ManualClock,
        fake: FakeClaudeClient,
        emitted: Emitted,
    ) -> Subject[SpeciesKnowledge]:
        return Subject(impl=species, clock=manual_clock, arrange=SpeciesArrange(fake, emitted))

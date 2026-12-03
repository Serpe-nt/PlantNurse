"""Acceptance 5: the DecisionAdvisor conformance suite (tests/contracts/ai_routes.py) against the real advisor
on a migrated SQLite file, with the shared fake Claude client behind the real gateway."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from plantnurse.domain.ai import DecisionAdvisor
from plantnurse.domain.engine import EvaluationState
from plantnurse.domain.enums import Route
from plantnurse.domain.ids import PlantId
from tests.ai.decisions.conftest import Rig
from tests.contracts.ai_routes import DecisionAdvisorConformance
from tests.contracts.subject import Subject
from tests.fakes.claude_client import Answer


class AdvisorArrange:
    """The hooks the DecisionAdvisor suite uses, over the rig."""

    def __init__(self, rig: Rig) -> None:
        self._rig = rig

    async def plant(
        self, nickname: str, species_key: str | None = None, room: str | None = None
    ) -> PlantId:
        return await self._rig.plant(nickname, species_key=species_key)

    def script(
        self,
        route: Route | str,
        answer: Answer,
        *,
        repeat: bool = False,
        match: Callable[[dict[str, Any]], bool] | None = None,
    ) -> None:
        self._rig.fake.script(str(route), answer, repeat=repeat, match=match)

    def unavailable(self, on: bool = True) -> None:
        self._rig.fake.set_available(not on)

    def api_calls(self, route: Route | str) -> int:
        return self._rig.fake.calls(str(route))

    async def evaluation_state(self, plant_id: PlantId) -> EvaluationState:
        return await self._rig.evaluation_state(plant_id)


class TestDecisionAdvisorConformance(DecisionAdvisorConformance):
    @pytest.fixture
    def subject(self, rig: Rig) -> Subject[DecisionAdvisor]:
        return Subject(impl=rig.advisor, clock=rig.clock, arrange=AdvisorArrange(rig))

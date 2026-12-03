"""Acceptance 6: the PhotoComparison conformance suite (tests/contracts/ai_routes.py) against the real comparer
on a migrated SQLite file, with the shared fake Claude client behind the real gateway."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from plantnurse.domain.ai import PhotoComparison
from plantnurse.domain.enums import Route, ViewType
from plantnurse.domain.ids import AttachmentId, ComparisonId, PlantId
from tests.ai.decisions.conftest import Rig
from tests.contracts.ai_routes import PhotoComparisonConformance
from tests.contracts.subject import Subject
from tests.fakes.claude_client import Answer


class CompareArrange:
    """The hooks the PhotoComparison suite uses, over the rig."""

    def __init__(self, rig: Rig) -> None:
        self._rig = rig

    async def plant(
        self, nickname: str, species_key: str | None = None, room: str | None = None
    ) -> PlantId:
        return await self._rig.plant(nickname, species_key=species_key)

    async def photo(
        self, plant_id: PlantId, view_type: ViewType = ViewType.unknown
    ) -> AttachmentId:
        return await self._rig.photo(plant_id, view_type)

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

    async def comparisons(self, plant_id: PlantId) -> tuple[ComparisonId, ...]:
        return tuple(c.id for c in await self._rig.services.health.photo_comparisons(plant_id))


class TestPhotoComparisonConformance(PhotoComparisonConformance):
    @pytest.fixture
    def subject(self, rig: Rig) -> Subject[PhotoComparison]:
        return Subject(impl=rig.comparer, clock=rig.clock, arrange=CompareArrange(rig))

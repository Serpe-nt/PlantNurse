"""Acceptance 13: the PlantIntelligence conformance suite (tests/contracts/ai_routes.py) against the real
composition (identification from T21, diagnosis, rescue and dossier from T25) on a migrated SQLite file,
with the shared fake Claude client behind the real gateway.

The suite's rescue checks need an open episode, so `Rig.plant` sets the plants it creates to stressed."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from plantnurse.ai.identify import Identifier
from plantnurse.ai.intelligence import SqlPlantIntelligence
from plantnurse.ai.species import SqlSpeciesKnowledge
from plantnurse.domain.actor import STRANGER, SYSTEM, Actor
from plantnurse.domain.ai import PlantIntelligence
from plantnurse.domain.enums import ReadingMeaning, Route, ViewType
from plantnurse.domain.ids import AttachmentId, DiagnosisId, HealthLogId, PlantId, SpeciesKey
from tests.ai.diagnosis.conftest import Rig
from tests.contracts.ai_routes import PlantIntelligenceConformance
from tests.contracts.subject import Subject
from tests.fakes.ai_routes import ADMIN, HELPER, HELPER2
from tests.fakes.claude_client import Answer


class IntelligenceArrange:
    """The hooks the PlantIntelligence suite uses, over the rig."""

    def __init__(self, rig: Rig) -> None:
        self._rig = rig
        self._n = 0

    def actor(self, name: str) -> Actor:
        return {
            "admin": ADMIN,
            "helper": HELPER,
            "helper2": HELPER2,
            "system": SYSTEM,
            "stranger": STRANGER,
        }[name]

    async def plant(
        self, nickname: str, species_key: str | None = None, room: str | None = None
    ) -> PlantId:
        return await self._rig.plant(nickname, species_key=species_key)

    async def photo(
        self, plant_id: PlantId, view_type: ViewType = ViewType.unknown
    ) -> AttachmentId:
        self._n += 1  # distinct pictures: the cache key holds the image hashes in order
        return await self._rig.photo(plant_id, (self._n % 250, 60, 90))

    async def reading(self, plant_id: PlantId, meaning: ReadingMeaning) -> None:
        await self._rig.reading(plant_id, meaning)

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

    async def diagnoses(self, plant_id: PlantId) -> tuple[DiagnosisId, ...]:
        return tuple(d.id for d in await self._rig.services.health.diagnoses(plant_id))

    async def plans(self, plant_id: PlantId) -> tuple[HealthLogId, ...]:
        return tuple(p.id for p in await self._rig.services.health.plans(plant_id))


class _DigitSpecies(SqlSpeciesKnowledge):
    """The fakes name candidates "Genus0 species0"; the real normaliser drops digits and would merge them."""

    async def resolve(self, name: str) -> SpeciesKey | None:
        return SpeciesKey(name.strip().lower())


class TestPlantIntelligenceConformance(PlantIntelligenceConformance):
    @pytest.fixture
    def subject(self, rig: Rig) -> Subject[PlantIntelligence]:
        species = _DigitSpecies(db=rig.db, gateway=rig.gateway, clock=rig.clock)
        identifier = Identifier(
            gateway=rig.gateway,
            analyses=rig.analyses,
            species=species,
            photos=lambda: rig.services.photos,
        )
        impl = SqlPlantIntelligence(
            identifier=lambda: identifier,
            diagnoser=rig.diagnoser,
            rescuer=rig.rescuer,
            dossiers=rig.dossiers,
        )
        return Subject(impl=impl, clock=rig.clock, arrange=IntelligenceArrange(rig))

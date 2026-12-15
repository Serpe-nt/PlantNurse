"""CareAdvisorConformance (tests/contracts/care_advisor.py) against the real CareAdvisor on real services."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from plantnurse.care.handlers import Handlers
from plantnurse.domain.actor import Actor, member_actor
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.enums import (
    CareKind,
    Drainage,
    GrowingMedium,
    IssueKey,
    ObservationKind,
    PestType,
    PlantStatus,
    PotSize,
    Role,
    StandingRiskKind,
    SymptomKind,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    WateringSensitivity,
)
from plantnurse.domain.ids import DiagnosisId, PlantId
from plantnurse.domain.services import CareInput, CompletionInput, UndoTarget, Users
from tests.care.conftest import CareWorld
from tests.contracts.care_advisor import CareAdvisorConformance
from tests.contracts.subject import Subject


class Arrange:
    """CareAdvisorArrange on the real services; `settle` delivers the outbox to the advisor's subscribers."""

    def __init__(self, world: CareWorld) -> None:
        self.w = world
        self._helpers = 0

    async def plant(
        self,
        *,
        medium: GrowingMedium = GrowingMedium.soil,
        sensitivity: WateringSensitivity | None = WateringSensitivity.average,
        pot_size: PotSize = PotSize.medium,
        pot_diameter_cm: float | None = None,
        pot_height_cm: float | None = None,
        drainage: Drainage = Drainage.yes,
        saucer: bool | None = None,
        canopy_width_m: float | None = None,
        crown_rot_prone: bool = False,
        water_quality_sensitive: bool = False,
        species_known: bool = True,
        new_to_home_on: date | None = None,
        status: PlantStatus = PlantStatus.healthy,
        outdoor: bool = False,
    ) -> PlantId:
        return await self.w.plant(
            medium=medium, sensitivity=sensitivity, pot_size=pot_size, pot_diameter_cm=pot_diameter_cm,
            pot_height_cm=pot_height_cm, drainage=drainage, saucer=saucer, canopy_width_m=canopy_width_m,
            crown_rot_prone=crown_rot_prone, water_quality_sensitive=water_quality_sensitive,
            species_known=species_known, new_to_home_on=new_to_home_on, status=status, outdoor=outdoor,
        )  # fmt: skip

    async def update_facts(self, plant_id: PlantId, **facts: object) -> None:
        from plantnurse.domain.ids import SpeciesKey
        from plantnurse.domain.services import PlantFactsUpdate

        if "species_key" in facts:
            key = facts.pop("species_key")
            assert isinstance(key, str)
            await self.w.inventory.set_species(self.w.admin, plant_id, SpeciesKey(key), key, None)
        if facts:
            await self.w.inventory.update_facts(self.w.admin, plant_id, PlantFactsUpdate(**facts))

    async def set_status(self, plant_id: PlantId, status: PlantStatus) -> None:
        await self.w.set_status(plant_id, status)

    async def diagnose(
        self,
        plant_id: PlantId,
        *,
        issue_key: IssueKey,
        pest_type: PestType | None = None,
        risks_noticed: tuple[StandingRiskKind, ...] = (),
    ) -> DiagnosisId:
        return await self.w.diagnose(
            plant_id, issue_key=issue_key, pest_type=pest_type, risks_noticed=risks_noticed
        )

    async def member(self, role: Role) -> Actor:
        if role is Role.admin:
            return self.w.admin
        users = self.w.container.get(Users)
        invite = await users.create_invite(self.w.admin)
        self._helpers += 1
        m = await users.redeem_invite(
            invite.code, 300000 + self._helpers, f"Helper {self._helpers}"
        )
        return member_actor(m.id, m.role)

    async def archive(self, plant_id: PlantId) -> None:
        await self.w.inventory.archive(self.w.admin, plant_id)

    async def repot(self, plant_id: PlantId, *, happened_at: datetime | None = None) -> None:
        await self.w.care.log_care(
            self.w.admin, plant_id, CareInput(kind=CareKind.repot, happened_at=happened_at)
        )
        await self.w.drain()

    async def undo_repot(self, plant_id: PlantId) -> None:
        latest = next(e for e in await self.w.care.entries(plant_id) if e.kind is CareKind.repot)
        await self.w.care.void(self.w.admin, UndoTarget(kind="care", id=latest.id))
        await self.w.drain()

    async def settle(self) -> None:
        await self.w.drain()

    async def record_symptom(
        self, plant_id: PlantId, *, observed_at: datetime | None = None
    ) -> None:
        await self.w.health.record_symptom(
            self.w.admin, plant_id, SymptomKind.drooping, observed_at=observed_at
        )

    async def record_growth(self, plant_id: PlantId) -> None:
        await self.w.health.record_growth(self.w.admin, plant_id)

    async def answer_worse(self, plant_id: PlantId) -> None:
        made = await self.w.advisor.d.occurrence(
            plant_id, TaskKind.rescue_checkpoint, TaskOrigin.rescue_checkpoint, self.w.today,
            f"arranged:checkin:{self.w.clock.now().isoformat()}",
            observation=ObservationKind.better,
        )  # fmt: skip
        await self.w.tasks.complete(
            self.w.admin,
            made.id,
            0,
            CompletionInput(response=TaskResponse.observed, observation=ObservationKind.worse),
            operation_id=f"arranged-worse-{made.id}",
        )

    async def run_daily(self) -> None:
        await self.w.drain()
        await Handlers(self.w.advisor).job_daily(self.w.clock.now())
        await self.w.drain()

    def set_today(self, local_date: date) -> None:
        self.w.set_today(local_date)

    def ai_calls(self) -> int:
        return self.w.ai.calls


class TestCareAdvisor(CareAdvisorConformance):
    @pytest.fixture
    def subject(self, world: CareWorld) -> Subject[CareAdvisor]:
        return Subject(impl=world.advisor, clock=world.clock, arrange=Arrange(world))

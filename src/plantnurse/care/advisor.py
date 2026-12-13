"""The CareAdvisor implementation: a thin facade over the parts of the package (care-advisor.md)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from plantnurse.care.deps import Deps
from plantnurse.care.patterns import Patterns
from plantnurse.care.pests import Pests
from plantnurse.care.recovery import Recovery
from plantnurse.care.report import Reports
from plantnurse.care.risks import Risks, pot_diameter
from plantnurse.care.spots import Spots
from plantnurse.care.store import Store
from plantnurse.care.technique import Techniques
from plantnurse.care.wording import GNAT_NOTE, wording_for
from plantnurse.domain.actor import Actor
from plantnurse.domain.care_advisor import (
    BestSpotAdvice,
    CheckWording,
    MonthlyReport,
    PestProtocolView,
    PlanView,
    RecoveryEpisode,
    ReportNotice,
    RoomPattern,
    StandingRisk,
    Technique,
    UpgradeSuggestion,
)
from plantnurse.domain.enums import GrowingMedium, WateringSensitivity
from plantnurse.domain.ids import MemberId, PlantId, RiskId, RoomId

if TYPE_CHECKING:
    from plantnurse.container import Container


class CareAdvisorImpl:
    def __init__(self, container: Container) -> None:
        self.d = Deps(container)
        self.store = Store(self.d)
        self.pests = Pests(self.d, self.store)
        self.risks = Risks(self.d, self.store, self.pests)
        self.techniques = Techniques(self.d, self.pests, self.store)
        self.spots = Spots(self.d, self.store)
        self.recovery = Recovery(self.d, self.store, self.pests)
        self.reports = Reports(self.d, self.store)
        self.patterns = Patterns(self.d, self.store)

    # -- standing risks ------------------------------------------------------------------------
    async def standing_risks(self, plant_id: PlantId) -> tuple[StandingRisk, ...]:
        await self.d.inventory.plant(plant_id)
        return await self.store.risks_of(plant_id)

    async def open_risks(self) -> tuple[StandingRisk, ...]:
        active = {p.id for p in await self.d.inventory.plants()}
        return tuple(r for r in await self.store.open_risks_all() if r.plant_id in active)

    async def evaluate_risks(self, plant_id: PlantId) -> tuple[StandingRisk, ...]:
        return await self.risks.evaluate(plant_id)

    async def dismiss_risk(self, actor: Actor, risk_id: RiskId, reason: str) -> StandingRisk:
        return await self.risks.dismiss(actor, risk_id, reason)

    async def room_patterns(self, room_id: RoomId | None = None) -> tuple[RoomPattern, ...]:
        return await self.patterns.room_patterns(room_id)

    # -- technique and check wording -----------------------------------------------------------
    async def technique_for(self, plant_id: PlantId) -> Technique:
        return await self.techniques.technique_for(plant_id)

    async def check_wording(self, plant_id: PlantId) -> CheckWording | None:
        plant = await self.d.inventory.plant(plant_id)
        note = GNAT_NOTE if await self.pests.has_gnats(plant_id) else None
        return wording_for(plant.medium, await self.d.sensitivity(plant), pot_diameter(plant), note)

    def check_wording_for(
        self,
        medium: GrowingMedium,
        sensitivity: WateringSensitivity | None,
        *,
        pot_diameter_cm: float | None = None,
    ) -> CheckWording | None:
        return wording_for(medium, sensitivity, pot_diameter_cm)

    # -- light advice ----------------------------------------------------------------------------
    async def best_spot(self, plant_id: PlantId) -> BestSpotAdvice:
        return await self.spots.best_spot(plant_id)

    # -- protocol state --------------------------------------------------------------------------
    async def active_pest_protocol(self, plant_id: PlantId) -> PestProtocolView | None:
        await self.d.inventory.plant(plant_id)
        return await self.pests.view(plant_id)

    async def recovery_episode(self, plant_id: PlantId) -> RecoveryEpisode | None:
        await self.d.inventory.plant(plant_id)
        return await self.recovery.episode(plant_id)

    async def upgrade_suggestion(self, plant_id: PlantId) -> UpgradeSuggestion | None:
        return await self.recovery.upgrade_suggestion(plant_id)

    async def current_plan(self, plant_id: PlantId) -> PlanView | None:
        return await self.recovery.current_plan(plant_id)

    # -- monthly report --------------------------------------------------------------------------
    async def build_report(self, month: str) -> MonthlyReport:
        return await self.reports.build(month)

    async def latest_report(self) -> MonthlyReport | None:
        return await self.reports.latest()

    async def report_ready(self) -> ReportNotice | None:
        return await self.reports.ready()

    async def mark_announced(self, month: str) -> None:
        await self.reports.announce(month)

    async def report_unseen(self, member_id: MemberId) -> bool:
        return await self.reports.unseen(member_id)

    async def mark_seen(self, member_id: MemberId) -> None:
        await self.reports.seen(member_id)

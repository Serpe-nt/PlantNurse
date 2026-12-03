"""`PlantIntelligence` (ai-routes.md): T21's identification composed with T25's diagnosis, rescue plan,
second opinion and dossier text. The protocol's permission and not-found rules are enforced in the parts."""

from __future__ import annotations

from collections.abc import Callable
from typing import Final, Protocol

from plantnurse.ai.diagnose import Diagnoser
from plantnurse.ai.dossier import Dossiers
from plantnurse.ai.rescue import RescuePlanner
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import (
    DiagnosisRequest,
    DiagnosisResult,
    DiagnosisUnavailable,
    Dossier,
    Identification,
    RescuePlanResult,
    RescueUnavailable,
    SecondOpinionResult,
)
from plantnurse.domain.enums import SecondOpinionReason
from plantnurse.domain.ids import AttachmentId, PlantId, ProtocolId

# --- starting values -----------------------------------------------------------------------------
SECOND_OPINION_DAYS: Final = (
    28  # starting value (ai-routes.md 7, rule 7): history window with no active episode
)
# -------------------------------------------------------------------------------------------------


class Identifying(Protocol):
    """What the composition needs of T21's `Identifier`."""

    async def identify(
        self, attachment_ids: tuple[AttachmentId, ...], actor: Actor, caption: str | None = None
    ) -> Identification: ...


class SqlPlantIntelligence:
    def __init__(
        self,
        *,
        identifier: Callable[[], Identifying],
        diagnoser: Diagnoser,
        rescuer: RescuePlanner,
        dossiers: Dossiers,
    ) -> None:
        self._identifier = identifier
        self._diagnoser = diagnoser
        self._rescuer = rescuer
        self._dossiers = dossiers

    async def identify(
        self, attachment_ids: tuple[AttachmentId, ...], actor: Actor, caption: str | None = None
    ) -> Identification:
        return await self._identifier().identify(attachment_ids, actor, caption)

    async def diagnose(
        self, request: DiagnosisRequest, actor: Actor
    ) -> DiagnosisResult | DiagnosisUnavailable:
        return await self._diagnoser.diagnose(request, actor)

    async def rescue_plan(
        self, plant_id: PlantId, episode_id: ProtocolId, actor: Actor
    ) -> RescuePlanResult | RescueUnavailable:
        return await self._rescuer.rescue_plan(plant_id, episode_id, actor)

    async def second_opinion(
        self, plant_id: PlantId, reason: SecondOpinionReason, actor: Actor
    ) -> SecondOpinionResult | RescueUnavailable:
        return await self._rescuer.second_opinion(plant_id, reason, actor)

    async def dossier_text(self, plant_id: PlantId) -> Dossier:
        return (await self._dossiers.ensure(plant_id)).dto()

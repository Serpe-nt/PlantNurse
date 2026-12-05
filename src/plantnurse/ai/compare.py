"""Route `photo_compare`: the `PhotoComparison` protocol (ai-routes.md PhotoComparison).

Two dated photos of one plant, the stored 1568 px copies byte for byte, earlier then later. The analyses cache
answers a repeat of the ordered pair with no API call. `better`, `same` and `worse` are recorded once through
Health as the system actor; `inconclusive` (and every refusal or outage) is returned and recorded nowhere.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Final
from zoneinfo import ZoneInfo

from plantnurse.ai.analyses import Analyses, AnalysisKey, StoredAnalysis
from plantnurse.ai.dossier import Dossiers, allow_list
from plantnurse.ai.errors import DateGuardViolation, LayoutError
from plantnurse.ai.gateway import Binding, CallContext, Gateway
from plantnurse.ai.guard_context import Ports
from plantnurse.ai.images import RouteImages, fetch
from plantnurse.ai.late import Late
from plantnurse.ai.layout import Parts, latest_prompt, load_prompt
from plantnurse.ai.routes import PROMPT_SHARED, ROUTES
from plantnurse.ai.schemas import decisions as schema
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.ai import (
    CompareOutput,
    ComparisonResult,
    InconclusiveReason,
    RouteSpec,
)
from plantnurse.domain.enums import ComparisonOutcome, Route, ViewType
from plantnurse.domain.errors import AIError, AIUnavailable, ValidationFailed
from plantnurse.domain.ids import AnalysisId, AttachmentId, ComparisonId, PlantId
from plantnurse.domain.services import Attachment, Plant

logger = logging.getLogger(__name__)

# --- starting values -----------------------------------------------------------------------------
EARLIER_SEARCH: Final = (
    200  # starting value: newest earlier attachments searched for the automatic pair
)
# -------------------------------------------------------------------------------------------------


class PhotoComparer:
    def __init__(
        self,
        *,
        gateway: Gateway,
        analyses: Analyses,
        late: Late,
        dossiers: Dossiers,
        ports: Ports,
        routes: Mapping[Route, RouteSpec] = ROUTES,
        binding: Binding | None = None,
    ) -> None:
        self._gateway = gateway
        self._analyses = analyses
        self._late = late
        self._dossiers = dossiers
        self._ports = ports
        self._spec = routes[Route.photo_compare]
        self._binding = binding or Binding(
            load_prompt(PROMPT_SHARED), latest_prompt(self._spec.prompt_name), CompareOutput
        )

    async def compare(
        self,
        plant_id: PlantId,
        later_attachment_id: AttachmentId,
        earlier_attachment_id: AttachmentId | None = None,
    ) -> ComparisonResult:
        ports = self._ports
        plant = await ports.inventory.plant(plant_id)
        later = await ports.photos.attachment(later_attachment_id)
        if later.plant_id != plant.id:
            raise ValidationFailed("attachment_id", "other_plant")
        earlier = (
            await self._given_earlier(plant.id, later, earlier_attachment_id)
            if earlier_attachment_id is not None
            else await self._pick_earlier(plant.id, later)
        )
        if earlier is None:
            return self._inconclusive(plant.id, None, later.id, "no_earlier_photo")
        images = await fetch(
            ports.photos,
            (earlier.id, later.id),
            Route.photo_compare,
            {Route.photo_compare: self._spec},
        )
        key = AnalysisKey(
            route=Route.photo_compare,
            model=self._spec.model,
            effort=self._spec.effort,
            prompt_shared=self._binding.a.version,
            prompt_route=self._binding.r.version,
            schema_hash=schema.wire(CompareOutput)[1],
            image_hashes=images.hashes,
            extra={"plant_id": plant.id, "plant_revision": plant.revision},
        )
        async with self._late.lock(key):
            stored = await self._analyses.get(key)
            if stored is not None:
                return await self._from_stored(plant, earlier, later, stored)
            return await self._call(plant, earlier, later, key, images)

    # -- helpers ---------------------------------------------------------------------------------
    async def _given_earlier(
        self, plant_id: PlantId, later: Attachment, earlier_id: AttachmentId
    ) -> Attachment:
        earlier = await self._ports.photos.attachment(earlier_id)
        if earlier.plant_id != plant_id:
            raise ValidationFailed("attachment_id", "other_plant")
        if earlier.attached_at >= later.attached_at:
            raise ValidationFailed("earlier_attachment_id", "not_earlier")
        return earlier

    async def _pick_earlier(self, plant_id: PlantId, later: Attachment) -> Attachment | None:
        """The latest earlier attachment with the same stored view type; any view type when the later
        one's is unknown or none matches (PhotoComparison rule 2)."""
        before = await self._ports.photos.attachments(
            plant_id, limit=EARLIER_SEARCH, before=later.attached_at
        )  # newest first
        candidates = [a for a in before if a.id != later.id]
        if later.view_type is not ViewType.unknown:
            same = next((a for a in candidates if a.view_type is later.view_type), None)
            if same is not None:
                return same
        return candidates[0] if candidates else None

    async def _call(
        self,
        plant: Plant,
        earlier: Attachment,
        later: Attachment,
        key: AnalysisKey,
        images: RouteImages,
    ) -> ComparisonResult:
        ports = self._ports
        try:
            dossier = await self._dossiers.ensure(plant.id)
        except DateGuardViolation:  # a volatile value reached the dossier: the non-model path
            logger.error("photo_compare dossier refused", extra={"plant_id": int(plant.id)})
            return self._inconclusive(plant.id, earlier.id, later.id, "invalid_output")
        zone = ZoneInfo(await ports.household.time_zone())

        def line(label: str, a: Attachment) -> str:
            day = a.attached_at.astimezone(zone).date().isoformat()
            return f"{label} photo: attached {day}, stored view type {a.view_type.value}"

        parts = Parts(
            dossier=dossier.text,
            images=images.images,
            input_text="\n".join([line("Earlier", earlier), line("Later", later)]),
            allow=allow_list(dossier.text),
        )
        try:
            result = await self._gateway.run(
                Route.photo_compare,
                parts,
                binding=self._binding,
                postprocess=schema.clamp_compare(),
                ctx=CallContext(plant_id=plant.id),
            )
        except AIUnavailable:
            return self._inconclusive(plant.id, earlier.id, later.id, "unavailable")
        except (
            DateGuardViolation,
            LayoutError,
        ):  # a bug in a prompt or the dossier: the non-model path
            logger.error("photo_compare request not built", extra={"plant_id": int(plant.id)})
            return self._inconclusive(plant.id, earlier.id, later.id, "invalid_output")
        except AIError:  # AIRequestRejected: already logged at error level by the gateway
            return self._inconclusive(plant.id, earlier.id, later.id, "unavailable")
        output = result.output
        if not result.ok or not isinstance(output, CompareOutput):
            return self._inconclusive(
                plant.id,
                earlier.id,
                later.id,
                "refused"
                if result.outcome == "refused"
                else ("truncated" if result.outcome == "truncated" else "invalid_output"),
            )
        inconclusive = output.outcome is ComparisonOutcome.inconclusive
        # an inconclusive answer has nothing to apply, so a changed plant does not supersede it
        applicable = inconclusive or await self._late.revision_open(
            ports.inventory, plant.id, plant.revision
        )
        kept = await self._late.store(
            key,
            output.model_dump(mode="json"),
            served_model=result.served_model,
            fallback_served=result.fallback_served,
            plant_id=plant.id,
            plant_revision=plant.revision,
            applicable=applicable,
        )
        await self._learn_views(earlier, later, output)
        comparison_id = None
        if applicable and not inconclusive:
            record = await ports.health.record_photo_comparison(
                SYSTEM,
                plant.id,
                earlier.id,
                later.id,
                output.outcome,
                output.evidence,
                analysis_id=None if kept.analysis_id is None else AnalysisId(kept.analysis_id),
            )
            comparison_id = record.id
        return self._result(
            plant.id, earlier.id, later.id, output, comparison_id, not applicable, False
        )

    async def _learn_views(
        self, earlier: Attachment, later: Attachment, output: CompareOutput
    ) -> None:
        """After an ok answer an attachment whose stored view type is unknown gets the model's (rule 6)."""
        for attachment, seen in ((earlier, output.earlier_view), (later, output.later_view)):
            if attachment.view_type is ViewType.unknown and seen is not ViewType.unknown:
                await self._ports.photos.set_view_type(SYSTEM, attachment.id, seen)

    async def _from_stored(
        self, plant: Plant, earlier: Attachment, later: Attachment, stored: StoredAnalysis
    ) -> ComparisonResult:
        """A cache hit: the stored answer and the comparison already recorded for it. A stored answer that was
        never recorded (a crash between the two writes) is recorded now, still without an API call."""
        output = CompareOutput.model_validate(stored.result)
        if output.outcome is ComparisonOutcome.inconclusive:
            return self._result(plant.id, earlier.id, later.id, output, None, False, True)
        records = await self._ports.health.photo_comparisons(plant.id)
        existing = next(
            (
                r
                for r in records
                if (r.earlier_attachment_id, r.later_attachment_id, r.outcome, r.evidence)
                == (earlier.id, later.id, output.outcome, output.evidence)
            ),
            None,
        )
        if existing is not None:
            return self._result(plant.id, earlier.id, later.id, output, existing.id, False, True)
        if stored.superseded or not await self._late.revision_open(
            self._ports.inventory, plant.id, plant.revision
        ):
            return self._result(plant.id, earlier.id, later.id, output, None, True, True)
        record = await self._ports.health.record_photo_comparison(
            SYSTEM,
            plant.id,
            earlier.id,
            later.id,
            output.outcome,
            output.evidence,
            analysis_id=AnalysisId(stored.id),
        )
        return self._result(plant.id, earlier.id, later.id, output, record.id, False, True)

    @staticmethod
    def _result(
        plant_id: PlantId,
        earlier: AttachmentId,
        later: AttachmentId,
        output: CompareOutput,
        comparison_id: ComparisonId | None,
        superseded: bool,
        from_cache: bool,
    ) -> ComparisonResult:
        inconclusive = output.outcome is ComparisonOutcome.inconclusive
        return ComparisonResult(
            plant_id=plant_id,
            earlier_attachment_id=earlier,
            later_attachment_id=later,
            outcome=output.outcome,
            evidence=output.evidence,
            inconclusive_reason=output.inconclusive_reason if inconclusive else None,
            retake_hint=output.retake_hint if inconclusive else None,
            comparison_id=comparison_id,
            superseded=superseded,
            from_cache=from_cache,
        )

    @staticmethod
    def _inconclusive(
        plant_id: PlantId,
        earlier: AttachmentId | None,
        later: AttachmentId,
        reason: InconclusiveReason,
    ) -> ComparisonResult:
        return ComparisonResult(
            plant_id=plant_id,
            earlier_attachment_id=earlier,
            later_attachment_id=later,
            outcome=ComparisonOutcome.inconclusive,
            evidence="",
            inconclusive_reason=reason,
            retake_hint=None,
            comparison_id=None,
            superseded=False,
            from_cache=False,
        )

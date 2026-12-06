"""Route `diagnose`: a typed diagnosis of one plant (ai-routes.md PlantIntelligence rules 4 and 5).

Layout: B (the dossier), the photos (stored 2576 px copies, byte for byte), the input text, then G (today's
facts and the guarded advice) as a system message. Reuse before calling: the analyses cache answers a repeat
with the same images, note and plant facts. A refused, truncated or invalid answer is "could not diagnose"
(no actions, ask for a soil check). Only an `ok` result served by the requested model is stored; a result
that comes back after the plant changed is stored as superseded history and applied nowhere.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Final
from zoneinfo import ZoneInfo

from plantnurse.ai.analyses import Analyses, AnalysisKey, StoredAnalysis
from plantnurse.ai.dossier import Dossiers, allow_list
from plantnurse.ai.errors import DateGuardViolation
from plantnurse.ai.fence import fence
from plantnurse.ai.gateway import Binding, CallContext, Gateway
from plantnurse.ai.guard_context import Ports, build_guard, care_flags
from plantnurse.ai.images import RouteImages, fetch
from plantnurse.ai.late import Late
from plantnurse.ai.layout import Parts, latest_prompt, load_prompt
from plantnurse.ai.routes import FENCE_CAPS, PROMPT_SHARED, ROUTES
from plantnurse.ai.schemas import diagnose as schema
from plantnurse.clock import Clock
from plantnurse.domain.actor import SYSTEM, Actor
from plantnurse.domain.ai import (
    AiFailureKind,
    DiagnoseOutput,
    DiagnosisRequest,
    DiagnosisResult,
    DiagnosisUnavailable,
    RouteSpec,
)
from plantnurse.domain.canonical import content_hash
from plantnurse.domain.enums import ActorKind, Route
from plantnurse.domain.errors import PermissionDenied, ValidationFailed
from plantnurse.domain.ids import AnalysisId, DiagnosisId, PlantId
from plantnurse.domain.services import DiagnosisContent, Plant

logger = logging.getLogger(__name__)

# --- starting values -----------------------------------------------------------------------------
RECENT_DAYS: Final = (
    14  # starting value (ai-routes.md 3.1): care and readings sent with a diagnosis
)
MAX_PHOTOS: Final = 3  # contract: 0 to 3 photos
MODEL_TEXT_CAP: Final = FENCE_CAPS[
    "note"
]  # starting value 2,000: an earlier diagnosis or plan, fenced
# -------------------------------------------------------------------------------------------------

_ALLOWED = (ActorKind.admin, ActorKind.helper, ActorKind.system)
NO_NOTE = "none"


def failure_kind(outcome: str) -> AiFailureKind:
    if outcome == "refused":
        return "refused"
    if outcome == "truncated":
        return "truncated"
    return "invalid_output"


def content_text(content: DiagnosisContent) -> str:
    """A diagnosis as plain text, for the input of a later request (it goes inside a model fence)."""
    lines = [f"issue key: {content.issue_key.value}", f"summary: {content.summary}"]
    lines.extend(
        f"cause {c.issue.value}: {c.label}; evidence: {c.evidence}" for c in content.causes
    )
    lines.extend(f"action {a.action.value}: {a.wording}" for a in content.actions)
    if content.follow_up is not None:
        lines.append(
            f"follow-up in {content.follow_up.due_in_days} days: {content.follow_up.observation.value}"
        )
    return "\n".join(lines)


class Diagnoser:
    def __init__(
        self,
        *,
        gateway: Gateway,
        analyses: Analyses,
        late: Late,
        dossiers: Dossiers,
        ports: Ports,
        clock: Clock,
        routes: Mapping[Route, RouteSpec] = ROUTES,
        binding: Binding | None = None,
    ) -> None:
        self._gateway = gateway
        self._analyses = analyses
        self._late = late
        self._dossiers = dossiers
        self._ports = ports
        self._clock = clock
        self._spec = routes[Route.diagnose]
        self._binding = binding or Binding(
            load_prompt(PROMPT_SHARED), latest_prompt(self._spec.prompt_name), schema.OUTPUT_MODEL
        )

    async def diagnose(
        self, request: DiagnosisRequest, actor: Actor
    ) -> DiagnosisResult | DiagnosisUnavailable:
        if actor.kind not in _ALLOWED:
            raise PermissionDenied("diagnose", actor.kind)
        ports = self._ports
        plant = await ports.inventory.plant(request.plant_id)
        ids = tuple(request.attachment_ids)
        if len(ids) > MAX_PHOTOS or len(set(ids)) != len(ids):
            raise ValidationFailed("attachment_ids", "count")
        views = []
        for attachment_id in ids:
            attachment = await ports.photos.attachment(attachment_id)  # NotFound for an unknown one
            if attachment.plant_id != plant.id:
                raise ValidationFailed("attachment_ids", "other_plant")
            views.append(attachment.view_type.value)
        images = await fetch(ports.photos, ids, Route.diagnose, {Route.diagnose: self._spec})
        try:
            dossier = await self._dossiers.ensure(plant.id)
        except DateGuardViolation:  # a volatile value reached the dossier: the non-model path
            logger.error("diagnose dossier refused", extra={"plant_id": int(plant.id)})
            return self._unavailable(plant.id, "invalid_output")
        guard = await build_guard(ports, self._clock, plant)
        recent = await self._recent(plant)
        note = (request.note or "").strip() or None
        symptoms = tuple(sorted(s.value for s in request.symptoms))
        advice = guard.advice
        facts_hash = content_hash(
            {
                "dossier": dossier.facts_hash,
                "symptoms": symptoms,
                "note": note,
                "readings": recent.reading_ids,
                "care": recent.care_ids,
                "advice": None
                if advice is None
                else {
                    "action": advice.action,
                    "feed": advice.feed,
                    "holds": sorted(h.kind for h in advice.holds),
                },
            }
        )
        key = AnalysisKey(
            route=Route.diagnose,
            model=self._spec.model,
            effort=self._spec.effort,
            prompt_shared=self._binding.a.version,
            prompt_route=self._binding.r.version,
            schema_hash=schema.wire()[1],
            image_hashes=images.hashes,
            caption=note,
            extra={
                "plant_id": plant.id,
                "plant_revision": plant.revision,
                "facts_hash": facts_hash,
            },
        )
        async with self._late.lock(key):
            stored = await self._analyses.get(key)
            if stored is not None:
                return await self._from_stored(plant, stored)
            return await self._call(
                plant,
                actor,
                key,
                images,
                dossier.text,
                guard.text,
                symptoms,
                note,
                recent.text,
                views,
            )

    # -- helpers ---------------------------------------------------------------------------------
    async def _recent(self, plant: Plant) -> _Recent:
        ports = self._ports
        since = self._clock.now() - timedelta(days=RECENT_DAYS)
        zone = ZoneInfo(await ports.household.time_zone())
        entries = sorted(
            await ports.care.entries(plant.id, since=since), key=lambda e: e.happened_at
        )
        readings = sorted(
            await ports.care.readings(plant.id, since=since), key=lambda r: r.happened_at
        )
        cycle = await ports.care.care_cycle(plant.id)

        def day(at: datetime) -> str:
            return at.astimezone(zone).date().isoformat()

        lines: list[str] = []
        latest = cycle.current_reading
        lines.append(
            "Latest reading: none"
            if latest is None
            else f"Latest reading: {latest.check_kind.value} {latest.level.value} "
            f"({latest.meaning.value}) on {day(latest.happened_at)}"
        )
        lines.append(f"Care in the last {RECENT_DAYS} days:")
        for e in entries:
            amount = "" if e.amount_ml is None else f", {e.amount_ml} ml"
            strength = "" if e.strength is None else f", {e.strength.value} strength"
            lines.append(f"- {day(e.happened_at)} {e.kind.value}{amount}{strength}{care_flags(e)}")
        if not entries:
            lines.append("- none")
        lines.append(f"Readings in the last {RECENT_DAYS} days:")
        for r in readings:
            lines.append(
                f"- {day(r.happened_at)} {r.check_kind.value}: {r.level.value} ({r.meaning.value})"
            )
        if not readings:
            lines.append("- none")
        return _Recent(
            "\n".join(lines),
            tuple(sorted(int(r.id) for r in readings)),
            tuple(sorted(int(e.id) for e in entries)),
        )

    async def _open_text(self, plant_id: PlantId) -> str:
        open_diagnosis = await self._ports.health.open_diagnosis(plant_id)
        if open_diagnosis is None:
            return "Open diagnosis: none"
        text = fence(
            "open_diagnosis", "model", content_text(open_diagnosis.content), MODEL_TEXT_CAP
        )
        return f"Open diagnosis: {text}"

    async def _call(
        self,
        plant: Plant,
        actor: Actor,
        key: AnalysisKey,
        images: RouteImages,
        dossier_text: str,
        guard_text: str,
        symptoms: tuple[str, ...],
        note: str | None,
        recent_text: str,
        views: list[str],
    ) -> DiagnosisResult | DiagnosisUnavailable:
        symptom_line = ", ".join(symptoms) if symptoms else NO_NOTE
        note_line = (
            NO_NOTE
            if note is None
            else fence("member_note", "user", note, FENCE_CAPS["symptom_note"])
        )
        photo_line = (
            "Photos: none attached"
            if not views
            else f"Photos: {len(views)} attached, view types {', '.join(views)}"
        )
        input_text = "\n".join(
            [
                f"Symptoms ticked: {symptom_line}",
                f"Member's note: {note_line}",
                recent_text,
                await self._open_text(plant.id),
                photo_line,
            ]
        )
        parts = Parts(
            dossier=dossier_text,
            images=images.images,
            input_text=input_text,
            guard=guard_text,
            allow=allow_list(dossier_text),
        )
        try:
            result = await self._gateway.run(
                Route.diagnose,
                parts,
                binding=self._binding,
                postprocess=schema.clamp(),
                ctx=CallContext(plant_id=plant.id, member_id=actor.member_id),
            )
        except DateGuardViolation:  # a bug in a prompt or the dossier: take the non-model path
            logger.error("diagnose request refused by the date guard")
            return self._unavailable(plant.id, "invalid_output")
        output = result.output
        if not result.ok or not isinstance(output, DiagnoseOutput):
            return self._unavailable(plant.id, failure_kind(result.outcome))
        applicable = await self._late.revision_open(self._ports.inventory, plant.id, plant.revision)
        kept = await self._late.store(
            key,
            output.model_dump(mode="json"),
            served_model=result.served_model,
            fallback_served=result.fallback_served,
            plant_id=plant.id,
            plant_revision=plant.revision,
            applicable=applicable,
        )
        served = result.served_model or self._spec.model
        if not applicable:
            return self._result(plant.id, output, None, True, False, served)
        diagnosis = await self._ports.health.record_diagnosis(
            SYSTEM,
            plant.id,
            output.content,
            analysis_id=None if kept.analysis_id is None else AnalysisId(kept.analysis_id),
        )
        return self._result(plant.id, output, diagnosis.id, False, False, served)

    async def _from_stored(self, plant: Plant, stored: StoredAnalysis) -> DiagnosisResult:
        """A cache hit: the stored result and the diagnosis already recorded for it. A stored result that
        was never recorded (a crash between the two writes) is recorded now, still without an API call."""
        output = DiagnoseOutput.model_validate(stored.result)
        health = self._ports.health
        existing = next(
            (d for d in await health.diagnoses(plant.id) if d.analysis_id == stored.id), None
        )
        if existing is not None:
            return self._result(plant.id, output, existing.id, False, True, stored.served_model)
        if stored.superseded or not await self._late.revision_open(
            self._ports.inventory, plant.id, plant.revision
        ):
            return self._result(plant.id, output, None, True, True, stored.served_model)
        diagnosis = await health.record_diagnosis(
            SYSTEM, plant.id, output.content, analysis_id=AnalysisId(stored.id)
        )
        return self._result(plant.id, output, diagnosis.id, False, True, stored.served_model)

    @staticmethod
    def _result(
        plant_id: PlantId,
        output: DiagnoseOutput,
        diagnosis_id: DiagnosisId | None,
        superseded: bool,
        from_cache: bool,
        served_model: str,
    ) -> DiagnosisResult:
        return DiagnosisResult(
            kind="diagnosed",
            plant_id=plant_id,
            content=output.content,
            confidence=output.confidence,
            diagnosis_id=diagnosis_id,
            superseded=superseded,
            from_cache=from_cache,
            served_model=served_model,
        )

    @staticmethod
    def _unavailable(plant_id: PlantId, reason: AiFailureKind) -> DiagnosisUnavailable:
        return DiagnosisUnavailable(
            kind="could_not_diagnose", plant_id=plant_id, reason=reason, ask_soil_check=True
        )


class _Recent:
    __slots__ = ("care_ids", "reading_ids", "text")

    def __init__(self, text: str, reading_ids: tuple[int, ...], care_ids: tuple[int, ...]) -> None:
        self.text = text
        self.reading_ids = reading_ids
        self.care_ids = care_ids

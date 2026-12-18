"""Route `rescue_plan` (Opus): the rescue plan and the second opinion (ai-routes.md PlantIntelligence rules 6, 7).

One-shot requests built from the dossier, the latest diagnosis or the full history, and G: never a
continuation of a chat and never carrying earlier assistant content, no cache marker. Admin and system
actors only. A refused, truncated or failed request is "unavailable": nothing is stored and the caller keeps
its check-first default. The rescue plan is cached per episode; the second opinion per plant revision,
reason and history.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Final
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from plantnurse.ai.analyses import Analyses, AnalysisKey, StoredAnalysis
from plantnurse.ai.diagnose import MODEL_TEXT_CAP, content_text, failure_kind
from plantnurse.ai.dossier import Dossiers, allow_list
from plantnurse.ai.errors import DateGuardViolation
from plantnurse.ai.fence import fence
from plantnurse.ai.gateway import Binding, CallContext, Gateway, Postprocess
from plantnurse.ai.guard_context import Ports, build_guard, care_flags
from plantnurse.ai.images import RouteImages, fetch
from plantnurse.ai.late import Late
from plantnurse.ai.layout import Parts, latest_prompt, load_prompt
from plantnurse.ai.routes import FENCE_CAPS, PROMPT_SHARED, ROUTES
from plantnurse.ai.schemas import rescue as schema
from plantnurse.clock import Clock
from plantnurse.domain.actor import SYSTEM, Actor
from plantnurse.domain.ai import (
    AiFailureKind,
    RescueOutput,
    RescuePlanResult,
    RescueUnavailable,
    RouteSpec,
    SecondOpinionOutput,
    SecondOpinionResult,
)
from plantnurse.domain.canonical import canonical_json, content_hash
from plantnurse.domain.enums import ActorKind, PlanKind, Route, SecondOpinionReason
from plantnurse.domain.errors import PermissionDenied
from plantnurse.domain.ids import DiagnosisId, HealthLogId, PlantId, ProtocolId
from plantnurse.domain.services import DiagnosisContent, HealthLogEntry, Plant, StagedPlan

logger = logging.getLogger(__name__)

# --- starting values -----------------------------------------------------------------------------
RESCUE_PHOTOS: Final = 2  # starting value (ai-routes.md 3.1): the plant's latest attachments sent
HISTORY_LINE_CAP: Final = FENCE_CAPS["symptom_note"]  # starting value 500: one history line, fenced
# -------------------------------------------------------------------------------------------------

_ALLOWED = (ActorKind.admin, ActorKind.system)


def _payload_text(entry: HealthLogEntry) -> str:
    return canonical_json(dict(entry.payload or {})).decode("utf-8")


class RescuePlanner:
    def __init__(
        self,
        *,
        gateway: Gateway,
        analyses: Analyses,
        late: Late,
        dossiers: Dossiers,
        ports: Ports,
        clock: Clock,
        second_opinion_days: int,
        routes: Mapping[Route, RouteSpec] = ROUTES,
    ) -> None:
        self._gateway = gateway
        self._analyses = analyses
        self._late = late
        self._dossiers = dossiers
        self._ports = ports
        self._clock = clock
        self._days = second_opinion_days
        self._spec = routes[Route.rescue_plan]
        a, r = load_prompt(PROMPT_SHARED), latest_prompt(self._spec.prompt_name)
        self._rescue = Binding(a, r, schema.RESCUE_MODEL)
        self._opinion = Binding(a, r, schema.OPINION_MODEL)

    # -- rescue plan -----------------------------------------------------------------------------
    async def rescue_plan(
        self, plant_id: PlantId, episode_id: ProtocolId, actor: Actor
    ) -> RescuePlanResult | RescueUnavailable:
        if actor.kind not in _ALLOWED:
            raise PermissionDenied("rescue_plan", actor.kind)
        ports = self._ports
        plant = await ports.inventory.plant(plant_id)
        # one plan per episode (ai-routes.md 7 rule 6): the key is (plant, episode) only, so a new photo
        # or a different diagnosis never causes a second call for the same episode
        key = self._key(
            self._rescue, (), {"kind": "rescue", "plant_id": plant.id, "episode_id": episode_id}
        )
        async with self._late.lock(key):
            stored = await self._analyses.get(key)
            recorded = await self._recorded_rescue(plant.id, episode_id)
            if recorded is not None:  # also covers a fallback-served plan, which is never stored
                return self._rescue_from_recorded(plant.id, episode_id, recorded, stored)
            if stored is not None:
                return await self._rescue_from_stored(plant, episode_id, stored)
            recent = await ports.photos.attachments(plant_id, limit=RESCUE_PHOTOS)
            images = (
                await fetch(
                    ports.photos,
                    tuple(a.id for a in recent),
                    Route.rescue_plan,
                    {Route.rescue_plan: self._spec},
                )
                if recent
                else RouteImages(())
            )
            diagnosis = await self._latest_diagnosis(plant_id)
            latest = (
                "none"
                if diagnosis is None
                else fence("latest_diagnosis", "model", content_text(diagnosis[1]), MODEL_TEXT_CAP)
            )
            input_text = f"INPUT KIND: rescue\nLatest diagnosis: {latest}"
            call = await self._call(
                plant, actor, self._rescue, schema.clamp_rescue(), images, input_text
            )
            if isinstance(call, RescueUnavailable):
                return call
            output, served, fallback = call
            assert isinstance(output, RescueOutput)
            applicable = await self._late.episode_open(ports.inventory, plant.id)
            await self._late.store(
                key,
                output.model_dump(mode="json"),
                served_model=served,
                fallback_served=fallback,
                plant_id=plant.id,
                plant_revision=None,
                applicable=applicable,
            )
            model = served or self._spec.model
            if not applicable:
                return self._rescue_result(plant.id, episode_id, output, None, True, False, model)
            entry = await self._record_rescue(plant.id, episode_id, output, diagnosis)
            return self._rescue_result(plant.id, episode_id, output, entry.id, False, False, model)

    async def _recorded_rescue(
        self, plant_id: PlantId, episode_id: ProtocolId
    ) -> HealthLogEntry | None:
        """The rescue plan Health already holds for this episode (its identity is the protocol id)."""
        plans = await self._ports.health.plans(plant_id, kinds=(PlanKind.rescue,))
        return next((e for e in plans if e.protocol_id == episode_id), None)

    def _rescue_from_recorded(
        self,
        plant_id: PlantId,
        episode_id: ProtocolId,
        entry: HealthLogEntry,
        stored: StoredAnalysis | None,
    ) -> RescuePlanResult:
        """The recorded plan, no call. The summary is not kept in Health, so it comes from the stored result
        when there is one (a fallback-served result is not stored: the summary is then empty)."""
        plan = StagedPlan.model_validate(dict(entry.payload or {}))
        summary = "" if stored is None else RescueOutput.model_validate(stored.result).summary
        return RescuePlanResult(
            kind="rescue_plan",
            plant_id=plant_id,
            episode_id=episode_id,
            summary=summary,
            plan=plan,
            health_log_id=entry.id,
            superseded=False,
            from_cache=True,
            served_model=self._spec.model if stored is None else stored.served_model,
        )

    async def _record_rescue(
        self,
        plant_id: PlantId,
        episode_id: ProtocolId,
        output: RescueOutput,
        diagnosis: tuple[DiagnosisId | None, DiagnosisContent] | None,
    ) -> HealthLogEntry:
        entry = await self._ports.health.record_plan(
            SYSTEM,
            plant_id,
            PlanKind.rescue,
            output.plan,
            diagnosis_id=None if diagnosis is None else diagnosis[0],
            protocol_id=episode_id,
        )
        await self._set_standing(plant_id, output.plan.standing_instructions)
        return entry

    async def _set_standing(self, plant_id: PlantId, standing: str) -> None:
        """The plan is already recorded; a refused rebuild leaves the stored dossier and the next ensure retries."""
        try:
            await self._dossiers.set_fields(plant_id, standing=standing)
        except DateGuardViolation:
            logger.error("dossier rebuild refused after a plan", extra={"plant_id": int(plant_id)})

    async def _rescue_from_stored(
        self, plant: Plant, episode_id: ProtocolId, stored: StoredAnalysis
    ) -> RescuePlanResult | RescueUnavailable:
        """A cache hit: the stored result and the plan already recorded for this episode. A stored result
        that was never recorded is recorded now, still without an API call."""
        output = RescueOutput.model_validate(stored.result)
        plans = await self._ports.health.plans(plant.id, kinds=(PlanKind.rescue,))
        entry = next((e for e in plans if e.protocol_id == episode_id), None)
        if entry is not None:
            return self._rescue_result(
                plant.id, episode_id, output, entry.id, False, True, stored.served_model
            )
        if stored.superseded or not await self._late.episode_open(self._ports.inventory, plant.id):
            return self._rescue_result(
                plant.id, episode_id, output, None, True, True, stored.served_model
            )
        recorded = await self._record_rescue(
            plant.id, episode_id, output, await self._latest_diagnosis(plant.id)
        )
        return self._rescue_result(
            plant.id, episode_id, output, recorded.id, False, True, stored.served_model
        )

    @staticmethod
    def _rescue_result(
        plant_id: PlantId,
        episode_id: ProtocolId,
        output: RescueOutput,
        log_id: HealthLogId | None,
        superseded: bool,
        from_cache: bool,
        served_model: str,
    ) -> RescuePlanResult:
        return RescuePlanResult(
            kind="rescue_plan",
            plant_id=plant_id,
            episode_id=episode_id,
            summary=output.summary,
            plan=output.plan,
            health_log_id=log_id,
            superseded=superseded,
            from_cache=from_cache,
            served_model=served_model,
        )

    # -- second opinion --------------------------------------------------------------------------
    async def second_opinion(
        self, plant_id: PlantId, reason: SecondOpinionReason, actor: Actor
    ) -> SecondOpinionResult | RescueUnavailable:
        if actor.kind not in _ALLOWED:
            raise PermissionDenied("second_opinion", actor.kind)
        ports = self._ports
        plant = await ports.inventory.plant(plant_id)
        advisor = ports.advisor
        episode = await advisor.recovery_episode(plant_id) if advisor is not None else None
        now = self._clock.now()
        since = episode.started_at if episode is not None else now - timedelta(days=self._days)
        input_text = await self._history(plant, reason, since)
        episode_id = None if episode is None else episode.episode_id
        key = self._key(
            self._opinion,
            (),
            {
                "kind": "second_opinion",
                "plant_id": plant.id,
                "plant_revision": plant.revision,
                "reason": reason.value,
                "history_hash": content_hash(input_text),
            },
        )
        async with self._late.lock(key):
            stored = await self._analyses.get(key)
            if stored is not None:
                return await self._opinion_from_stored(plant, reason, episode_id, stored)
            call = await self._call(
                plant, actor, self._opinion, schema.clamp_opinion(), RouteImages(()), input_text
            )
            if isinstance(call, RescueUnavailable):
                return call
            output, served, fallback = call
            assert isinstance(output, SecondOpinionOutput)
            applicable = await self._opinion_applicable(plant, episode_id)
            await self._late.store(
                key,
                output.model_dump(mode="json"),
                served_model=served,
                fallback_served=fallback,
                plant_id=plant.id,
                plant_revision=plant.revision,
                applicable=applicable,
            )
            model = served or self._spec.model
            if not applicable:
                return self._opinion_result(plant.id, reason, output, None, True, False, model)
            entry = await self._record_opinion(plant.id, episode_id, output)
            return self._opinion_result(plant.id, reason, output, entry.id, False, False, model)

    async def _opinion_applicable(self, plant: Plant, episode_id: ProtocolId | None) -> bool:
        if episode_id is not None:  # episode stamp
            return await self._late.episode_open(self._ports.inventory, plant.id)
        return await self._late.revision_open(self._ports.inventory, plant.id, plant.revision)

    async def _record_opinion(
        self, plant_id: PlantId, episode_id: ProtocolId | None, output: SecondOpinionOutput
    ) -> HealthLogEntry:
        diagnosis = await self._latest_diagnosis(plant_id)
        entry = await self._ports.health.record_plan(
            SYSTEM,
            plant_id,
            PlanKind.second_opinion,
            output.opinion,
            diagnosis_id=None if diagnosis is None else diagnosis[0],
            protocol_id=episode_id,
        )
        revised = output.opinion.revised_plan
        if revised is not None:
            await self._set_standing(plant_id, revised.standing_instructions)
        return entry

    async def _opinion_from_stored(
        self,
        plant: Plant,
        reason: SecondOpinionReason,
        episode_id: ProtocolId | None,
        stored: StoredAnalysis,
    ) -> SecondOpinionResult:
        output = SecondOpinionOutput.model_validate(stored.result)
        wanted = content_hash(output.opinion)
        plans = await self._ports.health.plans(plant.id, kinds=(PlanKind.second_opinion,))
        entry = next((e for e in plans if content_hash(dict(e.payload or {})) == wanted), None)
        if entry is not None:
            return self._opinion_result(
                plant.id, reason, output, entry.id, False, True, stored.served_model
            )
        if stored.superseded or not await self._opinion_applicable(plant, episode_id):
            return self._opinion_result(
                plant.id, reason, output, None, True, True, stored.served_model
            )
        recorded = await self._record_opinion(plant.id, episode_id, output)
        return self._opinion_result(
            plant.id, reason, output, recorded.id, False, True, stored.served_model
        )

    @staticmethod
    def _opinion_result(
        plant_id: PlantId,
        reason: SecondOpinionReason,
        output: SecondOpinionOutput,
        log_id: HealthLogId | None,
        superseded: bool,
        from_cache: bool,
        served_model: str,
    ) -> SecondOpinionResult:
        return SecondOpinionResult(
            kind="second_opinion",
            plant_id=plant_id,
            reason=reason,
            opinion=output.opinion,
            health_log_id=log_id,
            superseded=superseded,
            from_cache=from_cache,
            served_model=served_model,
        )

    # -- shared ----------------------------------------------------------------------------------
    def _key(
        self, binding: Binding, image_hashes: tuple[str, ...], extra: dict[str, object]
    ) -> AnalysisKey:
        assert binding.output_model is not None
        wire = (
            schema.wire_rescue
            if binding.output_model is schema.RESCUE_MODEL
            else schema.wire_opinion
        )
        return AnalysisKey(
            route=Route.rescue_plan,
            model=self._spec.model,
            effort=self._spec.effort,
            prompt_shared=binding.a.version,
            prompt_route=binding.r.version,
            schema_hash=wire()[1],
            image_hashes=image_hashes,
            caption=None,
            extra=extra,
        )

    async def _call(
        self,
        plant: Plant,
        actor: Actor,
        binding: Binding,
        postprocess: Postprocess,
        images: RouteImages,
        input_text: str,
    ) -> tuple[BaseModel, str | None, bool] | RescueUnavailable:
        try:
            dossier = await self._dossiers.ensure(plant.id)
        except DateGuardViolation:  # a volatile value reached the dossier: the non-model path
            logger.error("rescue dossier refused", extra={"plant_id": int(plant.id)})
            return self._unavailable(plant.id, "invalid_output")
        guard = await build_guard(self._ports, self._clock, plant)
        parts = Parts(
            dossier=dossier.text,
            images=images.images,
            input_text=input_text,
            guard=guard.text,
            allow=allow_list(dossier.text),
        )
        try:
            result = await self._gateway.run(
                Route.rescue_plan,
                parts,
                binding=binding,
                postprocess=postprocess,
                ctx=CallContext(plant_id=plant.id, member_id=actor.member_id),
            )
        except DateGuardViolation:
            logger.error("rescue_plan request refused by the date guard")
            return self._unavailable(plant.id, "invalid_output")
        if not result.ok or not isinstance(result.output, BaseModel):
            return self._unavailable(plant.id, failure_kind(result.outcome))
        return result.output, result.served_model, result.fallback_served

    @staticmethod
    def _unavailable(plant_id: PlantId, reason: AiFailureKind) -> RescueUnavailable:
        return RescueUnavailable(kind="unavailable", plant_id=plant_id, reason=reason)

    async def _latest_diagnosis(
        self, plant_id: PlantId
    ) -> tuple[DiagnosisId | None, DiagnosisContent] | None:
        """(id, content) for the prompt: the open diagnosis, else the newest closed one with id None (a
        closed diagnosis is context, never the plan's diagnosis_id), else None."""
        health = self._ports.health
        open_one = await health.open_diagnosis(plant_id)
        if open_one is not None:
            return open_one.id, open_one.content
        every = await health.diagnoses(plant_id)
        if not every:
            return None
        return None, max(every, key=lambda d: (d.recorded_at, d.id)).content

    async def _history(self, plant: Plant, reason: SecondOpinionReason, since: datetime) -> str:
        """The second-opinion input: the plant's history since `since`. Model-written text is fenced."""
        ports = self._ports
        zone = ZoneInfo(await ports.household.time_zone())

        def day(at: datetime) -> str:
            return at.astimezone(zone).date().isoformat()

        def model(label: str, text: str, cap: int = MODEL_TEXT_CAP) -> str:
            return fence(label, "model", text, cap)

        lines = [
            "INPUT KIND: second_opinion",
            f"Reason: {reason.value}",
            f"History since: {day(since)}",
        ]
        lines.append("Status changes:")
        changes = [
            h for h in await ports.health.status_history(plant.id, since=since) if h.new_status
        ]
        for h in sorted(changes, key=lambda h: (h.happened_at, h.id)):
            old = h.old_status.value if h.old_status else "none"
            src = h.source.value if h.source else "unknown"
            lines.append(
                f"- {day(h.happened_at)} {old} to {h.new_status.value if h.new_status else ''} ({src})"
            )
        lines.append("Diagnoses:")
        for d in sorted(
            await ports.health.diagnoses(plant.id), key=lambda d: (d.recorded_at, d.id)
        ):
            is_open = d.superseded_by is None and d.closed_at is None
            if d.recorded_at >= since or is_open:  # the window only cuts closed history
                state = "open" if is_open else "closed"
                lines.append(
                    f"- {day(d.recorded_at)} ({state}): {model('diagnosis', content_text(d.content))}"
                )
        lines.append("Plans:")
        plans = await ports.health.plans(plant.id, since=since)
        for e in sorted(plans, key=lambda e: (e.happened_at, e.id)):
            kind = e.plan_kind.value if e.plan_kind else "plan"
            lines.append(f"- {day(e.happened_at)} {kind}: {model('plan', _payload_text(e))}")
        lines.append("Photo comparisons:")
        for c in sorted(
            await ports.health.photo_comparisons(plant.id), key=lambda c: (c.recorded_at, c.id)
        ):
            if c.recorded_at >= since:
                lines.append(
                    f"- {day(c.recorded_at)} {c.outcome.value}: {model('comparison', c.evidence, HISTORY_LINE_CAP)}"
                )
        lines.append("Symptoms:")
        windowed = await ports.health.symptoms(plant.id, since=since, include_closed=True)
        still_open = await ports.health.symptoms(plant.id)  # an open symptom stays whatever its age
        seen = {x.id for x in windowed}
        for s in sorted(
            (*windowed, *(x for x in still_open if x.id not in seen)),
            key=lambda s: (s.observed_at, s.id),
        ):
            note = (
                ""
                if s.note is None
                else f": {fence('symptom_note', 'user', s.note, HISTORY_LINE_CAP)}"
            )
            state = "open" if s.closed_at is None else "closed"
            lines.append(f"- {day(s.observed_at)} {s.kind.value} ({state}){note}")
        lines.append("Readings:")
        for r in sorted(
            await ports.care.readings(plant.id, since=since), key=lambda r: (r.happened_at, r.id)
        ):
            lines.append(
                f"- {day(r.happened_at)} {r.check_kind.value}: {r.level.value} ({r.meaning.value})"
            )
        lines.append("Care:")
        for entry in sorted(
            await ports.care.entries(plant.id, since=since), key=lambda x: (x.happened_at, x.id)
        ):
            amount = "" if entry.amount_ml is None else f", {entry.amount_ml} ml"
            lines.append(
                f"- {day(entry.happened_at)} {entry.kind.value}{amount}{care_flags(entry)}"
            )
        stalled = await ports.health.latest_plan(plant.id)
        lines.append(
            "The plan that stalled: none"
            if stalled is None
            else f"The plan that stalled: {model('stalled_plan', _payload_text(stalled))}"
        )
        sections = (
            "Status changes:",
            "Diagnoses:",
            "Plans:",
            "Photo comparisons:",
            "Symptoms:",
            "Readings:",
            "Care:",
        )
        out: list[str] = []
        for number, line in enumerate(lines):
            out.append(line)
            following = lines[number + 1] if number + 1 < len(lines) else ""
            if line in sections and not following.startswith("- "):
                out.append("- none")  # an empty section says so: silence would read as missing data
        return "\n".join(out)

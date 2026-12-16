"""Fakes for the AI protocols of ai-routes.md: FakePlantIntelligence, FakeSpeciesKnowledge,
FakeDecisionAdvisor, FakePhotoComparison, FakeChat, FakeRouter and FakeLedgerQueries.

They answer from scripts, the same ones a real implementation is wired with through
`FakeClaudeClient` (`tests.fakes.claude_client`: `ok`, `refusal`, `max_tokens`, `invalid`, `rejected`,
`fallback`, `unavailable`), so a suite scripts both the same way. A scripted `ok` carries the route's
output model (`plantnurse.domain.ai` section 9 models).

Build the set with `build_fake_ai(clock)`; its `arrange` (`FakeAIArrange`) is the Subject.arrange of every AI suite:
actors (admin, helper, helper2, stranger, system), `plant`, `photo`, `reading`, `hold`, `status`, `script`,
`unavailable`, `api_calls`, `diagnoses`, `plans`, `comparisons`, `events`, `end_session`, `record_call`,
`record_router_stage`, `evaluation_state`, and `ledger()`.

Test controls on the world: `api_calls` per route, `unavailable` (the client is down: calls raise
AIUnavailable, as the gateway does), the recorded diagnoses, plans, comparisons and events. An unscripted call
raises AssertionError. Nothing here reads the system clock.
"""

from __future__ import annotations

import html
import re
import unicodedata
from collections import Counter
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from difflib import get_close_matches
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel

from plantnurse.clock import Clock
from plantnurse.domain.actor import STRANGER, SYSTEM, Actor, member_actor
from plantnurse.domain.ai import (
    PRICES,
    AdvisorFailure,
    AiCallRecord,
    Ask,
    CacheWarning,
    CallSummary,
    CareEntryPayload,
    Chat,
    ChatEvent,
    ChatTurnRequest,
    ClampCount,
    CommonProblem,
    CompareOutput,
    ComparisonResult,
    DecisionAdvisor,
    DecisionOutput,
    DecisionProposal,
    DiagnoseOutput,
    DiagnosisRequest,
    DiagnosisResult,
    DiagnosisUnavailable,
    Dossier,
    EndSessionsResult,
    FallbackNotice,
    General,
    GuardCheckOutput,
    Identification,
    IdentificationCandidate,
    IdentifyOutput,
    LedgerQueries,
    LocalDateRange,
    MappedReply,
    MonthRef,
    MonthSpend,
    MonthTotal,
    PhotoComparison,
    PhotoView,
    Pick,
    PlantCost,
    PlantFactPayload,
    PlantIntelligence,
    ProfileFlag,
    RefusalCount,
    RescueOutput,
    RescuePlanResult,
    RescueUnavailable,
    Resolved,
    RouteCacheReads,
    RouteModelSpend,
    Router,
    RouteRequest,
    RouterOutcome,
    RouterOutput,
    SeasonalInterval,
    SecondOpinionOutput,
    SecondOpinionResult,
    SpeciesKnowledge,
    SpeciesProfile,
    SpeciesProfileOutput,
    StageCount,
    StatusPayload,
    SuggestedUpdate,
    Suggestion,
    SummariseOutput,
    SymptomPayload,
    TextDelta,
    TokenTotals,
    Translations,
    TurnFinal,
    TurnRefused,
    TurnUnavailable,
    UnmappedReply,
)
from plantnurse.domain.canonical import content_hash
from plantnurse.domain.engine import EvaluationState, ExtraTask
from plantnurse.domain.enums import (
    CHORE_KINDS,
    ActorKind,
    ComparisonOutcome,
    GrowthSeason,
    Language,
    PlantStatus,
    ProfileLevel,
    ProfileSource,
    ReadingMeaning,
    Role,
    Route,
    RouterStage,
    SecondOpinionReason,
    SuggestionKind,
    SuggestionState,
    ViewType,
)
from plantnurse.domain.errors import (
    AIRequestRejected,
    AIUnavailable,
    NotFound,
    PermissionDenied,
    Refused,
    ValidationFailed,
)
from plantnurse.domain.ids import (
    AiCallId,
    AttachmentId,
    ChatMessageId,
    ComparisonId,
    ConversationId,
    DiagnosisId,
    HealthLogId,
    MemberId,
    PlantId,
    ProfileId,
    ProtocolId,
    SpeciesKey,
    SuggestionId,
)
from tests.fakes.claude_client import (
    Answer,
    Fallback,
    Invalid,
    MaxTokens,
    Ok,
    Raises,
    Refusal,
    ScriptBook,
)
from tests.fakes.factories_edges import evaluation_state, generic_species_profile

ADMIN = member_actor(MemberId(1), Role.admin)
HELPER = member_actor(MemberId(2), Role.helper)
HELPER2 = member_actor(MemberId(3), Role.helper)
HOUSEHOLD_ZONE = "Europe/Berlin"
DEFAULT_MODEL = "claude-sonnet-5-5"
SESSION_IDLE = timedelta(minutes=30)
WATER_CORRECTION = "Note: the soil check says not to water yet."
FEED_CORRECTION = "Note: feeding is on hold for this plant right now."
ROUTE_ORDER = list(Route)
_EXPECTED_READ_RATIO: dict[Route, float] = {
    Route.chat: 0.6,
    Route.general_chat: 0.6,
    Route.daily_decision: 0.3,
    Route.weekly_review: 0.2,
    Route.photo_compare: 0.2,
}
_SYNONYMS = {"sansevieria trifasciata": "dracaena trifasciata", "sansevieria": "dracaena"}


def normalise_species_name(name: str) -> str:
    """ai-routes.md SpeciesKnowledge rule 1, as far as the fakes need it."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"['\"].*?['\"]", " ", text).replace("x ", " ")
    words = [w for w in re.split(r"\s+", text) if w and w not in ("x",)]
    return " ".join(words[:2])


# =================================================================================================
# The shared world
# =================================================================================================
@dataclass
class PlantRec:
    nickname: str
    species_key: str | None
    room: str | None
    status: PlantStatus = PlantStatus.healthy
    revision: int = 1
    archived: bool = False


@dataclass
class AttachmentRec:
    plant_id: PlantId | None
    view_type: ViewType
    attached_at: datetime


@dataclass
class _Session:
    last: datetime
    turns: int = 0


@dataclass
class _Outcome:
    kind: Literal["ok", "refused", "truncated", "invalid_output"]
    output: Any
    served_model: str
    fallback: bool
    category: str | None
    attempts_prefix: str = ""


class FakeAIWorld:
    """The household and counters the AI fakes share."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.book = ScriptBook()
        self.unavailable = False
        self.api_calls: Counter[str] = Counter()
        self.plants: dict[PlantId, PlantRec] = {}
        self.attachments: dict[AttachmentId, AttachmentRec] = {}
        self.members: dict[MemberId, Actor] = {
            MemberId(1): ADMIN,
            MemberId(2): HELPER,
            MemberId(3): HELPER2,
        }
        self.removed: set[MemberId] = set()
        self.readings: dict[PlantId, list[ReadingMeaning]] = {}
        self.holds: dict[PlantId, set[str]] = {}
        self.diagnoses: dict[PlantId, list[DiagnosisId]] = {}
        self.plans: dict[PlantId, list[HealthLogId]] = {}
        self.comparisons: dict[PlantId, list[ComparisonId]] = {}
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.calls: list[AiCallRecord] = []
        self.router_stages: dict[str, Counter[int]] = {}
        self._ids: Counter[str] = Counter()

    def next(self, kind: str) -> int:
        self._ids[kind] += 1
        return self._ids[kind]

    def now(self) -> datetime:
        return self.clock.now()

    def plant(self, plant_id: PlantId) -> PlantRec:
        rec = self.plants.get(plant_id)
        if rec is None:
            raise NotFound("plant", plant_id)
        return rec

    def attachment(self, attachment_id: AttachmentId) -> AttachmentRec:
        rec = self.attachments.get(attachment_id)
        if rec is None:
            raise NotFound("attachment", attachment_id)
        return rec

    def require_actor(self, operation: str, actor: Actor, *, admin_or_system: bool = False) -> None:
        if actor.kind is ActorKind.none:
            raise PermissionDenied(operation, actor.kind)
        if admin_or_system and actor.kind not in (ActorKind.admin, ActorKind.system):
            raise PermissionDenied(operation, actor.kind)

    def outcome(
        self, route: Route, out_type: type[BaseModel] | None, *, text: bool = False
    ) -> _Outcome:
        """One scripted API call. Raises AIUnavailable / AIRequestRejected like the gateway."""
        if self.unavailable:
            raise AIUnavailable("the client is down")
        self.api_calls[route.value] += 1
        answer = self.book.take(route.value, {"route": route.value})
        served, fallback = DEFAULT_MODEL, False
        if isinstance(answer, Fallback):
            served, fallback, answer = answer.served_model, True, answer.answer
        if isinstance(answer, Raises):
            if (
                answer.kind in ("connection", "timeout")
                or (answer.status or 500) >= 500
                or answer.status == 429
            ):
                raise AIUnavailable(f"scripted {answer.kind}")
            raise AIRequestRejected(f"scripted {answer.status}")
        if isinstance(answer, Refusal):
            return _Outcome("refused", None, served, False, answer.category)
        if isinstance(answer, MaxTokens):
            return _Outcome("truncated", None, served, fallback, None)
        if isinstance(answer, Invalid):
            return _Outcome("invalid_output", None, served, fallback, None)
        assert isinstance(answer, Ok)
        served = answer.model or served
        if text:
            return _Outcome("ok", answer.text(), served, fallback, None)
        if out_type is None or not isinstance(answer.output, out_type):
            return _Outcome("invalid_output", None, served, fallback, None)
        return _Outcome("ok", answer.output, served, fallback, None)

    def month_key(self, at: datetime) -> str:
        local = at.astimezone(ZoneInfo(HOUSEHOLD_ZONE))
        return f"{local.year:04d}-{local.month:02d}"


# =================================================================================================
# PlantIntelligence
# =================================================================================================
class FakePlantIntelligence:
    def __init__(self, world: FakeAIWorld) -> None:
        self._w = world
        self._identified: dict[Any, Identification] = {}
        self._diagnosed: dict[Any, DiagnosisResult] = {}
        self._plans: dict[Any, RescuePlanResult | SecondOpinionResult] = {}
        self._dossiers: dict[PlantId, tuple[str, Dossier]] = {}

    async def identify(
        self, attachment_ids: tuple[AttachmentId, ...], actor: Actor, caption: str | None = None
    ) -> Identification:
        w = self._w
        w.require_actor("identify", actor)
        if not 1 <= len(attachment_ids) <= 3 or len(set(attachment_ids)) != len(attachment_ids):
            raise ValidationFailed("attachment_ids", "count")
        recs = [w.attachment(a) for a in attachment_ids]
        key = (tuple(attachment_ids), caption)
        if key in self._identified:
            return self._identified[key].model_copy(update={"from_cache": True})
        out = w.outcome(Route.identify, IdentifyOutput)
        if out.kind != "ok":
            return Identification(
                outcome="unknown",
                candidates=(),
                unknown_reason=out.kind,
                health_observations=(),
                visible_problems=False,
                pot_estimate=_pot_unknown(),
                views=tuple(
                    PhotoView(attachment_id=a, view_type=ViewType.unknown) for a in attachment_ids
                ),
                photo_advice=None,
                plantnet_consulted=False,
                from_cache=False,
                served_model=out.served_model,
            )
        data: IdentifyOutput = out.output
        ranked = sorted(data.candidates, key=lambda c: -c.confidence)[:3]
        candidates = tuple(
            IdentificationCandidate(
                species_key=SpeciesKey(normalise_species_name(c.scientific_name)),
                scientific_name=c.scientific_name,
                genus=c.genus,
                common_name=c.common_name,
                confidence=c.confidence,
                features_seen=c.features_seen,
                look_alikes=c.look_alikes,
                source="claude",
            )
            for c in ranked
        )
        views = []
        for i, a in enumerate(attachment_ids):
            vt = data.view_types[i] if i < len(data.view_types) else ViewType.unknown
            views.append(PhotoView(attachment_id=a, view_type=vt))
            if recs[i].view_type is ViewType.unknown:
                recs[i].view_type = vt  # Photos.set_view_type
        identified = bool(data.identifiable and candidates)
        result = Identification(
            outcome="identified" if identified else "unknown",
            candidates=candidates if identified else (),
            unknown_reason=None if identified else "not_identifiable",
            health_observations=data.health_observations,
            visible_problems=data.visible_problems,
            pot_estimate=data.pot_estimate,
            views=tuple(views),
            photo_advice=data.photo_advice,
            plantnet_consulted=False,
            from_cache=False,
            served_model=out.served_model,
        )
        self._identified[key] = result
        return result

    async def diagnose(
        self, request: DiagnosisRequest, actor: Actor
    ) -> DiagnosisResult | DiagnosisUnavailable:
        w = self._w
        w.require_actor("diagnose", actor)
        plant = w.plant(request.plant_id)
        if len(request.attachment_ids) > 3:
            raise ValidationFailed("attachment_ids", "count")
        for a in request.attachment_ids:
            if w.attachment(a).plant_id != request.plant_id:
                raise ValidationFailed("attachment_ids", "other_plant")
        key = (
            request.plant_id,
            plant.revision,
            len(w.readings.get(request.plant_id, [])),
            tuple(sorted(s.value for s in request.symptoms)),
            request.note,
            tuple(sorted(w.holds.get(request.plant_id, set()))),
        )
        if key in self._diagnosed:
            return self._diagnosed[key].model_copy(update={"from_cache": True})
        out = w.outcome(Route.diagnose, DiagnoseOutput)
        if out.kind != "ok":
            return DiagnosisUnavailable(
                kind="could_not_diagnose",
                plant_id=request.plant_id,
                reason=out.kind,
                ask_soil_check=True,
            )
        data: DiagnoseOutput = out.output
        diagnosis_id = DiagnosisId(w.next("diagnosis"))
        w.diagnoses.setdefault(request.plant_id, []).append(diagnosis_id)
        result = DiagnosisResult(
            kind="diagnosed",
            plant_id=request.plant_id,
            content=data.content,
            confidence=data.confidence,
            diagnosis_id=diagnosis_id,
            superseded=False,
            from_cache=False,
            served_model=out.served_model,
        )
        self._diagnosed[key] = result
        return result

    async def rescue_plan(
        self, plant_id: PlantId, episode_id: ProtocolId, actor: Actor
    ) -> RescuePlanResult | RescueUnavailable:
        w = self._w
        w.require_actor("rescue_plan", actor, admin_or_system=True)
        w.plant(plant_id)
        key = ("rescue", plant_id, episode_id)
        cached = self._plans.get(key)
        if isinstance(cached, RescuePlanResult):
            return cached.model_copy(update={"from_cache": True})
        out = w.outcome(Route.rescue_plan, RescueOutput)
        if out.kind != "ok":
            return RescueUnavailable(kind="unavailable", plant_id=plant_id, reason=out.kind)
        data: RescueOutput = out.output
        log_id = HealthLogId(w.next("health_log"))
        w.plans.setdefault(plant_id, []).append(log_id)
        result = RescuePlanResult(
            kind="rescue_plan",
            plant_id=plant_id,
            episode_id=episode_id,
            summary=data.summary,
            plan=data.plan,
            health_log_id=log_id,
            superseded=False,
            from_cache=False,
            served_model=out.served_model,
        )
        self._plans[key] = result
        return result

    async def second_opinion(
        self, plant_id: PlantId, reason: SecondOpinionReason, actor: Actor
    ) -> SecondOpinionResult | RescueUnavailable:
        w = self._w
        w.require_actor("second_opinion", actor, admin_or_system=True)
        w.plant(plant_id)
        key = ("second_opinion", plant_id, reason)
        cached = self._plans.get(key)
        if isinstance(cached, SecondOpinionResult):
            return cached.model_copy(update={"from_cache": True})
        out = w.outcome(Route.rescue_plan, SecondOpinionOutput)
        if out.kind != "ok":
            return RescueUnavailable(kind="unavailable", plant_id=plant_id, reason=out.kind)
        data: SecondOpinionOutput = out.output
        log_id = HealthLogId(w.next("health_log"))
        w.plans.setdefault(plant_id, []).append(log_id)
        result = SecondOpinionResult(
            kind="second_opinion",
            plant_id=plant_id,
            reason=reason,
            opinion=data.opinion,
            health_log_id=log_id,
            superseded=False,
            from_cache=False,
            served_model=out.served_model,
        )
        self._plans[key] = result
        return result

    async def dossier_text(self, plant_id: PlantId) -> Dossier:
        w = self._w
        plant = w.plant(plant_id)
        inputs = content_hash(
            {
                "nickname": plant.nickname,
                "species": plant.species_key,
                "status": plant.status,
                "readings": [r.value for r in w.readings.get(plant_id, [])],
                "diagnoses": len(w.diagnoses.get(plant_id, [])),
            }
        )
        stored = self._dossiers.get(plant_id)
        if stored is not None and stored[0] == inputs:
            return stored[1]
        text = f"{plant.nickname} ({plant.species_key or 'species unknown'}), status {plant.status.value}."
        dossier = Dossier(
            plant_id=plant_id,
            text=text,
            text_hash=content_hash(text),
            inputs_hash=inputs,
            built_at=w.now(),
        )
        self._dossiers[plant_id] = (inputs, dossier)
        return dossier


def _pot_unknown() -> Any:
    from plantnurse.domain.enums import PotSize

    return PotSize.unknown


# =================================================================================================
# SpeciesKnowledge
# =================================================================================================
class FakeSpeciesKnowledge:
    """`put(profile)` stores a profile as the current one for its key (the household loader uses it)."""

    def __init__(self, world: FakeAIWorld) -> None:
        self._w = world
        self._profiles: dict[str, list[SpeciesProfile]] = {}

    def put(self, profile: SpeciesProfile) -> None:
        self._profiles.setdefault(str(profile.species_key), []).append(profile)

    def _current(self, key: str) -> SpeciesProfile | None:
        versions = self._profiles.get(key)
        return versions[-1] if versions else None

    async def resolve(self, name: str) -> SpeciesKey | None:
        text = normalise_species_name(name)
        if not text:
            return None
        return SpeciesKey(_SYNONYMS.get(text, text))

    async def get(self, species_key: SpeciesKey) -> SpeciesProfile | None:
        return self._current(str(species_key))

    def generic_profile(self) -> SpeciesProfile:
        return generic_species_profile()

    def _emit(self, key: str, version: int, reason: str) -> None:
        self._w.events.append(
            ("species_profile_changed", {"species_key": key, "version": version, "reason": reason})
        )

    def _build(
        self,
        key: str,
        version: int,
        data: SpeciesProfileOutput,
        *,
        flags: tuple[ProfileFlag, ...] = (),
    ) -> SpeciesProfile:
        return SpeciesProfile(
            species_key=SpeciesKey(key),
            profile_id=ProfileId(self._w.next("profile")),
            version=version,
            level=ProfileLevel.species if " " in key else ProfileLevel.genus,
            source=ProfileSource.generated,
            reviewed=False,
            flags=flags,
            scientific_name=data.scientific_name,
            common_name=data.common_name,
            light_class=data.light_class,
            sun_tolerance=data.sun_tolerance,
            watering_sensitivity=data.watering_sensitivity,
            base_intervals=(
                SeasonalInterval(season=GrowthSeason.growing, days=data.growing_interval_days),
                SeasonalInterval(season=GrowthSeason.rest, days=data.rest_interval_days),
            ),
            watering_method=data.watering_method,
            amount_guidance=data.amount_guidance,
            water_quality_sensitive=data.water_quality_sensitive,
            water_quality_note=data.water_quality_note,
            humidity_need=data.humidity_need,
            misting_helps=data.misting_helps,
            min_temperature_c=data.min_temperature_c,
            max_temperature_c=data.max_temperature_c,
            frost_tender=data.frost_tender,
            feeding_months=data.feeding_months,
            feeding_interval_days=data.feeding_interval_days,
            repot_interval_months=data.repot_interval_months,
            dormancy_months=data.dormancy_months,
            dormancy_signs=data.dormancy_signs,
            pests=data.pests,
            toxicity=data.toxicity,
            crown_rot_prone=data.crown_rot_prone,
            common_problems=tuple(
                CommonProblem(symptom=p.symptom, likely_causes=p.likely_causes)
                for p in data.common_problems
            ),
            recovery_signs=data.recovery_signs,
            created_at=self._w.now(),
        )

    def _fallback(self, key: str, code: str, version: int, *, stored: bool) -> SpeciesProfile:
        base = generic_species_profile()
        return base.model_copy(
            update={
                "species_key": SpeciesKey(key),
                "version": version,
                "source": ProfileSource.generic,
                "profile_id": ProfileId(self._w.next("profile")) if stored else None,
                "flags": (ProfileFlag(code=code, field=None),),
                "created_at": self._w.now() if stored else None,
            }
        )

    async def get_or_create(self, name: str) -> SpeciesProfile:
        key = await self.resolve(name)
        if key is None:
            raise ValidationFailed("name", "empty")
        current = self._current(str(key))
        if current is not None:
            return current
        try:
            out = self._w.outcome(Route.species_profile, SpeciesProfileOutput)
        except AIUnavailable:
            return self._fallback(str(key), "generation_failed", 1, stored=False)
        if out.kind == "ok" and out.output.recognised:
            profile = self._build(str(key), 1, out.output)
            reason = "generated"
        else:
            code = (
                "not_recognised"
                if out.kind == "ok"
                else "generation_refused"
                if out.kind == "refused"
                else "generation_failed"
            )
            profile = self._fallback(str(key), code, 1, stored=True)
            reason = "seed_loaded"
        self.put(profile)
        self._emit(str(key), profile.version, reason)
        return profile

    async def regenerate_with_note(self, name: str, note: str, actor: Actor) -> SpeciesProfile:
        if actor.kind is not ActorKind.admin:
            raise PermissionDenied("regenerate_with_note", actor.kind)
        if not note or len(note) > 500:
            raise ValidationFailed("note", "length")
        key = await self.resolve(name)
        if key is None:
            raise ValidationFailed("name", "empty")
        out = self._w.outcome(Route.species_profile, SpeciesProfileOutput)
        if out.kind != "ok" or not out.output.recognised:
            raise Refused("regeneration_failed", detail=out.kind)
        current = self._current(str(key))
        profile = self._build(str(key), (current.version if current else 0) + 1, out.output)
        self.put(profile)
        self._emit(str(key), profile.version, "regenerated")
        return profile


# =================================================================================================
# DecisionAdvisor
# =================================================================================================
def _cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = text[: limit - 1]
    if " " in head:
        head = head.rsplit(" ", 1)[0]
    return head + "…"


class FakeDecisionAdvisor:
    def __init__(self, world: FakeAIWorld) -> None:
        self._w = world

    async def advise(self, state: EvaluationState) -> DecisionProposal | AdvisorFailure:
        w = self._w
        try:
            out = w.outcome(Route.daily_decision, DecisionOutput)
        except AIUnavailable:
            return AdvisorFailure(
                kind="failure",
                plant_id=state.plant_id,
                local_date=state.local_date,
                reason="unavailable",
                refusal_category=None,
                ai_call_id=None,
            )
        except AIRequestRejected:
            return AdvisorFailure(
                kind="failure",
                plant_id=state.plant_id,
                local_date=state.local_date,
                reason="rejected",
                refusal_category=None,
                ai_call_id=None,
            )
        call_id = AiCallId(w.next("ai_call"))
        if out.kind != "ok":
            return AdvisorFailure(
                kind="failure",
                plant_id=state.plant_id,
                local_date=state.local_date,
                reason=out.kind,
                refusal_category=out.category,
                ai_call_id=call_id,
            )
        data: DecisionOutput = out.output
        clamped: list[str] = []
        reason = _cut(data.reason, 140)
        if reason != data.reason:
            clamped.append("reason")
        question = _cut(data.question, 200) if data.question is not None else None
        if question != data.question:
            clamped.append("question")

        def clamp(name: str, value: int, low: int, high: int) -> int:
            if not low <= value <= high:
                clamped.append(name)
            return min(high, max(low, value))

        due = clamp("due_in_days", data.due_in_days, 0, 30)
        review = clamp("review_in_days", data.review_in_days, 1, 14)
        amount = clamp("amount_ml", data.amount_ml, 0, 5000) if data.amount_ml is not None else None
        confidence = data.confidence
        if not 0.0 <= confidence <= 1.0:
            clamped.append("confidence")
            confidence = min(1.0, max(0.0, confidence))
        kept = []
        for t in data.extra_tasks:
            if t.kind not in CHORE_KINDS:
                clamped.append("extra_tasks.kind")
            else:
                kept.append(t)
        if len(kept) > 3:
            clamped.append("extra_tasks")
            kept = kept[:3]
        extras = []
        for t in kept:
            d = t.due_in_days
            if not 0 <= d <= 30:
                clamped.append("extra_tasks.due_in_days")
                d = min(30, max(0, d))
            extras.append(ExtraTask(kind=t.kind, due_in_days=d, note=t.note))
        return DecisionProposal(
            kind="proposal",
            plant_id=state.plant_id,
            local_date=state.local_date,
            plant_revision=state.plant_revision,
            care_state_revision=state.care_state_revision,
            action=data.action,
            due_in_days=due,
            urgency=data.urgency,
            amount_ml=amount,
            technique_hint=data.technique_hint,
            reason=reason,
            confidence=confidence,
            review_in_days=review,
            extra_tasks=tuple(extras),
            status_suggestion=data.status_suggestion,
            question=question,
            clamped_fields=tuple(clamped),
            served_model=out.served_model,
            fallback_served=out.fallback,
            ai_call_id=call_id,
        )


# =================================================================================================
# PhotoComparison
# =================================================================================================
class FakePhotoComparison:
    def __init__(self, world: FakeAIWorld) -> None:
        self._w = world
        self._cache: dict[Any, ComparisonResult] = {}

    def _inconclusive(
        self,
        plant_id: PlantId,
        earlier: AttachmentId | None,
        later: AttachmentId,
        reason: Any,
        hint: str | None = None,
    ) -> ComparisonResult:
        return ComparisonResult(
            plant_id=plant_id,
            earlier_attachment_id=earlier,
            later_attachment_id=later,
            outcome=ComparisonOutcome.inconclusive,
            evidence="",
            inconclusive_reason=reason,
            retake_hint=hint,
            comparison_id=None,
            superseded=False,
            from_cache=False,
        )

    async def compare(
        self,
        plant_id: PlantId,
        later_attachment_id: AttachmentId,
        earlier_attachment_id: AttachmentId | None = None,
    ) -> ComparisonResult:
        w = self._w
        plant = w.plant(plant_id)
        later = w.attachment(later_attachment_id)
        if later.plant_id != plant_id:
            raise ValidationFailed("attachment_id", "other_plant")
        earlier_id = earlier_attachment_id
        if earlier_id is not None:
            earlier = w.attachment(earlier_id)
            if earlier.plant_id != plant_id:
                raise ValidationFailed("attachment_id", "other_plant")
            if not (earlier.attached_at, earlier_id) < (later.attached_at, later_attachment_id):
                raise ValidationFailed("earlier_attachment_id", "not_earlier")
        else:
            before = sorted(
                (
                    (rec.attached_at, aid)
                    for aid, rec in w.attachments.items()
                    if rec.plant_id == plant_id
                    and (rec.attached_at, aid) < (later.attached_at, later_attachment_id)
                )
            )
            same_view = [
                (t, a)
                for t, a in before
                if later.view_type is not ViewType.unknown
                and w.attachments[a].view_type is later.view_type
            ]
            pool = same_view or before
            if not pool:
                return self._inconclusive(plant_id, None, later_attachment_id, "no_earlier_photo")
            earlier_id = pool[-1][1]
        key = (plant_id, earlier_id, later_attachment_id, plant.revision)
        if key in self._cache:
            return self._cache[key].model_copy(update={"from_cache": True})
        try:
            out = w.outcome(Route.photo_compare, CompareOutput)
        except (AIUnavailable, AIRequestRejected):
            return self._inconclusive(plant_id, earlier_id, later_attachment_id, "unavailable")
        if out.kind != "ok":
            return self._inconclusive(plant_id, earlier_id, later_attachment_id, out.kind)
        data: CompareOutput = out.output
        for aid, view in ((earlier_id, data.earlier_view), (later_attachment_id, data.later_view)):
            if w.attachments[aid].view_type is ViewType.unknown:
                w.attachments[aid].view_type = view
        if data.outcome is ComparisonOutcome.inconclusive:
            result = self._inconclusive(
                plant_id,
                earlier_id,
                later_attachment_id,
                data.inconclusive_reason or "other",
                data.retake_hint,
            ).model_copy(update={"evidence": data.evidence})
        else:
            comparison_id = ComparisonId(w.next("comparison"))
            w.comparisons.setdefault(plant_id, []).append(comparison_id)
            result = ComparisonResult(
                plant_id=plant_id,
                earlier_attachment_id=earlier_id,
                later_attachment_id=later_attachment_id,
                outcome=data.outcome,
                evidence=data.evidence,
                inconclusive_reason=None,
                retake_hint=None,
                comparison_id=comparison_id,
                superseded=False,
                from_cache=False,
            )
        self._cache[key] = result
        return result


# =================================================================================================
# Chat
# =================================================================================================
@dataclass
class _StoredMessage:
    member_id: MemberId
    plant_id: PlantId | None
    text: str


class FakeChat:
    def __init__(self, world: FakeAIWorld) -> None:
        self._w = world
        self._sessions: dict[tuple[MemberId, PlantId | None], _Session] = {}
        self._conversations: dict[tuple[MemberId, PlantId | None], ConversationId] = {}
        self._messages: dict[ChatMessageId, _StoredMessage] = {}
        self._suggestions: dict[SuggestionId, Suggestion] = {}
        self._fingerprints: set[tuple[MemberId, str]] = set()
        self._summaries: dict[tuple[MemberId, PlantId | None], str] = {}
        self._reported: dict[tuple[MemberId, PlantId | None], int] = {}
        self.summaries_made = 0

    def _member(self, actor: Actor, operation: str) -> MemberId:
        if actor.member_id is None:
            raise PermissionDenied(operation, actor.kind)
        return actor.member_id

    async def turn(self, request: ChatTurnRequest, actor: Actor) -> AsyncIterator[ChatEvent]:
        w = self._w
        member = self._member(actor, "turn")
        if request.plant_id is not None:
            w.plant(request.plant_id)
        if request.attachment_id is not None:
            if request.plant_id is None:
                raise ValidationFailed("attachment_id", "no_plant")
            if w.attachment(request.attachment_id).plant_id != request.plant_id:
                raise ValidationFailed("attachment_id", "other_plant")
        if not request.text.strip() and request.attachment_id is None:
            raise ValidationFailed("text", "empty")
        key = (member, request.plant_id)
        session = self._sessions.get(key)
        if session is not None and w.now() - session.last >= SESSION_IDLE:
            await self._summarise(key)
            session = None
        conversation = self._conversations.setdefault(key, ConversationId(w.next("conversation")))
        route = Route.chat if request.plant_id is not None else Route.general_chat
        try:
            out = w.outcome(route, None, text=True)
        except (AIUnavailable, AIRequestRejected):
            yield TurnUnavailable(kind="unavailable", reason="unavailable")
            return
        if out.kind == "refused":
            yield TurnRefused(kind="refused", refusal_category=out.category)
            return
        if out.kind != "ok":
            yield TurnUnavailable(
                kind="unavailable", reason="truncated" if out.kind == "truncated" else "unavailable"
            )
            return
        text: str = out.output
        pieces = [text[i : i + 24] for i in range(0, len(text), 24)] or [""]
        for i, piece in enumerate(pieces):
            if out.fallback and i == len(pieces) // 2 and len(pieces) > 1:
                yield FallbackNotice(kind="fallback", served_model=out.served_model)
            yield TextDelta(kind="delta", text=piece)
        if out.fallback and len(pieces) == 1:
            yield FallbackNotice(kind="fallback", served_model=out.served_model)
        corrected = False
        if request.plant_id is not None:
            holds = w.holds.get(request.plant_id, set())
            if holds:
                lines = []
                check = None
                try:
                    check = w.outcome(Route.guard_check, GuardCheckOutput)
                except (AIUnavailable, AIRequestRejected):
                    check = None
                for kind, line, flag in (
                    ("water", WATER_CORRECTION, "contradicts_water_hold"),
                    ("feed", FEED_CORRECTION, "contradicts_feed_hold"),
                ):
                    if kind not in holds:
                        continue
                    failed = check is None or check.kind != "ok"
                    if failed or getattr(check.output, flag):  # type: ignore[union-attr]
                        lines.append(line)
                if lines:
                    corrected = True
                    text = text + "\n" + "\n".join(lines)
        message_id = ChatMessageId(w.next("chat_message"))
        self._messages[message_id] = _StoredMessage(member, request.plant_id, text)
        self._sessions[key] = _Session(w.now(), (session.turns if session else 0) + 1)
        session_ended = out.fallback
        fresh = tuple(
            s
            for s in sorted(self._suggestions.values(), key=lambda s: s.suggestion_id)
            if s.member_id == member
            and s.plant_id == request.plant_id
            and s.state is SuggestionState.pending
            and s.suggestion_id > self._reported.get(key, 0)
        )
        if fresh:
            self._reported[key] = max(s.suggestion_id for s in fresh)
        yield TurnFinal(
            kind="final",
            conversation_id=conversation,
            message_id=message_id,
            plant_id=request.plant_id,
            text=text,
            correction_appended=corrected,
            served_model=out.served_model,
            fallback_served=out.fallback,
            session_ended=session_ended,
            suggestions=fresh,
        )
        if session_ended:
            await self._summarise(key)

    async def _summarise(self, key: tuple[MemberId, PlantId | None]) -> bool:
        w = self._w
        if key not in self._sessions:
            return False
        try:
            out = w.outcome(Route.summarise, SummariseOutput)
        except (AIUnavailable, AIRequestRejected):
            return False
        if out.kind != "ok":
            return False
        data: SummariseOutput = out.output
        member, plant_id = key
        self._summaries[key] = data.summary[:1200]
        self.summaries_made += 1
        if plant_id is not None:
            for s in data.suggestions[:5]:
                payload = _payload_of(s)
                fingerprint = content_hash(
                    {"plant_id": plant_id, "kind": s.kind, "payload": payload}
                )
                if (member, fingerprint) in self._fingerprints:
                    continue
                self._fingerprints.add((member, fingerprint))
                sid = SuggestionId(w.next("suggestion"))
                self._suggestions[sid] = Suggestion(
                    suggestion_id=sid,
                    member_id=member,
                    plant_id=plant_id,
                    kind=s.kind,
                    payload=payload,
                    state=SuggestionState.pending,
                    created_at=w.now(),
                    resolved_at=None,
                )
        del self._sessions[key]
        return True

    async def close_session(self, member_id: MemberId, plant_id: PlantId | None) -> bool:
        """The ai.close_idle_sessions effect for one conversation (what the suites' end_session runs)."""
        return await self._summarise((member_id, plant_id))

    async def end_member_sessions(self, member_id: MemberId, purge: bool) -> EndSessionsResult:
        w = self._w
        if member_id not in w.members:
            raise NotFound("member", member_id)
        summarised = 0
        for key in [k for k in self._sessions if k[0] == member_id]:
            if await self._summarise(key):
                summarised += 1
        deleted = 0
        if purge:
            for key in [k for k in self._conversations if k[0] == member_id]:
                del self._conversations[key]
                deleted += 1
            self._messages = {i: m for i, m in self._messages.items() if m.member_id != member_id}
            self._suggestions = {
                i: s for i, s in self._suggestions.items() if s.member_id != member_id
            }
            self._summaries = {k: v for k, v in self._summaries.items() if k[0] != member_id}
        return EndSessionsResult(sessions_summarised=summarised, conversations_deleted=deleted)

    async def pending_suggestions(self, member_id: MemberId) -> tuple[Suggestion, ...]:
        rows = [
            s
            for s in self._suggestions.values()
            if s.member_id == member_id and s.state is SuggestionState.pending
        ]
        return tuple(sorted(rows, key=lambda s: (s.created_at, s.suggestion_id)))

    async def resolve_suggestion(
        self, suggestion_id: SuggestionId, accepted: bool, actor: Actor
    ) -> Suggestion:
        s = self._suggestions.get(suggestion_id)
        if s is None:
            raise NotFound("suggestion", suggestion_id)
        if actor.kind is not ActorKind.admin and actor.member_id != s.member_id:
            raise PermissionDenied("resolve_suggestion", actor.kind)
        if s.state is not SuggestionState.pending:
            return s
        resolved = s.model_copy(
            update={
                "state": SuggestionState.accepted if accepted else SuggestionState.dismissed,
                "resolved_at": self._w.now(),
            }
        )
        self._suggestions[suggestion_id] = resolved
        return resolved

    async def answer_text(self, message_id: ChatMessageId, actor: Actor) -> str:
        m = self._messages.get(message_id)
        if m is None:
            raise NotFound("chat_message", message_id)
        if actor.kind is not ActorKind.admin and actor.member_id != m.member_id:
            raise PermissionDenied("answer_text", actor.kind)
        return html.unescape(re.sub(r"<[^>]+>", "", m.text))


def _payload_of(
    s: SuggestedUpdate,
) -> PlantFactPayload | CareEntryPayload | SymptomPayload | StatusPayload:
    payload = {
        SuggestionKind.plant_fact: s.plant_fact,
        SuggestionKind.care_entry: s.care_entry,
        SuggestionKind.symptom: s.symptom,
        SuggestionKind.status: s.status,
    }[s.kind]
    if payload is None:
        raise ValueError("a suggested update sets exactly the field of its kind")
    return payload


# =================================================================================================
# Router
# =================================================================================================
class FakeRouter:
    def __init__(self, world: FakeAIWorld) -> None:
        self._w = world

    def _tokens(self, plant: PlantRec) -> set[str]:
        parts = [plant.nickname, plant.species_key or "", plant.room or ""]
        return {t for p in parts for t in re.findall(r"[a-z0-9]+", p.lower())}

    def _count(self, stage: RouterStage) -> None:
        key = self._w.month_key(self._w.now())
        self._w.router_stages.setdefault(key, Counter())[int(stage)] += 1

    async def route(self, request: RouteRequest) -> RouterOutcome:
        w = self._w
        if request.member_id not in w.members:
            raise NotFound("member", request.member_id)
        if request.member_id in w.removed:
            raise PermissionDenied("route", ActorKind.none)
        roster = {pid: p for pid, p in sorted(w.plants.items()) if not p.archived}
        if not roster:
            self._count(RouterStage.general)
            return General(kind="general")
        reply = request.reply
        if isinstance(reply, MappedReply) and reply.plant_id in roster:
            self._count(RouterStage.reply_mapped)
            return Resolved(
                kind="resolved",
                plant_id=reply.plant_id,
                stage=RouterStage.reply_mapped,
                reply_override=reply.plant_id != request.active_plant_id,
            )
        if not isinstance(reply, UnmappedReply) and request.active_plant_id in roster:
            assert request.active_plant_id is not None
            self._count(RouterStage.active_plant)
            return Resolved(
                kind="resolved",
                plant_id=request.active_plant_id,
                stage=RouterStage.active_plant,
                reply_override=False,
            )
        words = [
            t
            for t in re.findall(r"[a-z0-9]+", request.text.lower())
            if t not in ("the", "my", "a", "of")
        ]
        exact = [pid for pid, p in roster.items() if any(t in self._tokens(p) for t in words)]
        found = exact
        if not found:
            found = [
                pid
                for pid, p in roster.items()
                if any(
                    len(t) >= 4 and get_close_matches(t, self._tokens(p), n=1, cutoff=0.8)
                    for t in words
                )
            ]
        if len(found) == 1:
            self._count(RouterStage.lexical)
            return Resolved(
                kind="resolved", plant_id=found[0], stage=RouterStage.lexical, reply_override=False
            )
        if len(found) > 1:
            self._count(RouterStage.pick)
            return Pick(kind="pick", candidates=tuple(sorted(found)[:4]), reason="lexical")
        if isinstance(reply, UnmappedReply):
            self._count(RouterStage.pick)
            if reply.shown_plant_ids:
                return Pick(kind="pick", candidates=reply.shown_plant_ids, reason="shown")
            return Ask(kind="ask")
        try:
            out = w.outcome(Route.router, RouterOutput)
        except (AIUnavailable, AIRequestRejected):
            self._count(RouterStage.model)
            return Ask(kind="ask")
        if out.kind == "ok":
            data: RouterOutput = out.output
            ids = list(roster)
            if (
                data.choice == "plant"
                and data.plant_number is not None
                and 1 <= data.plant_number <= len(ids)
            ):
                self._count(RouterStage.model)
                return Resolved(
                    kind="resolved",
                    plant_id=ids[data.plant_number - 1],
                    stage=RouterStage.model,
                    reply_override=False,
                )
            if data.choice == "general":
                self._count(RouterStage.general)
                return General(kind="general")
        self._count(RouterStage.model)
        return Ask(kind="ask")


# =================================================================================================
# LedgerQueries
# =================================================================================================
def call_cost_micros(record: AiCallRecord) -> tuple[int, bool]:
    """Cost of a call in integer micro-dollars (ai-routes.md 4) and whether a model was unknown."""
    total = Decimal(0)
    unknown = False
    factor = Decimal("0.5") if record.is_batch else Decimal(1)
    for a in record.attempts:
        price = PRICES.get(a.model)
        if price is None:
            unknown = True
            continue
        total += (
            a.input_tokens * price.input
            + a.output_tokens * price.output
            + a.cache_write_5m_tokens * price.cache_write_5m
            + a.cache_write_1h_tokens * price.cache_write_1h
            + a.cache_read_tokens * price.cache_read
        ) * factor
    return int(total.quantize(Decimal(1), rounding=ROUND_HALF_UP)), unknown


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValidationFailed("time_zone", "unknown") from exc


def _check_month(month: MonthRef) -> ZoneInfo:
    if not 1 <= month.month <= 12:
        raise ValidationFailed("month", "out_of_range")
    return _zone(month.time_zone)


def _totals(records: list[AiCallRecord]) -> TokenTotals:
    cost = 0
    unknown = 0
    for r in records:
        c, u = call_cost_micros(r)
        cost += c
        unknown += int(u)
    atts = [a for r in records for a in r.attempts]
    return TokenTotals(
        calls=len(records),
        input_tokens=sum(a.input_tokens for a in atts),
        output_tokens=sum(a.output_tokens for a in atts),
        cache_write_5m_tokens=sum(a.cache_write_5m_tokens for a in atts),
        cache_write_1h_tokens=sum(a.cache_write_1h_tokens for a in atts),
        cache_read_tokens=sum(a.cache_read_tokens for a in atts),
        cost_micros=cost,
        cost_unknown_calls=unknown,
    )


class FakeLedgerQueries:
    def __init__(self, world: FakeAIWorld) -> None:
        self._w = world

    def _in_month(self, month: MonthRef) -> list[AiCallRecord]:
        zone = _check_month(month)
        return [
            r
            for r in self._w.calls
            if (lambda t: (t.year, t.month))(r.started_at.astimezone(zone))
            == (month.year, month.month)
        ]

    async def spend_by_route_model(self, month: MonthRef) -> tuple[RouteModelSpend, ...]:
        groups: dict[tuple[Route, str], list[AiCallRecord]] = {}
        for r in self._in_month(month):
            groups.setdefault((r.route, r.served_model or r.requested_model), []).append(r)
        return tuple(
            RouteModelSpend(route=route, served_model=model, totals=_totals(rows))
            for (route, model), rows in sorted(
                groups.items(), key=lambda kv: (ROUTE_ORDER.index(kv[0][0]), kv[0][1])
            )
        )

    async def monthly_totals(self, first: MonthRef, last: MonthRef) -> tuple[MonthTotal, ...]:
        if first.time_zone != last.time_zone:
            raise ValidationFailed("last", "zone_differs")
        span = (last.year * 12 + last.month) - (first.year * 12 + first.month)
        if span < 0 or span + 1 > 36:
            raise ValidationFailed("last", "range")
        out = []
        for i in range(span + 1):
            index = first.year * 12 + first.month - 1 + i
            ref = MonthRef(year=index // 12, month=index % 12 + 1, time_zone=first.time_zone)
            out.append(
                MonthTotal(year=ref.year, month=ref.month, totals=_totals(self._in_month(ref)))
            )
        return tuple(out)

    async def cache_reads(self, month: MonthRef) -> tuple[RouteCacheReads, ...]:
        groups: dict[Route, list[AiCallRecord]] = {}
        for r in self._in_month(month):
            groups.setdefault(r.route, []).append(r)
        out = []
        for route in sorted(groups, key=ROUTE_ORDER.index):
            t = _totals(groups[route])
            prompt = (
                t.input_tokens
                + t.cache_write_5m_tokens
                + t.cache_write_1h_tokens
                + t.cache_read_tokens
            )
            out.append(
                RouteCacheReads(
                    route=route,
                    calls=t.calls,
                    cache_read_tokens=t.cache_read_tokens,
                    prompt_tokens=prompt,
                    read_ratio=t.cache_read_tokens / prompt if prompt else 0.0,
                    cache_write_5m_tokens=t.cache_write_5m_tokens,
                    cache_write_1h_tokens=t.cache_write_1h_tokens,
                )
            )
        return tuple(out)

    async def router_stage_counts(self, month: MonthRef) -> tuple[StageCount, ...]:
        _check_month(month)
        counts = self._w.router_stages.get(f"{month.year:04d}-{month.month:02d}", Counter())
        return tuple(StageCount(stage=s, count=counts.get(int(s), 0)) for s in RouterStage)

    async def clamp_counts(self, month: MonthRef) -> tuple[ClampCount, ...]:
        counts: Counter[tuple[Route, str]] = Counter()
        for r in self._in_month(month):
            for f in set(r.clamped_fields):
                counts[(r.route, f)] += 1
        return tuple(
            ClampCount(route=route, field=f, count=n)
            for (route, f), n in sorted(
                counts.items(), key=lambda kv: (ROUTE_ORDER.index(kv[0][0]), kv[0][1])
            )
        )

    async def refusals(self, month: MonthRef) -> tuple[RefusalCount, ...]:
        groups: dict[tuple[Route, str | None], list[int]] = {}
        for r in self._in_month(month):
            if r.fallback_served:
                groups.setdefault((r.route, None), [0, 0])[1] += 1
            elif r.stop_reason == "refusal":
                groups.setdefault((r.route, r.refusal_category), [0, 0])[0] += 1
        return tuple(
            RefusalCount(route=route, category=cat, refused=v[0], fallback_served=v[1])
            for (route, cat), v in sorted(
                groups.items(), key=lambda kv: (ROUTE_ORDER.index(kv[0][0]), kv[0][1] or "")
            )
            if v[0] or v[1]
        )

    async def cost_per_plant(self, month: MonthRef) -> tuple[PlantCost, ...]:
        groups: dict[PlantId, list[int]] = {}
        for r in self._in_month(month):
            if r.plant_id is not None:
                groups.setdefault(r.plant_id, []).append(call_cost_micros(r)[0])
        rows = [PlantCost(plant_id=p, calls=len(v), cost_micros=sum(v)) for p, v in groups.items()]
        return tuple(sorted(rows, key=lambda c: (-c.cost_micros, c.plant_id)))

    async def month_to_date_spend(self, time_zone: str) -> MonthSpend:
        zone = _zone(time_zone)
        now = self._w.now()
        local = now.astimezone(zone)
        rows = [
            r
            for r in self._w.calls
            if r.started_at <= now
            and (r.started_at.astimezone(zone).year, r.started_at.astimezone(zone).month)
            == (local.year, local.month)
        ]
        t = _totals(rows)
        return MonthSpend(
            year=local.year,
            month=local.month,
            cost_micros=t.cost_micros,
            cost_unknown_calls=t.cost_unknown_calls,
        )

    async def most_expensive_calls(
        self, period: LocalDateRange, limit: int = 10
    ) -> tuple[CallSummary, ...]:
        if not 1 <= limit <= 100:
            raise ValidationFailed("limit", "out_of_range")
        zone = _zone(period.time_zone)
        rows = []
        for index, r in enumerate(self._w.calls, start=1):
            if period.start <= r.started_at.astimezone(zone).date() <= period.end:
                cost = call_cost_micros(r)[0]
                rows.append(
                    CallSummary(
                        ai_call_id=AiCallId(index),
                        route=r.route,
                        served_model=r.served_model or r.requested_model,
                        started_at=r.started_at,
                        plant_id=r.plant_id,
                        input_tokens=sum(a.input_tokens for a in r.attempts),
                        output_tokens=sum(a.output_tokens for a in r.attempts),
                        cost_micros=cost,
                    )
                )
        rows.sort(key=lambda c: (-c.cost_micros, c.started_at, c.ai_call_id))
        return tuple(rows[:limit])

    async def cache_warnings(self, month: MonthRef) -> tuple[CacheWarning, ...]:
        reads = {r.route: r for r in await self.cache_reads(month)}
        out = []
        for route in ROUTE_ORDER:
            expected = _EXPECTED_READ_RATIO.get(route)
            if expected is None:
                continue
            row = reads.get(route)
            calls = row.calls if row else 0
            ratio = row.read_ratio if row else 0.0
            out.append(
                CacheWarning(
                    route=route,
                    calls=calls,
                    measured_ratio=ratio,
                    expected_min=expected,
                    flagged=calls >= 20 and ratio < expected,
                )
            )
        return tuple(out)


# =================================================================================================
# Arrange and assembly
# =================================================================================================
class FakeTranslations:
    """Translations (i18n.md section 5). Controls: `stored` (lang, English) -> text; `queued` in order."""

    def __init__(self, world: FakeAIWorld) -> None:
        self._w = world
        self.stored: dict[tuple[Language, str], str] = {}
        self.queued: list[tuple[Language, str]] = []

    async def show(self, lang: Language, texts: Sequence[str]) -> tuple[str, ...]:
        if lang is Language.en:
            return tuple(texts)
        await self.request(lang, texts)
        return tuple(self.stored.get((lang, t), t) for t in texts)

    async def request(self, lang: Language, texts: Sequence[str]) -> None:
        if lang is Language.en:
            return
        for t in texts:
            if (lang, t) not in self.stored and (lang, t) not in self.queued:
                self.queued.append((lang, t))


class FakeAIArrange:
    """The arrange hooks of ai-routes.md 13 rule 4, plus `helper2` and `ledger()`."""

    def __init__(self, world: FakeAIWorld, ai: FakeAI) -> None:
        self._w = world
        self._ai = ai

    def actor(self, name: str) -> Actor:
        return {
            "admin": ADMIN,
            "helper": HELPER,
            "helper2": HELPER2,
            "stranger": STRANGER,
            "system": SYSTEM,
        }[name]

    @property
    def admin(self) -> Actor:
        return ADMIN

    @property
    def helper(self) -> Actor:
        return HELPER

    @property
    def helper2(self) -> Actor:
        return HELPER2

    @property
    def stranger(self) -> Actor:
        return STRANGER

    @property
    def system(self) -> Actor:
        return SYSTEM

    async def plant(
        self, nickname: str, species_key: str | None = None, room: str | None = None
    ) -> PlantId:
        pid = PlantId(self._w.next("plant"))
        self._w.plants[pid] = PlantRec(nickname, species_key, room)
        return pid

    async def photo(
        self, plant_id: PlantId, view_type: ViewType = ViewType.unknown
    ) -> AttachmentId:
        self._w.plant(plant_id)
        aid = AttachmentId(self._w.next("attachment"))
        self._w.attachments[aid] = AttachmentRec(plant_id, view_type, self._w.now())
        return aid

    async def reading(self, plant_id: PlantId, meaning: ReadingMeaning) -> None:
        self._w.plant(plant_id).revision += 1
        self._w.readings.setdefault(plant_id, []).append(meaning)

    async def hold(self, plant_id: PlantId, kind: str) -> None:
        self._w.holds.setdefault(plant_id, set()).add(str(kind))

    async def status(self, plant_id: PlantId, status: PlantStatus) -> None:
        rec = self._w.plant(plant_id)
        rec.status = status
        rec.revision += 1

    def script(
        self,
        route: Route | str,
        answer: Answer,
        *,
        repeat: bool = False,
        match: Callable[[dict[str, Any]], bool] | None = None,
    ) -> None:
        self._w.book.script(str(Route(route).value), answer, repeat=repeat, match=match)

    def unavailable(self, on: bool = True) -> None:
        self._w.unavailable = on

    def api_calls(self, route: Route | str) -> int:
        return self._w.api_calls[str(Route(route).value)]

    async def diagnoses(self, plant_id: PlantId) -> tuple[DiagnosisId, ...]:
        return tuple(self._w.diagnoses.get(plant_id, ()))

    async def plans(self, plant_id: PlantId) -> tuple[HealthLogId, ...]:
        return tuple(self._w.plans.get(plant_id, ()))

    async def comparisons(self, plant_id: PlantId) -> tuple[ComparisonId, ...]:
        return tuple(self._w.comparisons.get(plant_id, ()))

    def events(self, event_type: str) -> tuple[dict[str, Any], ...]:
        return tuple(p for t, p in self._w.events if t == event_type)

    async def end_session(self, member_id: MemberId, plant_id: PlantId | None) -> None:
        await self._ai.chat.close_session(member_id, plant_id)

    async def record_call(self, record: AiCallRecord) -> None:
        self._w.calls.append(record)

    async def record_router_stage(self, stage: RouterStage, at: datetime) -> None:
        key = self._w.month_key(at)
        self._w.router_stages.setdefault(key, Counter())[int(stage)] += 1

    async def evaluation_state(self, plant_id: PlantId) -> EvaluationState:
        rec = self._w.plant(plant_id)
        local = self._w.now().astimezone(ZoneInfo(HOUSEHOLD_ZONE)).date()
        return evaluation_state(plant_id, local_date=local, plant_revision=rec.revision)

    def ledger(self) -> LedgerQueries:
        ledger: LedgerQueries = self._ai.ledger
        return ledger

    async def store_translation(self, lang: Language, english: str, text: str) -> None:
        self._ai.translations.stored[(lang, english)] = text
        self._ai.translations.queued = [
            q for q in self._ai.translations.queued if q != (lang, english)
        ]

    async def queued_translations(self, lang: Language) -> tuple[str, ...]:
        return tuple(t for q_lang, t in self._ai.translations.queued if q_lang is lang)


@dataclass
class FakeAI:
    world: FakeAIWorld
    intelligence: FakePlantIntelligence
    species: FakeSpeciesKnowledge
    advisor: FakeDecisionAdvisor
    comparison: FakePhotoComparison
    chat: FakeChat
    router: FakeRouter
    ledger: FakeLedgerQueries
    translations: FakeTranslations
    arrange: FakeAIArrange = field(init=False)

    def __post_init__(self) -> None:
        self.arrange = FakeAIArrange(self.world, self)


def build_fake_ai(clock: Clock) -> FakeAI:
    world = FakeAIWorld(clock)
    return FakeAI(
        world=world,
        intelligence=FakePlantIntelligence(world),
        species=FakeSpeciesKnowledge(world),
        advisor=FakeDecisionAdvisor(world),
        comparison=FakePhotoComparison(world),
        chat=FakeChat(world),
        router=FakeRouter(world),
        ledger=FakeLedgerQueries(world),
        translations=FakeTranslations(world),
    )


# One typed assignment per fake: mypy checks each against its protocol.
def _protocol_checks(ai: FakeAI) -> None:
    _a: PlantIntelligence = ai.intelligence
    _b: SpeciesKnowledge = ai.species
    _c: DecisionAdvisor = ai.advisor
    _d: PhotoComparison = ai.comparison
    _e: Chat = ai.chat
    _f: Router = ai.router
    _g: LedgerQueries = ai.ledger
    _h: Translations = ai.translations
    _ = (_a, _b, _c, _d, _e, _f, _g, _h)

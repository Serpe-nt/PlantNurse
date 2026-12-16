"""AI routes: protocols, DTOs, route output models, prices (docs/contracts/ai-routes.md).

Types only, no I/O. The implementations live in plantnurse.ai. Every instant field is an
aware datetime; lists are tuples; structured-output models (section 9) carry no length or range
limits (clamping is done in code, section 10).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from datetime import date
from decimal import Decimal
from types import MappingProxyType
from typing import Any, Literal, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict

from plantnurse.domain.actor import Actor
from plantnurse.domain.engine import EvaluationState, ExtraTask
from plantnurse.domain.enums import (
    CachePolicy,
    CareKind,
    ComparisonOutcome,
    DecisionAction,
    Drainage,
    Effort,
    GrowingMedium,
    GrowthSeason,
    HumidityNeed,
    IssueKey,
    Language,
    LightClass,
    PestType,
    PhotoSize,
    PlantStatus,
    PotMaterial,
    PotSize,
    ProfileLevel,
    ProfileSource,
    Route,
    RouterStage,
    SecondOpinionReason,
    SuggestionKind,
    SuggestionState,
    SunTolerance,
    SymptomKind,
    TaskKind,
    ToxicityLevel,
    Urgency,
    ViewType,
    WateringSensitivity,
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
from plantnurse.domain.services import DiagnosisContent, SecondOpinion, StagedPlan, WeeklyReview

# The Literal sets of the contract are types here, not domain enums (ai-routes.md section 7).
AiFailureKind = Literal["refused", "truncated", "invalid_output"]
ProfileFlagCode = Literal[
    "out_of_bounds",  # a numeric field outside its bound; replaced by the seed or generic value
    "seed_watering_differs",  # watering sensitivity differs from the genus seed row
    "seed_light_differs",  # light class more than one class away from the seed row
    "toxicity_raised_to_seed",  # the model's toxicity was milder than the seed's; the seed's is stored
    "generation_refused",  # the model refused; this is the seed or generic fallback
    "generation_failed",  # truncated, invalid or unavailable; this is the seed or generic fallback
    "not_recognised",  # the model did not recognise the name; generic values stored under the key
]
InconclusiveReason = Literal[
    "views_differ",
    "symptom_hidden",
    "other",  # the model's reasons
    "no_earlier_photo",  # nothing to compare with; no API call
    "refused",
    "truncated",
    "invalid_output",
    "unavailable",
]
AiErrorKind = Literal[
    "refused",
    "truncated",
    "invalid_output",
    "unavailable",
    "rejected",
    "date_guard",
    "transport",  # the connection dropped mid-request or mid-stream (reported as AIUnavailable)
    "malformed_response",  # a 2xx whose body is not valid JSON or SSE (reported as AIUnavailable)
]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


# --- section 2: the route table's entry (the table itself is plantnurse.ai.routes.ROUTES) ----------


class RouteSpec(_Frozen):
    route: Route
    model: str
    effort: Effort
    output: Literal["structured", "text"]
    streamed: bool
    max_tokens: int
    timeout_s: float  # SDK timeout per request; starting values
    cache_policy: CachePolicy
    image_cap: PhotoSize | None  # which stored copy callers fetch; None: no images
    prompt_name: str  # R file stem: prompts/<prompt_name>_v<N>.md
    output_models: tuple[
        str, ...
    ]  # section 9 output model names; () for text routes; rescue_plan has two, by input kind


# --- section 4: prices (USD per million tokens), from the pricing page of 2026-12-02 ------------------


class ModelPrice(_Frozen):
    input: Decimal
    output: Decimal
    cache_write_5m: Decimal
    cache_write_1h: Decimal
    cache_read: Decimal


def _price(i: str, o: str, w5: str, w1: str, r: str) -> ModelPrice:
    return ModelPrice(
        input=Decimal(i),
        output=Decimal(o),
        cache_write_5m=Decimal(w5),
        cache_write_1h=Decimal(w1),
        cache_read=Decimal(r),
    )


PRICES: Mapping[str, ModelPrice] = MappingProxyType(
    {
        "claude-sonnet-5-5": _price("2.00", "10.00", "2.50", "4.00", "0.10"),
        "claude-opus-5-5": _price("4.00", "20.00", "5.00", "8.00", "0.20"),
        # fallback targets (the contract's table is normative, including the 0.20 cache read)
        "claude-sonnet-5": _price("2.00", "10.00", "2.50", "4.00", "0.20"),
        "claude-opus-5": _price("5.00", "25.00", "6.25", "10.00", "0.50"),
        "claude-opus-4-8": _price("5.00", "25.00", "6.25", "10.00", "0.50"),
        # translate (i18n.md); cache figures are the usual multipliers, not published for this model
        "claude-haiku-5-5": _price("0.10", "0.50", "0.125", "0.20", "0.01"),
    }
)


# --- PlantIntelligence --------------------------------------------------------------------------------


class PhotoView(_Frozen):
    attachment_id: AttachmentId
    view_type: ViewType


class IdentificationCandidate(_Frozen):
    species_key: SpeciesKey  # normalised scientific name after synonyms (SpeciesKnowledge.resolve)
    scientific_name: str
    genus: str
    common_name: str | None
    confidence: float  # 0..1
    features_seen: tuple[str, ...]
    look_alikes: tuple[str, ...]
    source: Literal["claude", "plantnet", "both"]


class Identification(_Frozen):
    outcome: Literal["identified", "unknown"]
    candidates: tuple[
        IdentificationCandidate, ...
    ]  # 1..3, Claude's by confidence, then Pl@ntNet-only by score; () when unknown
    unknown_reason: (
        Literal["not_identifiable", "refused", "truncated", "invalid_output"] | None
    )  # set iff unknown
    health_observations: tuple[str, ...]
    visible_problems: bool  # the bot offers Triage at once when True
    pot_estimate: PotSize  # unknown when not visible
    views: tuple[PhotoView, ...]  # one per attachment, input order; unknown on the non-model path
    photo_advice: str | None  # how to take a better photo, when confidence is low
    plantnet_consulted: bool
    from_cache: bool
    served_model: str | None  # None when no API call returned a result


class DiagnosisRequest(_Frozen):
    plant_id: PlantId
    attachment_ids: tuple[AttachmentId, ...] = ()  # 0..3 photos of this plant
    symptoms: tuple[SymptomKind, ...] = ()
    note: str | None = None  # the member's words


class DiagnosisResult(_Frozen):
    kind: Literal["diagnosed"]
    plant_id: PlantId
    content: DiagnosisContent  # services.md; typed actions, issue key, follow-up, pest type, risks, staged plan
    confidence: float  # 0..1, the model's stated confidence
    diagnosis_id: DiagnosisId | None  # None only when superseded
    superseded: bool
    from_cache: bool
    served_model: str


class DiagnosisUnavailable(_Frozen):
    kind: Literal["could_not_diagnose"]
    plant_id: PlantId
    reason: AiFailureKind
    ask_soil_check: bool  # always True


class RescuePlanResult(_Frozen):
    kind: Literal["rescue_plan"]
    plant_id: PlantId
    episode_id: ProtocolId
    summary: str
    plan: StagedPlan  # services.md; standing_instructions is the dossier digest
    health_log_id: HealthLogId | None  # None only when superseded
    superseded: bool
    from_cache: bool
    served_model: str


class SecondOpinionResult(_Frozen):
    kind: Literal["second_opinion"]
    plant_id: PlantId
    reason: SecondOpinionReason
    opinion: SecondOpinion  # services.md: diagnosis_holds, revised_cause, revised_plan, notes
    health_log_id: HealthLogId | None  # None only when superseded
    superseded: bool
    from_cache: bool
    served_model: str


class RescueUnavailable(_Frozen):
    kind: Literal["unavailable"]
    plant_id: PlantId
    reason: AiFailureKind


class Dossier(_Frozen):
    plant_id: PlantId
    text: str
    text_hash: str
    inputs_hash: str
    built_at: AwareDatetime


class PlantIntelligence(Protocol):
    async def identify(
        self, attachment_ids: tuple[AttachmentId, ...], actor: Actor, caption: str | None = None
    ) -> Identification: ...
    async def diagnose(
        self, request: DiagnosisRequest, actor: Actor
    ) -> DiagnosisResult | DiagnosisUnavailable: ...
    async def rescue_plan(
        self, plant_id: PlantId, episode_id: ProtocolId, actor: Actor
    ) -> RescuePlanResult | RescueUnavailable: ...
    async def second_opinion(
        self, plant_id: PlantId, reason: SecondOpinionReason, actor: Actor
    ) -> SecondOpinionResult | RescueUnavailable: ...
    async def dossier_text(self, plant_id: PlantId) -> Dossier: ...


# --- SpeciesKnowledge ---------------------------------------------------------------------------------


class ProfileFlag(_Frozen):
    code: ProfileFlagCode
    field: str | None  # the SpeciesProfile field concerned, when one


class SeasonalInterval(_Frozen):
    season: GrowthSeason
    days: int


class Toxicity(_Frozen):
    cats: ToxicityLevel
    dogs: ToxicityLevel
    children: ToxicityLevel
    note: str | None


class CommonProblem(_Frozen):
    symptom: SymptomKind
    likely_causes: tuple[IssueKey, ...]


class SpeciesProfile(_Frozen):
    species_key: SpeciesKey  # the profile's own key: the genus alone at genus level
    profile_id: ProfileId | None  # None for the built-in generic and for unstored fallbacks
    version: int  # 1, 2, ... per key; 0 for the built-in generic
    level: ProfileLevel
    source: ProfileSource
    reviewed: bool  # False: callers label thresholds from it as estimates
    flags: tuple[ProfileFlag, ...]
    scientific_name: str | None
    common_name: str | None
    light_class: LightClass
    sun_tolerance: SunTolerance
    watering_sensitivity: WateringSensitivity
    base_intervals: tuple[SeasonalInterval, ...]  # exactly two: growing, then rest
    watering_method: str
    amount_guidance: str  # by pot size, as text
    water_quality_sensitive: bool
    water_quality_note: str | None
    humidity_need: HumidityNeed
    misting_helps: bool
    min_temperature_c: float
    max_temperature_c: float
    frost_tender: bool
    feeding_months: tuple[int, ...]  # 1..12, ascending, distinct
    feeding_interval_days: int | None
    repot_interval_months: int | None
    dormancy_months: tuple[int, ...]  # 1..12, ascending, distinct
    dormancy_signs: str | None
    pests: tuple[PestType, ...]
    toxicity: Toxicity
    crown_rot_prone: bool  # care's technique: bottom watering
    common_problems: tuple[CommonProblem, ...]
    recovery_signs: tuple[str, ...]
    created_at: AwareDatetime | None  # None for the built-in generic


class SpeciesKnowledge(Protocol):
    async def resolve(self, name: str) -> SpeciesKey | None: ...
    async def get(self, species_key: SpeciesKey) -> SpeciesProfile | None: ...
    async def get_or_create(self, name: str) -> SpeciesProfile: ...
    async def regenerate_with_note(self, name: str, note: str, actor: Actor) -> SpeciesProfile: ...
    def generic_profile(self) -> SpeciesProfile: ...


# --- DecisionAdvisor ----------------------------------------------------------------------------------


class DecisionProposal(_Frozen):
    kind: Literal["proposal"]
    plant_id: PlantId  # echoed from the state
    local_date: date  # echoed
    plant_revision: int  # echoed
    care_state_revision: int  # echoed
    action: DecisionAction  # before guards; the engine guards it
    due_in_days: int  # 0 is today
    urgency: Urgency
    amount_ml: int | None
    technique_hint: str | None
    reason: str  # one line
    confidence: float
    review_in_days: int
    extra_tasks: tuple[ExtraTask, ...]  # engine.md ExtraTask; chore kinds only
    status_suggestion: PlantStatus | None
    question: str | None
    clamped_fields: tuple[str, ...]  # fields clamped by the advisor, in clamp order
    served_model: str
    fallback_served: bool
    ai_call_id: AiCallId


class AdvisorFailure(_Frozen):
    kind: Literal["failure"]
    plant_id: PlantId
    local_date: date
    reason: Literal["refused", "truncated", "invalid_output", "unavailable", "rejected"]
    refusal_category: str | None
    ai_call_id: AiCallId | None  # None only if no ledger row could be written


class DecisionAdvisor(Protocol):
    async def advise(self, state: EvaluationState) -> DecisionProposal | AdvisorFailure: ...


# --- PhotoComparison ----------------------------------------------------------------------------------


class ComparisonResult(_Frozen):
    plant_id: PlantId
    earlier_attachment_id: AttachmentId | None  # None only with no_earlier_photo
    later_attachment_id: AttachmentId
    outcome: ComparisonOutcome
    evidence: str  # visible evidence; "" on a non-model inconclusive
    inconclusive_reason: InconclusiveReason | None  # set iff outcome is inconclusive
    retake_hint: str | None  # the model's retake advice when it answered inconclusive, else None
    comparison_id: ComparisonId | None  # set iff recorded through Health
    superseded: bool
    from_cache: bool


class PhotoComparison(Protocol):
    async def compare(
        self,
        plant_id: PlantId,
        later_attachment_id: AttachmentId,
        earlier_attachment_id: AttachmentId | None = None,
    ) -> ComparisonResult: ...


# --- Chat ---------------------------------------------------------------------------------------------


class ChatTurnRequest(_Frozen):
    plant_id: PlantId | None  # None: the general assistant (route general_chat)
    text: str  # the member's message (for a photo turn: the caption, or "")
    attachment_id: AttachmentId | None = None  # a photo of plant_id already attached through Photos


class TextDelta(_Frozen):
    kind: Literal["delta"]
    text: str  # raw model text as generated; may hold partial HTML


class FallbackNotice(_Frozen):
    kind: Literal["fallback"]
    served_model: str  # a fallback took over mid-stream; earlier deltas stay


class PlantFactPayload(_Frozen):  # exactly one field is set
    pot_size: PotSize | None = None
    pot_diameter_cm: float | None = None
    pot_material: PotMaterial | None = None
    drainage: Drainage | None = None
    saucer: bool | None = None
    medium: GrowingMedium | None = None
    near_radiator: bool | None = None
    rain_exposed: bool | None = None
    canopy_width_m: float | None = None


class CareEntryPayload(_Frozen):  # a care entry the member reported in chat
    care_kind: CareKind
    happened_on: (
        date | None
    )  # household-local; None when no day was given (then no Confirm, Chat rule 17)
    note: str | None


class SymptomPayload(_Frozen):
    symptom: SymptomKind
    note: str | None


class StatusPayload(_Frozen):
    status: PlantStatus
    reason: str


class Suggestion(_Frozen):
    suggestion_id: SuggestionId
    member_id: MemberId
    plant_id: PlantId  # suggestions come only from plant conversations
    kind: SuggestionKind  # plant_fact, care_entry, symptom, status: matches the payload type
    payload: PlantFactPayload | CareEntryPayload | SymptomPayload | StatusPayload
    state: SuggestionState
    created_at: AwareDatetime
    resolved_at: AwareDatetime | None


class TurnFinal(_Frozen):
    kind: Literal["final"]
    conversation_id: ConversationId
    message_id: ChatMessageId  # the stored answer (chat_messages row); answer_text reads it
    plant_id: PlantId | None
    text: str  # sanitised Telegram HTML, including any correction line
    correction_appended: bool
    served_model: str
    fallback_served: bool
    session_ended: bool  # True after a fallback-served turn: the next message starts a new session
    suggestions: tuple[
        Suggestion, ...
    ]  # pending suggestions of this conversation created since the previous turn


class TurnRefused(_Frozen):
    kind: Literal["refused"]
    refusal_category: str | None  # discard every delta shown for this turn


class TurnUnavailable(_Frozen):
    kind: Literal["unavailable"]
    reason: Literal["unavailable", "truncated"]


ChatEvent = TextDelta | FallbackNotice | TurnFinal | TurnRefused | TurnUnavailable


class EndSessionsResult(_Frozen):
    sessions_summarised: int
    conversations_deleted: int


class Chat(Protocol):
    def turn(
        self, request: ChatTurnRequest, actor: Actor
    ) -> AsyncIterator[ChatEvent]: ...  # async generator
    async def end_member_sessions(self, member_id: MemberId, purge: bool) -> EndSessionsResult: ...
    async def pending_suggestions(self, member_id: MemberId) -> tuple[Suggestion, ...]: ...
    async def resolve_suggestion(
        self, suggestion_id: SuggestionId, accepted: bool, actor: Actor
    ) -> Suggestion: ...
    async def answer_text(self, message_id: ChatMessageId, actor: Actor) -> str: ...


# --- Router -------------------------------------------------------------------------------------------


class MappedReply(_Frozen):
    kind: Literal["mapped"]
    plant_id: PlantId  # the plant MessageMap holds for the replied-to message


class UnmappedReply(_Frozen):
    kind: Literal["unmapped"]
    shown_plant_ids: tuple[
        PlantId, ...
    ]  # the plants that message showed (NudgeStore page rows); () for the navigation screen


class RouteRequest(_Frozen):
    member_id: MemberId
    text: str
    active_plant_id: PlantId | None
    reply: MappedReply | UnmappedReply | None


class Resolved(_Frozen):
    kind: Literal["resolved"]
    plant_id: PlantId
    stage: RouterStage  # reply_mapped, active_plant, lexical or model
    reply_override: bool  # True iff stage is reply_mapped and plant_id != active_plant_id


class Pick(_Frozen):
    kind: Literal["pick"]
    candidates: tuple[PlantId, ...]
    reason: Literal["lexical", "shown"]


class Ask(_Frozen):
    kind: Literal["ask"]  # no candidates; the bot offers the whole roster


class General(_Frozen):
    kind: Literal["general"]  # route to general_chat; not mapped to a plant


RouterOutcome = Resolved | Pick | Ask | General


class Router(Protocol):
    async def route(self, request: RouteRequest) -> RouterOutcome: ...


# --- LedgerQueries ------------------------------------------------------------------------------------


class MonthRef(_Frozen):
    year: int
    month: int  # 1..12
    time_zone: str  # IANA; the household zone the caller read from Household.time_zone()


class LocalDateRange(_Frozen):
    start: date
    end: date  # inclusive
    time_zone: str


class TokenTotals(_Frozen):
    calls: int
    input_tokens: int
    output_tokens: int
    cache_write_5m_tokens: int
    cache_write_1h_tokens: int
    cache_read_tokens: int
    cost_micros: int  # integer micro-dollars
    cost_unknown_calls: int


class RouteModelSpend(_Frozen):
    route: Route
    served_model: str  # the requested model when nothing was served
    totals: TokenTotals


class MonthTotal(_Frozen):
    year: int
    month: int
    totals: TokenTotals


class RouteCacheReads(_Frozen):
    route: Route
    calls: int
    cache_read_tokens: int
    prompt_tokens: int  # input + both writes + reads
    read_ratio: float  # cache_read_tokens / prompt_tokens; 0.0 when prompt_tokens is 0
    cache_write_5m_tokens: int
    cache_write_1h_tokens: int


class StageCount(_Frozen):
    stage: RouterStage
    count: int


class ClampCount(_Frozen):
    route: Route
    field: str
    count: int


class RefusalCount(_Frozen):
    route: Route
    category: str | None
    refused: int  # calls whose final stop_reason was refusal
    fallback_served: int  # calls served by a fallback model


class PlantCost(_Frozen):
    plant_id: PlantId
    calls: int
    cost_micros: int


class MonthSpend(_Frozen):
    year: int
    month: int
    cost_micros: int
    cost_unknown_calls: int


class CallSummary(_Frozen):
    ai_call_id: AiCallId
    route: Route
    served_model: str
    started_at: AwareDatetime
    plant_id: PlantId | None
    input_tokens: int
    output_tokens: int
    cost_micros: int


class CacheWarning(_Frozen):
    route: Route
    calls: int
    measured_ratio: float
    expected_min: float
    flagged: bool


class Translations(Protocol):
    """Stored English texts shown in a member's language (i18n.md section 5). Never calls a model."""

    async def show(self, lang: Language, texts: Sequence[str]) -> tuple[str, ...]: ...
    async def request(self, lang: Language, texts: Sequence[str]) -> None: ...


class LedgerQueries(Protocol):
    async def spend_by_route_model(self, month: MonthRef) -> tuple[RouteModelSpend, ...]: ...
    async def monthly_totals(self, first: MonthRef, last: MonthRef) -> tuple[MonthTotal, ...]: ...
    async def cache_reads(self, month: MonthRef) -> tuple[RouteCacheReads, ...]: ...
    async def router_stage_counts(self, month: MonthRef) -> tuple[StageCount, ...]: ...
    async def clamp_counts(self, month: MonthRef) -> tuple[ClampCount, ...]: ...
    async def refusals(self, month: MonthRef) -> tuple[RefusalCount, ...]: ...
    async def cost_per_plant(self, month: MonthRef) -> tuple[PlantCost, ...]: ...
    async def month_to_date_spend(self, time_zone: str) -> MonthSpend: ...
    async def most_expensive_calls(
        self, period: LocalDateRange, limit: int = 10
    ) -> tuple[CallSummary, ...]: ...
    async def cache_warnings(self, month: MonthRef) -> tuple[CacheWarning, ...]: ...


# --- section 8: the ledger's recording DTOs (the suites arrange rows with them) -------------------------


class AttemptUsage(_Frozen):
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_5m_tokens: int = 0
    cache_write_1h_tokens: int = 0
    cache_read_tokens: int = 0


class AiCallRecord(_Frozen):
    route: Route
    requested_model: str
    served_model: str | None
    fallback_served: bool = False
    effort: Effort
    is_batch: bool = False
    batch_custom_id: str | None = None
    prompt_version_shared: str
    prompt_version_route: str
    schema_hash: str | None = None
    attempts: tuple[AttemptUsage, ...] = ()  # usage.iterations, or one attempt from usage
    latency_ms: int | None = None
    ttft_ms: int | None = None  # streamed routes
    stop_reason: str | None = None
    refusal_category: str | None = None
    error_kind: AiErrorKind | None = None  # None on ok
    response_id: str | None = None
    clamped_fields: tuple[str, ...] = ()  # one name per clamp, in clamp order, repeats allowed
    diagnostics: Mapping[str, Any] | None = None  # chat routes: the response's diagnostics object
    plant_id: PlantId | None = None
    member_id: MemberId | None = None
    conversation_id: ConversationId | None = None
    session_id: str | None = None
    started_at: AwareDatetime


# --- section 9: route output models (wire schemas carry no limits; clamps are code, section 10) -------


class IdentifyCandidateOut(_Frozen):
    scientific_name: str
    genus: str
    common_name: str | None
    confidence: float  # 0..1
    features_seen: tuple[str, ...]
    look_alikes: tuple[str, ...]


class IdentifyOutput(_Frozen):
    identifiable: bool
    candidates: tuple[IdentifyCandidateOut, ...]  # at most 3, best first
    health_observations: tuple[str, ...]
    visible_problems: bool
    pot_estimate: PotSize
    view_types: tuple[ViewType, ...]  # one per photo, in the order sent
    photo_advice: str | None


class SpeciesProfileOutput(_Frozen):
    recognised: bool
    scientific_name: str | None
    common_name: str | None
    light_class: LightClass
    sun_tolerance: SunTolerance
    watering_sensitivity: WateringSensitivity
    growing_interval_days: int
    rest_interval_days: int
    watering_method: str
    amount_guidance: str
    water_quality_sensitive: bool
    water_quality_note: str | None
    humidity_need: HumidityNeed
    misting_helps: bool
    min_temperature_c: float
    max_temperature_c: float
    frost_tender: bool
    feeding_months: tuple[int, ...]
    feeding_interval_days: int | None
    repot_interval_months: int | None
    dormancy_months: tuple[int, ...]
    dormancy_signs: str | None
    pests: tuple[PestType, ...]
    toxicity: Toxicity
    crown_rot_prone: bool
    common_problems: tuple[CommonProblem, ...]
    recovery_signs: tuple[str, ...]


class DiagnoseOutput(_Frozen):
    content: DiagnosisContent
    confidence: float  # 0..1


class RescueOutput(_Frozen):
    summary: str
    plan: StagedPlan


class SecondOpinionOutput(_Frozen):
    opinion: SecondOpinion


class ExtraTaskOut(
    _Frozen
):  # any TaskKind on the wire; DecisionAdvisor rule 4 keeps chore kinds only
    kind: TaskKind
    due_in_days: int
    note: str


class DecisionOutput(_Frozen):
    action: DecisionAction
    due_in_days: int
    urgency: Urgency
    amount_ml: int | None
    technique_hint: str | None
    reason: str
    confidence: float
    review_in_days: int
    extra_tasks: tuple[ExtraTaskOut, ...]
    status_suggestion: PlantStatus | None
    question: str | None


class GuardCheckOutput(_Frozen):
    contradicts_water_hold: bool
    contradicts_feed_hold: bool


class RouterOutput(_Frozen):
    choice: Literal["plant", "general", "ask"]
    plant_number: int | None  # 1-based roster line when choice is "plant"


class SuggestedUpdate(_Frozen):  # exactly the field matching kind is set
    kind: SuggestionKind
    plant_fact: PlantFactPayload | None
    care_entry: CareEntryPayload | None
    symptom: SymptomPayload | None
    status: StatusPayload | None


class SummariseOutput(_Frozen):
    summary: str
    suggestions: tuple[SuggestedUpdate, ...]


class TranslateItem(_Frozen):
    id: int  # echoes the input item's id
    text: str


class TranslateOutput(_Frozen):  # route translate (i18n.md section 5)
    items: tuple[TranslateItem, ...]


class CompareOutput(_Frozen):
    outcome: ComparisonOutcome
    evidence: str
    inconclusive_reason: Literal["views_differ", "symptom_hidden", "other"] | None
    retake_hint: str | None
    earlier_view: ViewType
    later_view: ViewType


class WeeklyReviewOutput(_Frozen):
    review: WeeklyReview  # services.md
    health_digest: str  # replaces dossiers.health_digest when applied

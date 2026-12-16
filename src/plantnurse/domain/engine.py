"""Engine: DTOs, guarded advice, evaluation state, Engine, CareGuard, DecisionStore (docs/contracts/engine.md).

JobRunner and JobOutcome are defined in plantnurse.container and re-exported here."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Literal, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict, field_validator

from plantnurse.container import JobOutcome, JobRunner
from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import (
    CHORE_KINDS,
    AttentionReason,
    CareKind,
    CareOrigin,
    CheckKind,
    ChoreCadence,
    DecisionAction,
    DecisionSource,
    Drainage,
    EstimateFlag,
    FeedAdvice,
    GrowingMedium,
    GrowthSeason,
    HumidityNeed,
    IssueKey,
    Language,
    LightBand,
    LightClass,
    PlantStatus,
    PotSize,
    ProfileSource,
    ReadingLevel,
    ReadingMeaning,
    ReviewTrend,
    StandingRiskKind,
    SunTolerance,
    SymptomKind,
    TaskKind,
    TaskOrigin,
    UnavailableReason,
    Urgency,
    WateringSensitivity,
)
from plantnurse.domain.ids import CareEntryId, DecisionId, OccurrenceId, PlantId, SpeciesKey
from plantnurse.domain.light_weather import WeatherSummary
from plantnurse.domain.services import CompletionCheck, Evidence, Reading

__all__ = ["JobOutcome", "JobRunner", "guard_action"]


class Hold(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal["water", "feed"]
    reason: str  # display-ready
    evidence: tuple[Evidence, ...]


class AdviceAlert(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal[
        "urgent", "pest"
    ]  # urgent: an open urgent alert (weather alerts included); pest: an active pest protocol
    summary: str  # display-ready; stays visible beside a check request


class GuardedAdvice(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    computed_at: AwareDatetime
    plant_revision: int
    care_state_revision: int
    action: DecisionAction  # what may be advised now
    next_on: date | None  # expected next watering or check day (an estimate unless a task fixes it)
    amount_ml: int | None
    amount_range_ml: (
        tuple[int, int] | None
    )  # Technique.amount_min_ml, amount_max_ml; None when the technique has none
    technique: str | None  # display-ready: CareAdvisor.technique_for(plant_id).text, guarded
    check_kind: CheckKind | None  # when action is check_first
    feed: FeedAdvice  # full, half or held
    holds: tuple[Hold, ...]  # active holds on watering and feeding
    evidence: tuple[Evidence, ...]  # facts (is_estimate False)
    estimates: tuple[Evidence, ...]  # estimates (is_estimate True)
    estimate_flags: tuple[EstimateFlag, ...]
    alerts: tuple[AdviceAlert, ...]
    decision_id: DecisionId | None
    decision_source: DecisionSource | None


class CareWindow(BaseModel):
    model_config = ConfigDict(frozen=True)

    earliest_on: date
    latest_on: date


class EstimatorOutput(BaseModel):
    model_config = ConfigDict(frozen=True)

    interval_days: float  # current estimate, learned factor applied
    unlearned_interval_days: float
    ready_on: date | None  # estimated dry/ready day; None: water culture
    learned_factor: float  # 0.5-2.0; 1.0 without history
    factors: Mapping[str, float]  # name -> factor applied
    season: GrowthSeason
    calibration_cycles_completed: int
    no_cycle_yet: bool
    is_estimate: bool  # always True; kept explicit for display


class CycleEstimate(BaseModel):  # per past cycle, for the health rules
    model_config = ConfigDict(frozen=True)

    watering_id: CareEntryId  # the cycle-starting watering (joins Care.cycles)
    cycle_started_at: AwareDatetime
    estimated_ready_on: date
    interval_days: float
    first_ready_reading_at: AwareDatetime | None
    reading_at_due: ReadingMeaning | None  # the latest reading on the estimated ready day, if any


class ExtraTask(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: TaskKind  # must be in CHORE_KINDS (plantnurse.domain.enums); a validator rejects any other kind
    due_in_days: int
    note: str

    @field_validator("kind")
    @classmethod
    def _chore_only(cls, kind: TaskKind) -> TaskKind:
        if kind not in CHORE_KINDS:
            raise ValueError(f"{kind.value} is not a chore kind")
        return kind


class GuardOverride(BaseModel):
    model_config = ConfigDict(frozen=True)

    guard: str  # stable guard name, e.g. "wet_veto", "check_first_trouble", "twelve_hours"
    from_action: DecisionAction
    to_action: DecisionAction
    reason: str


class Decision(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: DecisionId
    plant_id: PlantId
    local_date: date
    made_at: AwareDatetime
    source: DecisionSource
    action: DecisionAction  # after guards
    proposed_action: DecisionAction | None
    due_on: date
    urgency: Urgency
    amount_ml: int | None
    technique_hint: str | None
    reason: str  # built from the guarded outcome
    confidence: float | None
    review_on: date
    extra_tasks: tuple[ExtraTask, ...]
    status_suggestion: PlantStatus | None
    question: str | None
    input_hash: str
    plant_revision: int
    care_state_revision: int
    guard_overrides: tuple[GuardOverride, ...]
    clamped_fields: tuple[str, ...]
    failure_kind: str | None
    superseded_at: AwareDatetime | None


class UpcomingDay(BaseModel):
    model_config = ConfigDict(frozen=True)

    day: date
    is_care_day: bool
    plant_ids: tuple[PlantId, ...]
    occurrence_ids: tuple[OccurrenceId, ...]


class PlantUpcoming(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    next_kind: TaskKind | None
    next_on: date | None
    occurrence_id: OccurrenceId | None  # None when the date comes from the estimator
    is_estimate: bool


class Upcoming(BaseModel):
    model_config = ConfigDict(frozen=True)

    from_date: date
    days: tuple[UpcomingDay, ...]  # from_date .. from_date + days - 1
    next_care_day: date | None
    next_care_day_plant_count: int
    plants: tuple[PlantUpcoming, ...]  # every active plant, by next_on (None last), then plant ID


class AttentionItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    rank: int  # 1 = most severe
    status: PlantStatus
    overdue_count: int
    open_urgent_alerts: int
    open_risks: int
    reasons: tuple[AttentionReason, ...]


class ReadingSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    check_kind: CheckKind
    level: ReadingLevel
    meaning: ReadingMeaning
    happened_at: AwareDatetime
    hours_ago: float
    in_current_cycle: bool


class WateringSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: CareKind
    happened_at: AwareDatetime
    days_ago: float
    approximate: bool
    origin: CareOrigin


class LightSummary(
    BaseModel
):  # from Light.light_verdict (light-weather.md); every value None when it raises NotAvailable
    model_config = ConfigDict(frozen=True)

    band: LightBand | None  # LightVerdict.band; None: not available
    growing_season_dli: float | None  # LightVerdict.growing_season_dli
    survival_min: float | None  # LightVerdict.thresholds.survival_min
    good_growth_min: float | None  # LightVerdict.thresholds.good_growth_min
    direct_sun_hours: float | None  # LightVerdict.current_month_sun_hours
    scorch: bool  # LightVerdict.scorch_risk; False when not available
    unavailable_reason: UnavailableReason | None  # the NotAvailable reason; None when available


class EvaluationState(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    local_date: date
    plant_revision: int
    care_state_revision: int
    species_key: SpeciesKey | None
    species_name: str | None
    profile_source: ProfileSource
    profile_reviewed: bool
    medium: GrowingMedium
    watering_sensitivity: WateringSensitivity | None  # None: unknown class (Engine rule 12)
    light_class: LightClass | None
    sun_tolerance: SunTolerance | None
    misting_helps: bool | None
    # the profile's humidity need; None: unknown class; not in the input hash
    humidity_need: HumidityNeed | None
    feeding_months: tuple[int, ...]
    dormant_now: bool
    status: PlantStatus
    status_trend: ReviewTrend  # the trend of Health.latest_review(plant_id) when it is at most 14 days old, else unclear
    recently_upgraded: bool
    new: bool
    calibrating: bool
    days_since_watering: float | None  # None: unknown
    current_reading: ReadingSummary | None
    recent_waterings: tuple[WateringSummary, ...]  # last 5, newest first
    recent_readings: tuple[ReadingSummary, ...]  # last 5, newest first
    estimate: EstimatorOutput
    light: LightSummary
    outdoor: bool
    rain_exposed: bool
    rain_in_last_24h: bool
    outdoor_weather: (
        WeatherSummary | None
    )  # Weather.summary(local_date), light-weather.md; outdoor plants only; None when it raises NotAvailable
    heating_season: bool | None  # Weather.heating_season().on; None when it raises NotAvailable
    open_symptoms: tuple[SymptomKind, ...]
    open_issue: IssueKey | None
    nutrient_deficiency: bool
    standing_risks: tuple[StandingRiskKind, ...]
    technique_method: str | None
    amount_range_ml: tuple[int, int] | None
    pot_size: PotSize
    drainage: Drainage
    notes: tuple[
        str, ...
    ]  # the 5 newest user-written notes for the plant (Notes.list), newest first; the advisor fences them as data
    guards: GuardedAdvice  # what the guards allow right now


class Engine(Protocol):
    async def guarded_advice(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> GuardedAdvice: ...
    async def can_complete(
        self, occurrence_id: OccurrenceId, seen_care_revision: int, *, lang: Language = Language.en
    ) -> CompletionCheck: ...
    async def window_for(
        self, kind: TaskKind, origin: TaskOrigin, plant_id: PlantId, due_on: date
    ) -> CareWindow: ...
    async def snooze_limit(self, occurrence_id: OccurrenceId) -> date | None: ...
    async def next_check_in_days(self, plant_id: PlantId, meaning: ReadingMeaning) -> int: ...
    async def estimate(self, plant_id: PlantId) -> EstimatorOutput: ...
    async def cycle_estimates(
        self, plant_id: PlantId, *, limit: int = 6
    ) -> tuple[CycleEstimate, ...]: ...
    async def evaluation_state(self, plant_id: PlantId) -> EvaluationState: ...
    async def upcoming(self, from_date: date, days: int = 14) -> Upcoming: ...
    async def attention(self) -> tuple[AttentionItem, ...]: ...
    async def evaluate_now(self, plant_id: PlantId) -> Decision: ...
    async def chore_cadences(self, plant_id: PlantId) -> dict[TaskKind, ChoreCadence]: ...
    async def cadence_answered(self, plant_id: PlantId, kind: TaskKind) -> bool: ...
    async def set_chore_cadence(
        self, actor: Actor, plant_id: PlantId, kind: TaskKind, cadence: ChoreCadence
    ) -> None: ...


class CareGuard(Protocol):
    async def can_complete(
        self, occurrence_id: OccurrenceId, seen_care_revision: int, *, lang: Language = Language.en
    ) -> CompletionCheck: ...
    async def water_allowed(
        self, plant_id: PlantId, *, with_reading: Reading | None = None
    ) -> bool: ...


class DecisionStore(Protocol):
    async def current(self, plant_id: PlantId, on: date) -> Decision | None: ...
    async def history(self, plant_id: PlantId, *, limit: int = 20) -> tuple[Decision, ...]: ...
    async def for_date(self, on: date) -> tuple[Decision, ...]: ...
    async def all_covered(self, on: date) -> bool: ...


class CareWindowsPart(Protocol):
    async def window_for(
        self, kind: TaskKind, origin: TaskOrigin, plant_id: PlantId, due_on: date
    ) -> CareWindow: ...
    async def snooze_limit(self, occurrence_id: OccurrenceId) -> date | None: ...
    async def upcoming(self, from_date: date, days: int = 14) -> Upcoming: ...
    async def attention(self) -> tuple[AttentionItem, ...]: ...
    async def chore_cadences(self, plant_id: PlantId) -> dict[TaskKind, ChoreCadence]: ...
    async def cadence_answered(self, plant_id: PlantId, kind: TaskKind) -> bool: ...
    async def set_chore_cadence(
        self, actor: Actor, plant_id: PlantId, kind: TaskKind, cadence: ChoreCadence
    ) -> None: ...


def guard_action(proposed: DecisionAction, advice: GuardedAdvice) -> DecisionAction:
    """engine.md section 1: advice.action when proposed is water and the advice is not water, else proposed."""
    if proposed is DecisionAction.water and advice.action is not DecisionAction.water:
        return advice.action
    return proposed

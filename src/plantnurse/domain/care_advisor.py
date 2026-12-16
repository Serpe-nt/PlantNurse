"""Care advisor: standing risks, technique, check wording, light advice, recovery, pests, monthly report (docs/contracts/care-advisor.md)."""

from __future__ import annotations

from datetime import date
from typing import Literal, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict

from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import (
    BestSpotOutcome,
    CheckKind,
    DiagnosisAction,
    GrowingMedium,
    Language,
    LightBand,
    ObservationKind,
    PestPhase,
    PestType,
    PlanKind,
    PlantStatus,
    PositiveSign,
    ReadingLevel,
    ReadingMeaning,
    ReportTrend,
    RescueState,
    RiskCloseReason,
    StandingRiskKind,
    UnavailableReason,
    WateringMethod,
    WateringSensitivity,
)
from plantnurse.domain.ids import (
    DiagnosisId,
    HealthLogId,
    MemberId,
    OccurrenceId,
    PlantId,
    ProtocolId,
    RiskId,
    RoomId,
    WindowId,
)


class TriggerFact(BaseModel):
    model_config = ConfigDict(frozen=True)
    name: str  # e.g. "drainage", "pot_diameter_cm", "canopy_width_cm", "growing_season_dli"
    value: str  # canonical text of the value, e.g. "no", "30", "0.8"


class StandingRisk(BaseModel):
    model_config = ConfigDict(frozen=True)
    risk_id: RiskId
    plant_id: PlantId
    kind: StandingRiskKind
    key: str  # "risk.<kind>"
    explanation: str  # why it matters, display-ready
    fix: str  # the one-time fix, display-ready
    trigger: tuple[TriggerFact, ...]  # the facts that opened it, sorted by name
    is_estimate: bool  # see the table in 2.1
    opened_at: AwareDatetime
    fix_occurrence_id: OccurrenceId | None
    source_diagnosis_id: DiagnosisId | None  # set when a diagnosis opened it
    closed_at: AwareDatetime | None = None
    close_reason: RiskCloseReason | None = None
    closed_by: MemberId | None = None
    close_note: str | None = None  # the admin's dismissal reason (standing_risks.close_note)


RoomPatternCause = Literal[
    "radiator", "cold_draught", "too_dark", "scorch_risk", "dry_heated_air", "unknown"
]


class RoomPattern(BaseModel):
    """Several plants in one room with signs at once (section 2.3, owner decision 2026-12-13)."""

    model_config = ConfigDict(frozen=True)
    room_id: RoomId
    plant_ids: tuple[PlantId, ...]  # the plants with a sign, ascending
    since: date  # household-local date of the earliest sign counted
    cause: RoomPatternCause
    text: str  # display-ready


class TechniqueNote(BaseModel):
    model_config = ConfigDict(frozen=True)
    key: str  # "technique.note.<name>"
    text: str


class Technique(BaseModel):
    model_config = ConfigDict(frozen=True)
    plant_id: PlantId
    method: WateringMethod
    key: str  # "technique.<method>"
    amount_min_ml: int | None  # None for bark, reservoir and water culture
    amount_max_ml: int | None  # equal to amount_min_ml for measured small amounts
    amount_is_estimate: bool  # true when the pot size is unknown
    empty_saucer: bool
    text: str  # one line: "About 400-650 ml, soak and drain."
    notes: tuple[TechniqueNote, ...]
    amount_factor: float = 1.0  # learned factor, section 3 rule 2b (owner decision 2026-12-13)
    amount_note: str | None = None  # "Amount tuned up 15%: it dried out early before.", or None


class CheckAnswer(BaseModel):
    model_config = ConfigDict(frozen=True)
    level: ReadingLevel
    meaning: ReadingMeaning
    label: str  # the button on a check: "Still moist"
    not_yet_label: str | None  # the button on a watering sheet; None for a ready answer


class CheckWording(BaseModel):
    model_config = ConfigDict(frozen=True)
    check_kind: CheckKind  # passed to Care.record_reading
    key: str  # "check.<check_kind>"
    short: str  # the check in short (Soil walk rows)
    question: str
    answers: tuple[CheckAnswer, CheckAnswer, CheckAnswer]  # always three, in the order below
    method_hint: str
    note: str | None = None  # the fungus-gnat note (check_wording only)


class SpotPlace(BaseModel):
    model_config = ConfigDict(frozen=True)
    room_id: RoomId
    x_m: float
    y_m: float
    height_m: float  # canopy height of the candidate
    window_id: WindowId | None  # the window the words refer to
    words: str  # "Living room: on the sill of the south window"
    band: LightBand | None  # None in compare-only results (dark months)
    growing_season_dli: float  # mol/m²/day, level plane; an estimate
    scorch: bool


class SteppedMove(BaseModel):
    model_config = ConfigDict(frozen=True)
    first: SpotPlace  # the halfway spot
    days: int  # 7 (starting value)
    text: str  # "First 7 days here, then the final spot."


class SpotOption(BaseModel):
    model_config = ConfigDict(frozen=True)
    place: SpotPlace
    step: SteppedMove | None


class BestSpotAdvice(BaseModel):
    model_config = ConfigDict(frozen=True)
    plant_id: PlantId
    outcome: BestSpotOutcome
    key: str  # "spot.<outcome>"
    text: str  # the headline in words
    current_band: LightBand | None  # the plant's verdict; None when not available
    current_dli: float | None  # its growing-season light (estimate)
    spots: tuple[SpotOption, ...]  # 0-3, best first
    scorch_warning: str | None  # spring-scorch look-ahead, any outcome
    unavailable_reason: UnavailableReason | None = None
    is_estimate: bool = True


class RecoveryEpisode(BaseModel):
    model_config = ConfigDict(frozen=True)
    episode_id: ProtocolId  # the care_protocols row (kind recovery); ai-routes.md episode_id
    plant_id: PlantId
    started_at: AwareDatetime
    started_on: date
    hold_in_place_until: date  # started_on + 14 days
    rescue: RescueState
    rescue_plan_log_id: HealthLogId | None
    stall_clock_from: AwareDatetime
    stall_due_on: date
    second_opinion_requested_at: AwareDatetime | None


class UpgradeSuggestion(BaseModel):
    model_config = ConfigDict(frozen=True)
    plant_id: PlantId
    from_status: PlantStatus
    to_status: PlantStatus  # exactly one level better
    positive_sign: PositiveSign
    positive_sign_at: AwareDatetime
    suggested_at: AwareDatetime
    key: str  # "upgrade.<to_status>"
    text: str  # "New growth on Tue 1 Dec and no new symptoms for 14 days: mark it stressed?"


class PlanStepView(BaseModel):
    model_config = ConfigDict(frozen=True)
    day_offset: int
    due_on: date
    action: DiagnosisAction
    wording: str  # the plan's wording, or the replacement when held
    observation: ObservationKind | None
    held: bool
    held_reason: str | None
    occurrence_id: OccurrenceId | None


class PlanView(BaseModel):
    model_config = ConfigDict(frozen=True)
    plant_id: PlantId
    plan_kind: PlanKind
    health_log_id: HealthLogId | None  # None for a plan derived from diagnosis actions
    diagnosis_id: DiagnosisId | None
    starts_on: date
    steps: tuple[PlanStepView, ...]
    standing_instructions: str | None


class PestProtocolView(BaseModel):
    model_config = ConfigDict(frozen=True)
    protocol_id: ProtocolId
    plant_id: PlantId
    pest_type: PestType
    started_at: AwareDatetime
    phase: PestPhase  # rounds, traps or inspections
    rounds_total: int  # 0 for fungus gnats
    rounds_done: int
    next_due_on: date | None
    clean_inspections: int  # 0, 1 or 2
    key: str  # "pest.<pest_type>"
    text: str  # "Spider mites: treatment round 2 of 3 due Thu 3 Dec. Keep it apart from other plants."


class ReportPlant(BaseModel):
    model_config = ConfigDict(frozen=True)
    plant_id: PlantId
    name: str  # nickname when the report was built
    trend: ReportTrend  # recovering, stable, declining
    status_start: PlantStatus
    status_end: PlantStatus
    declining_two_months: bool


class ReportStatusChange(BaseModel):
    model_config = ConfigDict(frozen=True)
    plant_id: PlantId
    old_status: PlantStatus
    new_status: PlantStatus
    happened_at: AwareDatetime


class ReportRisk(BaseModel):
    model_config = ConfigDict(frozen=True)
    risk_id: RiskId
    plant_id: PlantId
    kind: StandingRiskKind
    at: AwareDatetime  # opened_at or closed_at
    close_reason: RiskCloseReason | None = None


class MonthlyReport(BaseModel):
    model_config = ConfigDict(frozen=True)
    month: str  # "YYYY-MM"
    built_at: AwareDatetime
    plants: tuple[ReportPlant, ...]  # ordered by plant_id
    status_changes: tuple[ReportStatusChange, ...]
    risks_opened: tuple[ReportRisk, ...]
    risks_closed: tuple[ReportRisk, ...]
    done_on_time: int
    done_late: int
    skipped: int
    headline: str  # "November: 3 recovering, 8 stable, 1 declining."


class ReportNotice(BaseModel):
    model_config = ConfigDict(frozen=True)
    month: str
    line: str  # "Your monthly plant report is ready — open it from Home."


class CareAdvisor(Protocol):
    # Standing risks (§2)
    async def standing_risks(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> tuple[StandingRisk, ...]: ...
    async def open_risks(self, *, lang: Language = Language.en) -> tuple[StandingRisk, ...]: ...
    async def evaluate_risks(self, plant_id: PlantId) -> tuple[StandingRisk, ...]: ...
    async def dismiss_risk(self, actor: Actor, risk_id: RiskId, reason: str) -> StandingRisk: ...
    async def room_patterns(
        self, room_id: RoomId | None = None, *, lang: Language = Language.en
    ) -> tuple[RoomPattern, ...]: ...

    # Technique and check wording (§3, §4)
    async def technique_for(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> Technique: ...
    async def check_wording(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> CheckWording | None: ...
    def check_wording_for(
        self,
        medium: GrowingMedium,
        sensitivity: WateringSensitivity | None,
        *,
        pot_diameter_cm: float | None = None,
        lang: Language = Language.en,
    ) -> CheckWording | None: ...

    # Light advice (§5)
    async def best_spot(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> BestSpotAdvice: ...

    # Protocol state (§6, §7)
    async def active_pest_protocol(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> PestProtocolView | None: ...
    async def recovery_episode(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> RecoveryEpisode | None: ...
    async def upgrade_suggestion(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> UpgradeSuggestion | None: ...
    async def current_plan(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> PlanView | None: ...

    # Monthly report (§8)
    async def build_report(self, month: str) -> MonthlyReport: ...
    async def latest_report(self, *, lang: Language = Language.en) -> MonthlyReport | None: ...
    async def report_ready(self, *, lang: Language = Language.en) -> ReportNotice | None: ...
    async def mark_announced(self, month: str) -> None: ...
    async def report_unseen(self, member_id: MemberId) -> bool: ...
    async def mark_seen(self, member_id: MemberId) -> None: ...

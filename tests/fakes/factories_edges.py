"""Fixed-value factories for the edge fakes (identical data on every run, no randomness, no clock).

species_profile, generic_species_profile, weather_hours, decision_result, evaluation_state and the
route output models the conformance suites script (identify_output, diagnose_output, ...). There is no
Analysis DTO in the contracts, so there is no analysis factory.
"""

from __future__ import annotations

import enum
import inspect
import types
import typing
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, get_args, get_origin

from pydantic import AwareDatetime, BaseModel

from plantnurse.domain.ai import (
    CompareOutput,
    DecisionOutput,
    DecisionProposal,
    DiagnoseOutput,
    ExtraTaskOut,
    IdentifyCandidateOut,
    IdentifyOutput,
    RescueOutput,
    SecondOpinionOutput,
    SpeciesProfile,
    SpeciesProfileOutput,
    SuggestedUpdate,
    SummariseOutput,
    Toxicity,
)
from plantnurse.domain.engine import EvaluationState
from plantnurse.domain.enums import (
    ComparisonOutcome,
    DecisionAction,
    DiagnosisAction,
    HumidityNeed,
    IssueKey,
    LightClass,
    ObservationKind,
    PestType,
    PotSize,
    ProfileLevel,
    ProfileSource,
    SuggestionKind,
    SunTolerance,
    TaskKind,
    ToxicityLevel,
    Urgency,
    ViewType,
    WateringSensitivity,
)
from plantnurse.domain.ids import AiCallId, PlantId, SpeciesKey
from plantnurse.domain.light_weather import WeatherHour
from plantnurse.domain.services import (
    DiagnosisActionItem,
    DiagnosisCause,
    DiagnosisContent,
    FollowUpSpec,
    PlanStage,
    SecondOpinion,
    StagedPlan,
)

FIXED_NOW = datetime(2026, 3, 29, 9, 30, tzinfo=UTC)


# --- species profiles ---------------------------------------------------------------------------
def species_profile(
    species_key: str = "monstera deliciosa",
    *,
    light_class: LightClass = LightClass.bright_indirect,
    sun_tolerance: SunTolerance = SunTolerance.low,
    watering_sensitivity: WateringSensitivity = WateringSensitivity.average,
    humidity_need: HumidityNeed = HumidityNeed.medium,
    misting_helps: bool = False,
    min_temperature_c: float = 10.0,
    max_temperature_c: float = 30.0,
    feeding_months: tuple[int, ...] = (4, 5, 6, 7, 8, 9),
    toxicity: Toxicity | None = None,
    version: int = 1,
    source: ProfileSource = ProfileSource.generated,
    reviewed: bool = False,
    level: ProfileLevel = ProfileLevel.species,
) -> SpeciesProfile:
    return SpeciesProfile(
        species_key=SpeciesKey(species_key),
        profile_id=None,
        version=version,
        level=level,
        source=source,
        reviewed=reviewed,
        flags=(),
        scientific_name=species_key.capitalize(),
        common_name=None,
        light_class=light_class,
        sun_tolerance=sun_tolerance,
        watering_sensitivity=watering_sensitivity,
        base_intervals=(_interval("growing", 8), _interval("rest", 14)),
        watering_method="Water when the top 2 cm are dry, then let it drain.",
        amount_guidance="Small pot 150 ml, medium 300 ml, large 600 ml.",
        water_quality_sensitive=False,
        water_quality_note=None,
        humidity_need=humidity_need,
        misting_helps=misting_helps,
        min_temperature_c=min_temperature_c,
        max_temperature_c=max_temperature_c,
        frost_tender=True,
        feeding_months=feeding_months,
        feeding_interval_days=30,
        repot_interval_months=24,
        dormancy_months=(),
        dormancy_signs=None,
        pests=(PestType.spider_mites,),
        toxicity=toxicity
        or Toxicity(
            cats=ToxicityLevel.toxic,
            dogs=ToxicityLevel.toxic,
            children=ToxicityLevel.mild,
            note=None,
        ),
        crown_rot_prone=False,
        common_problems=(),
        recovery_signs=("New leaves",),
        created_at=FIXED_NOW,
    )


def _interval(season: str, days: int) -> Any:
    from plantnurse.domain.ai import SeasonalInterval
    from plantnurse.domain.enums import GrowthSeason

    return SeasonalInterval(season=GrowthSeason(season), days=days)


def generic_species_profile() -> SpeciesProfile:
    """The built-in conservative profile of ai-routes.md (SpeciesKnowledge rule 10)."""
    unknown = ToxicityLevel.unknown
    return SpeciesProfile(
        species_key=SpeciesKey("unknown houseplant"),
        profile_id=None,
        version=0,
        level=ProfileLevel.genus,
        source=ProfileSource.generic,
        reviewed=False,
        flags=(),
        scientific_name=None,
        common_name=None,
        light_class=LightClass.bright_indirect,
        sun_tolerance=SunTolerance.low,
        watering_sensitivity=WateringSensitivity.average,
        base_intervals=(_interval("growing", 8), _interval("rest", 12)),
        watering_method="Check the soil first; water when the top third is dry, then let it drain.",
        amount_guidance="",
        water_quality_sensitive=False,
        water_quality_note=None,
        humidity_need=HumidityNeed.medium,
        misting_helps=False,
        min_temperature_c=10.0,
        max_temperature_c=30.0,
        frost_tender=True,
        feeding_months=(4, 5, 6, 7, 8, 9),
        feeding_interval_days=30,
        repot_interval_months=24,
        dormancy_months=(),
        dormancy_signs=None,
        pests=(),
        toxicity=Toxicity(cats=unknown, dogs=unknown, children=unknown, note=None),
        crown_rot_prone=False,
        common_problems=(),
        recovery_signs=(),
        created_at=None,
    )


# --- weather ------------------------------------------------------------------------------------
def weather_hours(
    first_hour_end: datetime,
    count: int,
    *,
    is_forecast: bool = False,
    fetched_at: datetime | None = None,
    base_temperature_c: float = 12.0,
) -> tuple[WeatherHour, ...]:
    """`count` consecutive hours from `first_hour_end` (UTC, on the hour): a fixed daily pattern."""
    fetched = fetched_at or first_hour_end
    rows = []
    for i in range(count):
        end = first_hour_end + timedelta(hours=i)
        hour = end.astimezone(UTC).hour
        daylight = max(0.0, 1.0 - abs(hour - 12) / 6.0)
        rows.append(
            WeatherHour(
                hour_end=end,
                is_forecast=is_forecast,
                fetched_at=fetched,
                temperature_c=round(base_temperature_c + 4.0 * daylight, 2),
                relative_humidity=65.0,
                precipitation_mm=0.0,
                cloud_cover=40.0,
                wind_speed_ms=3.0,
                wind_gusts_ms=6.0,
                snow_depth_m=0.0,
                direct_radiation=round(300.0 * daylight, 2),
                direct_normal_irradiance=round(450.0 * daylight, 2),
                diffuse_radiation=round(80.0 * daylight, 2),
                shortwave_radiation=round(380.0 * daylight, 2),
            )
        )
    return tuple(rows)


# --- generic DTO sampler (fixed values) ----------------------------------------------------------
_OVERRIDES: dict[tuple[str, str], Any] = {("ExtraTask", "kind"): TaskKind.rotate}


def _value(tp: Any, owner: str = "", field: str = "") -> Any:
    if (owner, field) in _OVERRIDES:
        return _OVERRIDES[owner, field]
    if hasattr(tp, "__supertype__"):
        return _value(tp.__supertype__)
    origin, args = get_origin(tp), get_args(tp)
    if origin is typing.Annotated:
        return _value(args[0], owner, field)
    if origin in (typing.Union, types.UnionType):
        members = [a for a in args if a is not type(None)]
        return _value(members[0], owner, field)
    if origin is typing.Literal:
        return args[0]
    if origin is tuple:
        if len(args) == 2 and args[1] is Ellipsis:
            return (_value(args[0], owner, field),)
        return tuple(_value(a, owner, field) for a in args)
    if origin is not None and inspect.isclass(origin) and issubclass(origin, typing.Mapping):
        return {"k": 1}
    if inspect.isclass(tp):
        if issubclass(tp, BaseModel):
            return _sample(tp)
        if issubclass(tp, enum.Enum):
            return next(iter(tp))
        simple: dict[Any, Any] = {
            bool: True,
            int: 3,
            float: 1.5,
            str: "x",
            bytes: b"x",
            datetime: FIXED_NOW,
            AwareDatetime: FIXED_NOW,
            date: FIXED_NOW.date(),
            Decimal: Decimal("1.25"),
        }
        if tp in simple:
            return simple[tp]
    raise TypeError(f"no fixed value for {tp!r} ({owner}.{field})")


def _sample(model: type[BaseModel], **given: Any) -> Any:
    data = {
        name: given[name] if name in given else _value(info.annotation, model.__name__, name)
        for name, info in model.model_fields.items()
    }
    return model.model_validate(data)


def evaluation_state(
    plant_id: PlantId,
    *,
    local_date: date | None = None,
    plant_revision: int = 1,
    care_state_revision: int = 1,
) -> EvaluationState:
    """A valid EvaluationState with fixed filler values and the given identity stamps."""
    state: EvaluationState = _sample(
        EvaluationState,
        plant_id=plant_id,
        local_date=local_date or FIXED_NOW.date(),
        plant_revision=plant_revision,
        care_state_revision=care_state_revision,
        pot_size=PotSize.medium,
    )
    return state


def decision_result(
    state: EvaluationState,
    *,
    action: DecisionAction = DecisionAction.water,
    due_in_days: int = 0,
    urgency: Urgency = Urgency.routine,
    reason: str = "The soil check says it is time.",
    confidence: float = 0.8,
    review_in_days: int = 3,
    ai_call_id: int = 1,
    served_model: str = "claude-sonnet-5-5",
) -> DecisionProposal:
    """What DecisionAdvisor.advise returns for an in-range answer, echoing the state's stamps."""
    return DecisionProposal(
        kind="proposal",
        plant_id=state.plant_id,
        local_date=state.local_date,
        plant_revision=state.plant_revision,
        care_state_revision=state.care_state_revision,
        action=action,
        due_in_days=due_in_days,
        urgency=urgency,
        amount_ml=None,
        technique_hint=None,
        reason=reason,
        confidence=confidence,
        review_in_days=review_in_days,
        extra_tasks=(),
        status_suggestion=None,
        question=None,
        clamped_fields=(),
        served_model=served_model,
        fallback_served=False,
        ai_call_id=AiCallId(ai_call_id),
    )


# --- route outputs the suites script ------------------------------------------------------------
def identify_output(*confidences: float, names: Sequence[str] | None = None) -> IdentifyOutput:
    names = names or [f"Genus{i} species{i}" for i in range(len(confidences))]
    candidates = tuple(
        IdentifyCandidateOut(
            scientific_name=n,
            genus=n.split()[0],
            common_name=None,
            confidence=c,
            features_seen=("leaf shape",),
            look_alikes=(),
        )
        for n, c in zip(names, confidences, strict=True)
    )
    return IdentifyOutput(
        identifiable=bool(candidates),
        candidates=candidates,
        health_observations=(),
        visible_problems=False,
        pot_estimate=PotSize.medium,
        view_types=(ViewType.whole_plant,),
        photo_advice=None,
    )


def diagnosis_content(issue: IssueKey = IssueKey.low_light) -> DiagnosisContent:
    return DiagnosisContent(
        summary="The leaves are pale and the stems stretch toward the window.",
        causes=(
            DiagnosisCause(issue=issue, label="Too little light", evidence="Stretched growth"),
        ),
        actions=(
            DiagnosisActionItem(
                action=DiagnosisAction.move, wording="Move it closer to the window."
            ),
        ),
        do_not=("Do not water more.",),
        issue_key=issue,
        pest_type=None,
        risks_noticed=(),
        suggested_status=None,
        follow_up=FollowUpSpec(
            due_in_days=7, observation=ObservationKind.better, what_to_look_for="New compact growth"
        ),
        staged_plan=None,
    )


def diagnose_output(
    issue: IssueKey = IssueKey.low_light, confidence: float = 0.7
) -> DiagnoseOutput:
    return DiagnoseOutput(content=diagnosis_content(issue), confidence=confidence)


def staged_plan() -> StagedPlan:
    return StagedPlan(
        stages=(
            PlanStage(
                day_offset=0, action=DiagnosisAction.withhold_water, wording="Let the soil dry out."
            ),
            PlanStage(
                day_offset=7,
                action=DiagnosisAction.observe,
                wording="Check the new growth.",
                observation=ObservationKind.better,
            ),
        ),
        standing_instructions="Keep it bright and dry between waterings.",
    )


def rescue_output() -> RescueOutput:
    return RescueOutput(summary="Two stages: dry out, then observe.", plan=staged_plan())


def second_opinion_output(holds: bool = True) -> SecondOpinionOutput:
    cause = DiagnosisCause(
        issue=IssueKey.overwatering_or_root_rot, label="Wet roots", evidence="Soft stem"
    )
    return SecondOpinionOutput(
        opinion=SecondOpinion(
            diagnosis_holds=holds,
            revised_cause=None if holds else cause,
            revised_plan=None,
            notes="Same view.",
        )
    )


def compare_output(
    outcome: ComparisonOutcome = ComparisonOutcome.better,
    *,
    earlier_view: ViewType = ViewType.whole_plant,
    later_view: ViewType = ViewType.whole_plant,
) -> CompareOutput:
    inconclusive = outcome is ComparisonOutcome.inconclusive
    return CompareOutput(
        outcome=outcome,
        evidence="Visible evidence.",
        inconclusive_reason="views_differ" if inconclusive else None,
        retake_hint="Take it from the same distance." if inconclusive else None,
        earlier_view=earlier_view,
        later_view=later_view,
    )


def decision_output(
    *,
    action: DecisionAction = DecisionAction.water,
    due_in_days: int = 0,
    reason: str = "The soil check says it is time.",
    confidence: float = 0.8,
    review_in_days: int = 3,
    amount_ml: int | None = None,
    extra_tasks: tuple[ExtraTaskOut, ...] = (),
    question: str | None = None,
) -> DecisionOutput:
    return DecisionOutput(
        action=action,
        due_in_days=due_in_days,
        urgency=Urgency.routine,
        amount_ml=amount_ml,
        technique_hint=None,
        reason=reason,
        confidence=confidence,
        review_in_days=review_in_days,
        extra_tasks=extra_tasks,
        status_suggestion=None,
        question=question,
    )


def species_output(
    *,
    light_class: LightClass = LightClass.bright_indirect,
    sun_tolerance: SunTolerance = SunTolerance.low,
    watering_sensitivity: WateringSensitivity = WateringSensitivity.average,
    recognised: bool = True,
) -> SpeciesProfileOutput:
    return SpeciesProfileOutput(
        recognised=recognised,
        scientific_name="Monstera deliciosa",
        common_name="Swiss cheese plant",
        light_class=light_class,
        sun_tolerance=sun_tolerance,
        watering_sensitivity=watering_sensitivity,
        growing_interval_days=8,
        rest_interval_days=14,
        watering_method="Water when the top 2 cm are dry.",
        amount_guidance="300 ml for a medium pot.",
        water_quality_sensitive=False,
        water_quality_note=None,
        humidity_need=HumidityNeed.medium,
        misting_helps=False,
        min_temperature_c=10.0,
        max_temperature_c=30.0,
        frost_tender=True,
        feeding_months=(4, 5, 6, 7, 8, 9),
        feeding_interval_days=30,
        repot_interval_months=24,
        dormancy_months=(),
        dormancy_signs=None,
        pests=(PestType.spider_mites,),
        toxicity=Toxicity(
            cats=ToxicityLevel.toxic,
            dogs=ToxicityLevel.toxic,
            children=ToxicityLevel.mild,
            note=None,
        ),
        crown_rot_prone=False,
        common_problems=(),
        recovery_signs=("New leaves",),
    )


def summarise_output(
    *suggestions: SuggestedUpdate, summary: str = "A short summary."
) -> SummariseOutput:
    return SummariseOutput(summary=summary, suggestions=suggestions)


def pot_fact_suggestion(size: PotSize = PotSize.large) -> SuggestedUpdate:
    from plantnurse.domain.ai import PlantFactPayload

    return SuggestedUpdate(
        kind=SuggestionKind.plant_fact,
        plant_fact=PlantFactPayload(pot_size=size),
        care_entry=None,
        symptom=None,
        status=None,
    )


__all__ = [
    "FIXED_NOW",
    "compare_output",
    "decision_output",
    "decision_result",
    "diagnose_output",
    "diagnosis_content",
    "evaluation_state",
    "generic_species_profile",
    "identify_output",
    "pot_fact_suggestion",
    "rescue_output",
    "second_opinion_output",
    "species_output",
    "species_profile",
    "staged_plan",
    "summarise_output",
    "weather_hours",
]

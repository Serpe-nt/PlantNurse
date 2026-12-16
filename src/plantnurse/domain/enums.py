"""Enums (domain.md section 2). All StrEnum with snake_case values except RouterStage (IntEnum).

Declared with the functional API where the value is the member name; classes where it is not or
where the members are ordered. plantnurse.config.DEFAULTS is keyed by these string values.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import IntEnum, StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from plantnurse.container import JobOutcome as JobOutcome


def __getattr__(name: str) -> Any:
    # JobOutcome is T01's, defined in plantnurse.container. That module reaches the table models,
    # which import this one, so the re-export is resolved on first use instead of at import.
    if name == "JobOutcome":
        from plantnurse.container import JobOutcome

        return JobOutcome
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


class _Ordered(StrEnum):
    """Members compare by declaration order (least to most severe)."""

    def _rank(self) -> int:
        return list(type(self)).index(self)

    def __lt__(self, other: Any) -> bool:
        return self._rank() < other._rank() if type(other) is type(self) else NotImplemented

    def __le__(self, other: Any) -> bool:
        return self._rank() <= other._rank() if type(other) is type(self) else NotImplemented

    def __gt__(self, other: Any) -> bool:
        return self._rank() > other._rank() if type(other) is type(self) else NotImplemented

    def __ge__(self, other: Any) -> bool:
        return self._rank() >= other._rank() if type(other) is type(self) else NotImplemented


class PlantStatus(_Ordered):
    healthy = "healthy"
    stressed = "stressed"
    critical = "critical"


class ToxicityLevel(_Ordered):
    """Ordered by caution; unknown is treated as toxic when shown."""

    non_toxic = "non_toxic"
    mild = "mild"
    toxic = "toxic"
    unknown = "unknown"


class Wall(StrEnum):
    """A (+y), B (+x), C (-y), D (-x) of the room frame."""

    A = "A"
    B = "B"
    C = "C"
    D = "D"


class PhotoSize(StrEnum):
    original = "original"
    px2576 = "2576"
    px1568 = "1568"
    thumbnail = "thumbnail"


class RouterStage(IntEnum):
    reply_mapped = 1
    active_plant = 2
    lexical = 3
    pick = 4
    model = 5
    general = 6


ActorKind = StrEnum("ActorKind", "admin helper none system")
Role = StrEnum("Role", "admin helper")
Language = StrEnum("Language", "en uk")  # i18n.md section 1
LightBand = StrEnum("LightBand", "too_dark low good very_bright")
ScorchTrigger = StrEnum("ScorchTrigger", "move spring_rise")
LightClass = StrEnum("LightClass", "low_light medium bright_indirect some_direct_sun full_sun")
BestSpotOutcome = StrEnum(
    "BestSpotOutcome",
    "not_available fine hold_in_place move compare_only brightest_already no_adequate_spot",
)
SunTolerance = StrEnum("SunTolerance", "none low medium high")
WateringSensitivity = StrEnum("WateringSensitivity", "moisture_loving average drought_tolerant")
HumidityNeed = StrEnum("HumidityNeed", "low medium high")
ProfileLevel = StrEnum("ProfileLevel", "genus species")
ProfileSource = StrEnum("ProfileSource", "generated seed generic")
GrowthSeason = StrEnum("GrowthSeason", "growing rest")
GrowingMedium = StrEnum("GrowingMedium", "soil bark clay_pebbles_reservoir water_culture unknown")
CheckKind = StrEnum("CheckKind", "top_2cm finger_depth whole_pot bark_weight reservoir")
WateringMethod = StrEnum(
    "WateringMethod", "soak_and_drain bottom measured_small bark_soak reservoir_refill water_change"
)
ReadingLevel = StrEnum(
    "ReadingLevel",
    "dry still_moist moist wet dry_through moist_below light_silvery heavy_or_green empty low fine",
)
ReadingMeaning = StrEnum("ReadingMeaning", "ready not_ready veto")
DecisionAction = StrEnum("DecisionAction", "water check_first skip alert")
DecisionSource = StrEnum("DecisionSource", "ai fallback failure_default")
Urgency = StrEnum("Urgency", "routine soon urgent")
TaskKind = StrEnum(
    "TaskKind",
    "water check refill reservoir_check water_change flush rotate clean_leaves feed mist humidity_care pest_check repot_check follow_up rescue_checkpoint pest_treatment pest_inspection isolate set_traps photo_request intake_question risk_fix seasonal_advice",
)
TaskOrigin = StrEnum(
    "TaskOrigin",
    "decision ready_reading recurrence calibration first_check diagnosis_follow_up rescue_checkpoint risk_fix pest_protocol seasonal_advice photo_request intake_question",
)
TaskState = StrEnum("TaskState", "open snoozed done cancelled superseded")
ResolvedVia = StrEnum("ResolvedVia", "task care bulk system")
ClaimState = StrEnum("ClaimState", "active expired_unconfirmed released")
TaskResponse = StrEnum(
    "TaskResponse",
    "watered reading done nothing_found found_something observed photo_sent not_now answered acknowledged",
)
EvidenceKind = StrEnum("EvidenceKind", "reading care rain decision estimate status symptom guard")
ReviewTrend = StrEnum("ReviewTrend", "improving stable declining unclear")
ReportTrend = StrEnum("ReportTrend", "recovering stable declining")
FeedAdvice = StrEnum("FeedAdvice", "full half held")
EstimateFlag = StrEnum(
    "EstimateFlag",
    "unreviewed_profile generic_profile unknown_species height_default no_cycle_yet estimator_date light_unavailable",
)
AttentionReason = StrEnum("AttentionReason", "critical stressed overdue urgent_alert risk")
ObservationKind = StrEnum("ObservationKind", "same better worse new_growth symptom_gone")
PositiveSign = StrEnum("PositiveSign", "growth photo_better")
CareKind = StrEnum(
    "CareKind",
    "water feed mist rotate clean_leaves repot pest_check pest_treatment refill water_change flush humidity_care isolate set_traps",
)
CareOrigin = StrEnum("CareOrigin", "app task bulk intake")
FeedStrength = StrEnum("FeedStrength", "full half")
CheckResult = StrEnum("CheckResult", "nothing_found found_something")
VoidReason = StrEnum("VoidReason", "undo admin_void")
EnvironmentKind = StrEnum("EnvironmentKind", "rain")
SymptomKind = StrEnum(
    "SymptomKind",
    "yellowing brown_tips drooping soft_stem leaf_drop spots pests stretched_growth other",
)
IssueKey = StrEnum(
    "IssueKey",
    "overwatering_or_root_rot underwatering low_light scorch pests nutrient_deficiency cold_damage low_humidity transplant_shock root_bound other unknown",
)
PestType = StrEnum("PestType", "spider_mites mealybug scale thrips aphids fungus_gnats other")
DiagnosisAction = StrEnum(
    "DiagnosisAction",
    "water withhold_water feed feed_half_strength repot move isolate prune treat_pests improve_drainage adjust_humidity observe",
)
StandingRiskKind = StrEnum(
    "StandingRiskKind",
    "no_drainage pot_too_large too_dark scorch_risk radiator cold_draught species_unknown chronically_wet dries_too_fast new_to_home outgrown_pot",
)
RiskCloseReason = StrEnum("RiskCloseReason", "resolved dismissed condition_gone")
ProtocolKind = StrEnum("ProtocolKind", "pest pest_watch recovery")
ProtocolState = StrEnum("ProtocolState", "active completed cancelled")
RescueState = StrEnum("RescueState", "not_requested requested received unavailable")
PestPhase = StrEnum("PestPhase", "rounds traps inspections")
HealthLogKind = StrEnum("HealthLogKind", "status_change plan second_opinion weekly_review")
PlanKind = StrEnum("PlanKind", "staged rescue second_opinion")
StatusSource = StrEnum("StatusSource", "admin diagnosis rescue review suggestion")
ComparisonOutcome = StrEnum("ComparisonOutcome", "better same worse inconclusive")
SecondOpinionReason = StrEnum("SecondOpinionReason", "stalled_recovery admin_request")
NudgeKind = StrEnum(
    "NudgeKind",
    "care_message evening_reminder urgent_alert quiet_week_note claim_question admin_notice",
)
NudgeSwitch = StrEnum("NudgeSwitch", "care_messages urgent_alerts always_on")
NudgeState = StrEnum("NudgeState", "planned released cancelled")
DeliveryState = StrEnum("DeliveryState", "pending sent uncertain failed skipped")
DeliveryReason = StrEnum(
    "DeliveryReason", "not_member switch_off cut_off nothing_open blocked chat_not_found rejected"
)
UrgentAlertKind = StrEnum("UrgentAlertKind", "frost heat gust overdue_trouble pests_nearby")
AdminNoticeKind = StrEnum("AdminNoticeKind", "spend_threshold no_recipient system_problem")
GlazingPreset = StrEnum("GlazingPreset", "single double low_e_double triple unglazed")
WallReflectance = StrEnum("WallReflectance", "light medium dark")
RoomKind = StrEnum("RoomKind", "indoor outdoor")
Railing = StrEnum("Railing", "none solid glass open")
HeightPreset = StrEnum("HeightPreset", "floor table sill shelf exact")
HeightSource = StrEnum("HeightSource", "entered preset default")
SpotDistance = StrEnum("SpotDistance", "sill under_1m between_1_2m between_2_3m over_3m")
SpotSide = StrEnum("SpotSide", "left centre right")
PotSize = StrEnum("PotSize", "small medium large extra_large unknown")
PotMaterial = StrEnum("PotMaterial", "plastic terracotta glazed_ceramic other unknown")
Drainage = StrEnum("Drainage", "yes no unknown")
LazyFact = StrEnum("LazyFact", "spot height pot medium last_watering new_to_home")
FactState = StrEnum("FactState", "asked answered unknown skipped")
LastWateringBand = StrEnum("LastWateringBand", "today few_days about_week longer unknown")
PhotoSource = StrEnum("PhotoSource", "identification diagnosis timeline photo_request chat")
ViewType = StrEnum("ViewType", "whole_plant close_up detail unknown")
Compass8 = StrEnum("Compass8", "n ne e se s sw w nw")
RoomSizePreset = StrEnum("RoomSizePreset", "small medium large")
WindowSizePreset = StrEnum("WindowSizePreset", "small medium large balcony_door")
ObstructionPreset = StrEnum("ObstructionPreset", "open_sky partly_blocked heavily_blocked")
Route = StrEnum(
    "Route",
    "identify species_profile diagnose rescue_plan daily_decision chat general_chat guard_check router summarise photo_compare weekly_review translate",
)
Effort = StrEnum("Effort", "low medium high")
CachePolicy = StrEnum("CachePolicy", "none system_5m system_1h_tail_1h")
ChatRole = StrEnum("ChatRole", "user assistant system")
SuggestionKind = StrEnum("SuggestionKind", "plant_fact care_entry symptom status")
SuggestionState = StrEnum("SuggestionState", "pending accepted dismissed")
RenderKind = StrEnum("RenderKind", "plant_card room_map sun_chart health_timeline")
ArtKind = StrEnum(
    "ArtKind", "species_illustration interface_illustration card_backdrop avatar splash"
)
ArtState = StrEnum("ArtState", "pending approved rejected failed")
EvalState = StrEnum("EvalState", "pending done failed")
HeatmapState = StrEnum("HeatmapState", "queued running complete failed")
HeatmapSpotKind = StrEnum("HeatmapSpotKind", "sill wall_band plant")
UnavailableReason = StrEnum(
    "UnavailableReason",
    "no_location no_placement not_computed computing service_unavailable outdoor",
)
WeatherCondition = StrEnum("WeatherCondition", "clear partly_cloudy overcast")

__all__ = [
    "CHORE_KINDS",
    "NUDGE_SWITCH",
    "ActorKind",
    "AdminNoticeKind",
    "ArtKind",
    "ArtState",
    "AttentionReason",
    "BestSpotOutcome",
    "CachePolicy",
    "CareKind",
    "CareOrigin",
    "ChatRole",
    "CheckKind",
    "CheckResult",
    "ClaimState",
    "ComparisonOutcome",
    "Compass8",
    "DecisionAction",
    "DecisionSource",
    "DeliveryReason",
    "DeliveryState",
    "DiagnosisAction",
    "Drainage",
    "Effort",
    "EnvironmentKind",
    "EstimateFlag",
    "EvalState",
    "EvidenceKind",
    "FactState",
    "FeedAdvice",
    "FeedStrength",
    "GlazingPreset",
    "GrowingMedium",
    "GrowthSeason",
    "HealthLogKind",
    "HeatmapSpotKind",
    "HeatmapState",
    "HeightPreset",
    "HeightSource",
    "HumidityNeed",
    "IssueKey",
    "JobOutcome",
    "LastWateringBand",
    "LazyFact",
    "LightBand",
    "LightClass",
    "NudgeKind",
    "NudgeState",
    "NudgeSwitch",
    "ObservationKind",
    "ObstructionPreset",
    "PestPhase",
    "PestType",
    "PhotoSize",
    "PhotoSource",
    "PlanKind",
    "PlantStatus",
    "PositiveSign",
    "PotMaterial",
    "PotSize",
    "ProfileLevel",
    "ProfileSource",
    "ProtocolKind",
    "ProtocolState",
    "Railing",
    "ReadingLevel",
    "ReadingMeaning",
    "RenderKind",
    "ReportTrend",
    "RescueState",
    "ResolvedVia",
    "ReviewTrend",
    "RiskCloseReason",
    "Role",
    "RoomKind",
    "RoomSizePreset",
    "Route",
    "RouterStage",
    "ScorchTrigger",
    "SecondOpinionReason",
    "SpotDistance",
    "SpotSide",
    "StandingRiskKind",
    "StatusSource",
    "SuggestionKind",
    "SuggestionState",
    "SunTolerance",
    "SymptomKind",
    "TaskKind",
    "TaskOrigin",
    "TaskResponse",
    "TaskState",
    "ToxicityLevel",
    "UnavailableReason",
    "Urgency",
    "UrgentAlertKind",
    "ViewType",
    "VoidReason",
    "Wall",
    "WallReflectance",
    "WateringMethod",
    "WateringSensitivity",
    "WeatherCondition",
    "WindowSizePreset",
]

NUDGE_SWITCH: Mapping[NudgeKind, NudgeSwitch] = MappingProxyType(
    {
        NudgeKind.care_message: NudgeSwitch.care_messages,
        NudgeKind.evening_reminder: NudgeSwitch.care_messages,
        NudgeKind.urgent_alert: NudgeSwitch.urgent_alerts,
        NudgeKind.quiet_week_note: NudgeSwitch.care_messages,
        NudgeKind.claim_question: NudgeSwitch.care_messages,
        NudgeKind.admin_notice: NudgeSwitch.always_on,
    }
)

# The kinds a decision may suggest as an extra task (ExtraTask.kind must be one of them).
CHORE_KINDS: frozenset[TaskKind] = frozenset(
    {
        TaskKind.rotate,
        TaskKind.clean_leaves,
        TaskKind.feed,
        TaskKind.mist,
        TaskKind.humidity_care,
        TaskKind.pest_check,
        TaskKind.repot_check,
    }
)
# How often a plant's chore of one kind comes: the member's answer after it lapsed (care-rules.md 7.11).
ChoreCadence = StrEnum("ChoreCadence", "normal half stopped")

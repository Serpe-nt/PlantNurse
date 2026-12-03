"""Engine constants (engine.md, care-rules.md). One line of note per value.

"starting value" marks a number the owner has not set; the interface labels what depends on it as an
estimate. Numbers that live in `plantnurse.config.DEFAULTS` (windows of 12 and 24 hours, the
calibration count, the concurrency, the collapse window) are read from there, never repeated here.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from types import MappingProxyType

from plantnurse.domain.enums import LightBand, PlantStatus, WateringSensitivity

PACKAGE = "engine"  # the package_state namespace and the table owner

# -- estimator (engine.md section 7) ---------------------------------------------------------------

BASE_INTERVAL_DAYS: Mapping[WateringSensitivity, tuple[float, float]] = MappingProxyType(
    {  # (growing months, rest months) in days; starting value
        WateringSensitivity.moisture_loving: (5.0, 8.0),
        WateringSensitivity.average: (8.0, 12.0),
        WateringSensitivity.drought_tolerant: (14.0, 28.0),
    }
)
LIGHT_FACTOR: Mapping[LightBand, float] = MappingProxyType(
    {  # starting value: darker light dries the pot more slowly
        LightBand.too_dark: 1.3,
        LightBand.low: 1.15,
        LightBand.good: 1.0,
        LightBand.very_bright: 0.85,
    }
)
POT_SMALL_CM = 12.0  # a pot narrower than this dries faster; starting value
POT_LARGE_CM = 25.0  # a pot wider than this dries slower; starting value
POT_SMALL_FACTOR = 0.8  # starting value
POT_LARGE_FACTOR = 1.2  # starting value
TERRACOTTA_FACTOR = 0.85  # terracotta breathes; starting value
NO_DRAINAGE_FACTOR = 1.2  # water stays in a pot without a hole; starting value
HEATING_FACTOR = 0.85  # indoor air is dry in the heating season; starting value
RADIATOR_FACTOR = 0.85  # extra, near a radiator in the heating season; starting value
OUTDOOR_GROWING_FACTOR = 0.7  # wind and sun dry an outdoor pot in a growing month; starting value
WATER_CULTURE_INTERVAL_DAYS = 7.0  # a water change every 7 days; starting value
LEARNED_FACTOR_MIN = 0.5  # the learned factor never goes below this
LEARNED_FACTOR_MAX = 2.0  # ... or above this
LEARNED_CYCLES = 5  # the last five cycles that have an observation
OVERDUE_NOT_READY_EXTRA_DAYS = 1.0  # a not-ready answer after the estimate counts one day more
NOT_READY_NEXT_CHECK = (
    0.3,
    1,
)  # (share of the interval, minimum days) after not ready; starting value
VETO_NEXT_CHECK = (
    0.5,
    2,
)  # (share of the interval, minimum days) after a wet reading; starting value
FACTOR_UNKNOWN = 1.0  # a fact nobody entered moves nothing

# -- guards (care-rules.md section 4) --------------------------------------------------------------

REVIEW_CAP_DAYS: Mapping[PlantStatus, int] = MappingProxyType(
    {PlantStatus.stressed: 3, PlantStatus.critical: 1}  # review at most this far out
)
STATUS_TREND_MAX_AGE = timedelta(days=14)  # an older weekly review reads as "unclear"
RAIN_WINDOW = timedelta(hours=24)  # an inferred rain event postpones watering for this long
EVIDENCE_LEVEL_WORDS: Mapping[str, str] = MappingProxyType(
    {  # how a reading level reads in evidence lines
        "dry_through": "dry through",
        "moist_below": "moist below",
        "still_moist": "still moist",
        "light_silvery": "light and silvery",
        "heavy_or_green": "heavy or green",
    }
)

# -- clamping a decision (engine.md section 3 rule 4) ------------------------------------------------

DUE_DAYS = (0, 60)  # days until due
REVIEW_DAYS = (1, 14)  # days until the next review, before the status cap
REASON_MAX = 140  # characters of the displayed reason
QUESTION_MAX = 200  # characters of the question
EXTRA_TASKS_MAX = 3  # extra care tasks kept
AMOUNT_RANGE_SHARE = (0.5, 1.5)  # amount within these multiples of the technique's range
CONFIDENCE_RANGE = (0.0, 1.0)
FALLBACK_REVIEW_DAYS = 7  # review of a fallback decision with no estimate to aim at; starting value
FAILURE_REVIEW_DAYS = 1  # a failure default is tried again tomorrow

# -- jobs ---------------------------------------------------------------------------------------------

JOB_EVALUATE = "engine.evaluate"
JOB_REEVALUATE = "engine.reevaluate"
JOB_FOREGROUND_BUDGET_S = (
    20.0  # a job still running after this lets the tick loop go on; starting value
)
JOB_ORDER_WAIT = timedelta(minutes=30)  # how long a job waits for the job it runs after
JOB_MAX_ATTEMPTS = 2  # a run interrupted by a restart is retried once
REEVAL_KEY_PREFIX = "reeval:"  # package_state key per plant (engine.md section 3 rule 8)
CLAMP_KEY_PREFIX = "clamps:"  # package_state key per month
STARTED_KEY_PREFIX = "started:"  # package_state key per local date: the morning evaluation began
COMPLETED_KEY_PREFIX = (
    "completed:"  # package_state key per local date: evaluation_completed was written
)

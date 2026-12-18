"""Every threshold and interval of the care package, one note each (care-advisor.md section 10).

A value marked "starting value" is not from the owner's defaults; what depends on it is labelled an estimate
in the interface. Shared numbers (upgrade and stall periods, frost margins) come from `DEFAULTS`.
"""

from __future__ import annotations

from datetime import timedelta

from plantnurse.config import DEFAULTS
from plantnurse.domain.enums import PestType, StandingRiskKind, WateringSensitivity

# -- standing risks (section 2.1) ----------------------------------------------------------------
POT_TOO_LARGE_RATIO = 2.0  # starting value: pot diameter above this multiple of the canopy width
POT_TOO_LARGE_MARGIN_CM = 10.0  # starting value: and at least this much wider than the canopy
COLD_DRAUGHT_RADIUS_M = 1.0  # starting value: an airing window this close counts
COLD_DRAUGHT_MAX_C = 0.0  # starting value: forecast minimum at or below this opens it
COLD_DRAUGHT_HORIZON_H = 36  # starting value: hours of forecast read
DRIES_FAST_FRACTION = 0.6  # starting value: a ready reading before this share of the interval
DRIES_FAST_CYCLES = 3  # starting value: cycles looked at
DRIES_FAST_NEEDED = 2  # starting value: qualifying cycles among them
CHRONICALLY_WET_CYCLES = 2  # starting value: consecutive cycles with a wet reading at the due day
NEW_TO_HOME_DAYS = 14  # owner default: how long a plant counts as new
DIAGNOSIS_DISMISSAL_HOLD_DAYS = (
    90  # owner decision 2026-12-13: a dismissed diagnosis-noticed risk stays closed this long
)
DISMISSAL_REASON_MAX = 200  # domain.md section 6: risk dismissal reason limit
PLAN_TEXT_MAX = (
    200  # care-advisor.md section 1: no advisor text is longer; model plan wording is cut to it
)
OUTGROWN_POT_RATIO = (
    3.0  # owner choice 2026-12-13: plant height above this multiple of the pot diameter
)

# -- room patterns (section 2.3) -----------------------------------------------------------------
PATTERN_WINDOW_DAYS = 14  # starting value: signs this recent count (today and the 13 days before)
PATTERN_MIN_PLANTS = 2  # starting value: plants with a sign in one room that make a pattern
PATTERN_CAUSES = ("radiator", "cold_draught", "too_dark", "scorch_risk")  # tie order of the cause

# -- light advice (section 5) --------------------------------------------------------------------
CURRENT_SPOT_RADIUS_M = 0.5  # starting value: a candidate this close to the plant is its own spot
STEP_RATIO = 2.0  # starting value: a spot brighter than this multiple of the current one is stepped
STEP_DAYS = 7  # starting value: days at the halfway spot
MAX_SPOTS = 3  # starting value: spots returned
SCORCH_LOOKAHEAD_MONTHS = 3  # starting value: months of spring-scorch warning
SEASONAL_LEAD_DAYS = 21  # starting value: advisory this long before the month changes
SPOT_BANDS_M = (0.75, 1.25)  # starting values: right by, about a metre back, then metres back
SPOT_SIDE_M = 0.3  # starting value: beyond the window edge before "to its left or right"
HEIGHT_WORDS = (
    (0.3, "floor"),
    (0.8, "table"),
    (1.2, "shelf"),
)  # the words are catalog keys spot.height_*

# -- recovery (section 6) ------------------------------------------------------------------------
HOLD_IN_PLACE_DAYS = 14  # starting value: keep the plant where it is for the episode start
CHECKPOINT_DAYS = (7, 14)  # starting value: staged checkpoints
PHOTO_EVERY_DAYS_CRITICAL = 7  # owner choice 2026-12-13: progress photo every 7 days while critical
PHOTO_EVERY_DAYS_STRESSED = 14  # owner choice 2026-12-13: and every 14 days while stressed
RISK_PHOTO_EVERY_DAYS = (
    30  # owner choice 2026-12-13: monthly photo of a healthy plant with a leaf-visible risk
)
RISK_PHOTO_KINDS = (  # owner choice 2026-12-13: risks whose effect shows on the leaves
    StandingRiskKind.too_dark,
    StandingRiskKind.scorch_risk,
    StandingRiskKind.radiator,
    StandingRiskKind.cold_draught,
    StandingRiskKind.chronically_wet,
    StandingRiskKind.dries_too_fast,
)
RESCUE_ATTEMPTS = 3  # starting value: rescue-plan attempts per episode
SECOND_OPINION_ATTEMPTS = (
    3  # starting value: stall second-opinion calls per episode when none succeeds
)
UPGRADE_CLEAN = DEFAULTS.upgrade_clean_period  # owner default: days without a new symptom
STALL_AFTER = DEFAULTS.stall_after  # owner default: no positive sign for this long
STALL_AFTER_DARK = (
    DEFAULTS.stall_after_dark
)  # owner default: the same, when it ends in a dark month
REPOT_KEEP_ISSUES = ("pests", "root_bound")  # issue keys that allow a repot step

# -- pests (section 7) ---------------------------------------------------------------------------
NEIGHBOUR_RADIUS_M = 1.0  # owner default
SHELF_RADIUS_M = 2.0  # owner default: both plants on a shelf preset in one room
NEIGHBOUR_LOOKBACK = timedelta(days=14)  # owner default: placements this recent count
CLEAN_INSPECTION_DAYS = (7, 21)  # owner default: clean inspections after the last round
PEST_WATCH_DAYS = (7, 14)  # owner default: inspections of a plant new to the home
# rounds, lower and upper days apart (starting values from PLAN section 18; "other" is T34's own)
PEST_SERIES: dict[PestType, tuple[int, int, int]] = {
    PestType.spider_mites: (3, 5, 7),
    PestType.mealybug: (4, 7, 10),
    PestType.scale: (4, 7, 10),
    PestType.thrips: (4, 5, 7),
    PestType.aphids: (3, 5, 7),
    PestType.fungus_gnats: (0, 0, 0),
    PestType.other: (3, 7, 10),
}

# -- technique and check wording (sections 3, 4) ------------------------------------------------
AMOUNT_FRACTION = (0.15, 0.25)  # starting value: share of the pot volume for soak and drain
NO_DRAINAGE_FRACTION = 0.10  # starting value: share of the pot volume without a drainage hole
WATERING_FACTOR = {  # starting value: multiplies the shares above by the plant's watering sensitivity
    WateringSensitivity.moisture_loving: 1.2,
    WateringSensitivity.average: 1.0,
    WateringSensitivity.drought_tolerant: 0.8,
}
LEARNED_FASTER = 1.15  # starting value: amount factor per dries_too_fast risk since the last repot
LEARNED_WETTER = 0.85  # starting value: amount factor per chronically_wet risk since the last repot
LEARNED_RANGE = (0.5, 1.5)  # starting value: the learned factor is clamped to this
AMOUNT_STEP_ML = 50  # starting value: amounts round half up to this
UNKNOWN_POT_CM = 15.0  # starting value: nominal diameter when the pot size is unknown
HINT_SHALLOW_CM = 12.0  # starting value: below this a finger will do
HINT_DEEP_CM = 25.0  # starting value: above this lift the pot

# -- report and housekeeping (sections 8, 9) -----------------------------------------------------
WEATHER_ALERT_EPISODE_STALE = timedelta(
    hours=36
)  # starting value: the forecast window; an older episode record is not continued
WEATHER_ALERT_KEEP = timedelta(days=14)  # starting value: weather_alert markers older than this go
REPORT_HOUR = (6, 30)  # owner default: the monthly job runs at this local time on the 1st

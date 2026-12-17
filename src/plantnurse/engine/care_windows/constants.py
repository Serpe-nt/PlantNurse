"""Care-window constants (care-rules.md sections 6, 7, 9.4, 10).

"starting value" marks a number the owner has not set; the interface labels what depends on it as an
estimate. Numbers that live in `plantnurse.config.DEFAULTS` (chore windows, calibration counts, snooze
allowances) are read from there, never repeated here.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import time
from types import MappingProxyType

from plantnurse.domain.enums import TaskKind

PACKAGE = "engine"  # the package_state namespace (the table owner); every key here starts with STATE_PREFIX
CANCEL_ARCHIVED = (
    "archived"  # cancel_reason of an occurrence an archive cancelled (services.md section 7)
)
STATE_PREFIX = "cw:"  # keeps this sub-package's keys apart from T30's (reeval:, clamps:, ...)

# -- windows (care-rules.md section 6): (days early, days late) around the due day ------------------------

DROUGHT_LATE_MIN_DAYS = 3  # row 4: late by the larger of this many days ...
DROUGHT_LATE_SHARE = 0.2  # ... or this share of the estimated interval, rounded half up
AVERAGE_WINDOW = (-1, 1)  # row 5
MOISTURE_WINDOW = (-1, 0)  # row 6: one day early, never late
RESERVOIR_WINDOW = (-1, 1)  # row 7
ONE_DAY_LATE_WINDOW = (0, 1)  # row 2 (follow-ups, rescue checkpoints, pest-protocol items)
TROUBLE_WINDOW = (0, 0)  # row 3 and row 1: the due day only
CALIBRATION_WINDOW = (0, 1)  # row 8; starting value
FIRST_CHECK_WINDOW = (0, 1)  # row 9; starting value
MIST_WINDOWS: Mapping[TaskKind, tuple[int, int]] = MappingProxyType(
    {  # row 12; starting values
        TaskKind.mist: (-3, 3),
        TaskKind.humidity_care: (-3, 3),
        TaskKind.risk_fix: (0, 6),
        TaskKind.seasonal_advice: (0, 6),
        TaskKind.photo_request: (0, 6),
    }
)

# -- occurrences from decisions and readings (care-rules.md sections 7.3, 10) -----------------------------

FIRST_CHECK_DELAY_DAYS = 1  # a new plant's first check is due the day after it was created
TROUBLE_NEXT_CHECK_CAP_DAYS = 4  # a plant in trouble is asked again after at most this many days
CALIBRATION_SHARE = (
    0.6  # the extra check of a calibrating cycle: this share of the interval; starting value
)
CALIBRATION_MIN_DAYS = 1  # ... and never on the watering day itself; starting value

# -- chore recurrence (care-rules.md section 10) -----------------------------------------------------------

CHORE_INTERVAL_DAYS: Mapping[TaskKind, int] = MappingProxyType(
    {  # starting values
        TaskKind.rotate: 14,
        TaskKind.clean_leaves: 30,
        TaskKind.feed: 14,
        TaskKind.mist: 7,
        TaskKind.humidity_care: 7,
        TaskKind.pest_check: 30,
        TaskKind.repot_check: 365,
        TaskKind.water_change: 7,  # water culture only
        TaskKind.flush: 30,  # clay pebbles with a reservoir only
    }
)
SPRING_MARKER_PREFIX = (
    "spring:"  # package_state key per year ("spring:<year>"): the wake-up round has run
)
SPRING_WINDOW_DAYS = (
    14  # the round runs only this many days after the growing start; starting value
)
SPRING_REPOT_HORIZON_DAYS = (
    180  # an open repot_check due within this many days is brought to the wake-up day
)
INTAKE_QUESTIONS_PER_DAY = (
    2  # at most this many intake questions due on one day across the household; starting value
)
INTAKE_PER_MESSAGE = (
    2  # intake questions one care message carries at most, earliest due first; starting value (7.4)
)
INTAKE_ASK_GAP_DAYS = (
    14  # a new intake question for a plant comes at most this often; starting value
)

# -- lapse and chore cadence (care-rules.md section 7 rule 11) ---------------------------------------------

LAPSE_AFTER_ROUNDS = 3  # ignored care messages after which an item lapses; starting value
RISK_FIX_LAPSE_DAYS = 30  # a lapsed risk fix comes back this many days later; starting value
LAPSE_LOOKBACK_DAYS = 90  # released care messages older than this are not counted (bounds the read)
CADENCE_HALF_FACTOR = 2  # "half as often" multiplies a chore's interval by this
CADENCE_PREFIX = (
    "cadence:"  # package_state "cadence:<plant>:<kind>": "half" or "stopped" (normal: no key)
)
CADENCE_ASKED_PREFIX = (
    "cadence_asked:"  # "<plant>:<kind>": the cadence question was carried or answered
)
CADENCE_CHOSEN_PREFIX = "cadence_chosen:"  # "<plant>:<kind>": a member answered the question (any set_chore_cadence): final
CADENCE_PENDING_PREFIX = (
    "cadence_pending:"  # "<plant>:<kind>": {"since": date}, waits for a care message
)

CADENCE_QUESTIONS_PER_MESSAGE = (
    2  # waiting cadence questions one care message carries, oldest first
)
LAPSE_SINCE_KEY = (
    "lapse_since"  # package_state {"local_date": ...}: care messages before it never count
)
CADENCE_RESUME_PREFIX = (
    "cadence_resume:"  # "<plant>:<kind>": counter that makes each resume's key unique
)

# -- jobs ---------------------------------------------------------------------------------------------------

JOB_FIRST_CHORES = "engine.first_chores"  # engine.md section 5
JOB_FIRST_CHORES_AT = time(5, 45)  # engine.md section 5

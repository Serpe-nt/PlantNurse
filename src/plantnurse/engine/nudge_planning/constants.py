"""Constants of nudge planning (nudges.md sections 1, 2, 7 and 9; care-rules.md section 7).

One line of note each. Numbers are never repeated here: reminder gap, escalation delay, the 48 hours
before an admin notice, the quiet-week days, the soil-walk threshold, the alert window and the retry
delay all come from `plantnurse.config.DEFAULTS`; times of day come from the household settings. No
starting value is invented by this package.
"""

from __future__ import annotations

from plantnurse.domain.enums import NudgeKind, PlantStatus, TaskKind

PACKAGE = "engine"  # the package_state namespace shared with the rest of the engine

JOB_PLAN = "engine.plan"  # Daily(evaluation_time), after engine.evaluate
JOB_RELEASE = "engine.release"  # EveryTick: release due nudges, hand deliveries to the sink
JOB_EVENING = "engine.evening_reminder"  # Daily(evening_reminder_time)
JOB_EXPIRE_CLAIMS = "engine.expire_claims"  # EveryTick: Tasks.expire_claims
JOB_ESCALATE = "engine.escalate"  # Daily(care_round_time), after engine.plan
JOB_QUIET_WEEK = "engine.quiet_week"  # Daily(care_round_time), after engine.plan

NO_RECIPIENT_STATE_KEY = "no_recipient_since"  # {"since": <UTC ISO> | null}, nudges.md section 7.6

CARE_ROUND_IN_QUIET = (
    "care_round_in_quiet_hours"  # the warning logged when the stored time is replaced
)

# Kinds held to the routine cut-off (nudges.md section 1 rule 1).
CUT_OFF_KINDS = frozenset(
    {NudgeKind.care_message, NudgeKind.evening_reminder, NudgeKind.quiet_week_note}
)
# Routine kinds never go out inside quiet hours.
ROUTINE_KINDS = CUT_OFF_KINDS | {NudgeKind.claim_question}

# A stressed or critical plant's items of these kinds form the "trouble" section (nudges.md 3 rule 2).
TROUBLE_KINDS = frozenset(
    {
        TaskKind.water,
        TaskKind.refill,
        TaskKind.check,
        TaskKind.follow_up,
        TaskKind.rescue_checkpoint,
    }
)
TROUBLE_STATUSES = frozenset({PlantStatus.stressed, PlantStatus.critical})
# Per-plant cap (nudges.md 3 rule 11), rank 2: the watering and checking kinds and the pest protocol's items.
CAP_FIRST_KINDS = frozenset(
    {
        TaskKind.water,
        TaskKind.refill,
        TaskKind.check,
        TaskKind.reservoir_check,
        TaskKind.follow_up,
        TaskKind.rescue_checkpoint,
        TaskKind.isolate,
        TaskKind.pest_treatment,
        TaskKind.pest_inspection,
        TaskKind.set_traps,
    }
)
# Per-plant cap, rank 5: what only rides along comes last, whether or not it is due.
CAP_LAST_KINDS = frozenset(
    {TaskKind.photo_request, TaskKind.risk_fix, TaskKind.intake_question, TaskKind.seasonal_advice}
)
# Items that ride along or are a monthly offer: left open for two days they raise no urgent alert (7.5).
NO_ESCALATION_KINDS = frozenset(
    {TaskKind.photo_request, TaskKind.risk_fix, TaskKind.intake_question, TaskKind.seasonal_advice}
)


def care_message_key(day: object) -> str:
    return f"care_message:{day}"  # one per household-local date


def evening_reminder_key(day: object) -> str:
    return f"evening_reminder:{day}"


def quiet_week_key(day: object, member_id: int) -> str:
    return f"quiet_week_note:{day}:{member_id}"


def claim_question_key(occurrence_id: int, claimed_at_utc: str) -> str:
    return f"claim_question:{occurrence_id}:{claimed_at_utc}"


def overdue_trouble_key(occurrence_id: int) -> str:
    return f"overdue_trouble:{occurrence_id}"  # once per occurrence (UrgentAlerts key format)


def no_recipient_key(occurrence_id: int, since_utc: str) -> str:
    return f"no_recipient:{occurrence_id}:{since_utc}"

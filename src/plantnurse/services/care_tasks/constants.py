"""Numbers and tables of the care and tasks services. One line of reason each; starting values unless stated."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from plantnurse.domain.enums import (
    CareKind,
    CareOrigin,
    CheckKind,
    LastWateringBand,
    ReadingLevel,
    ReadingMeaning,
    TaskKind,
    TaskState,
)

# -- care entries ---------------------------------------------------------------------------------
INTAKE_BAND_DAYS: Mapping[LastWateringBand, int] = MappingProxyType(
    {  # days before now for the midpoint of each "last watered" band (services.md Care rule 2)
        LastWateringBand.today: 0,
        LastWateringBand.few_days: 3,
        LastWateringBand.about_week: 7,
        LastWateringBand.longer: 14,
    }
)
WATERING_KINDS = (CareKind.water, CareKind.refill, CareKind.water_change)  # may start a care cycle
CYCLE_ORIGINS = (CareOrigin.app, CareOrigin.task, CareOrigin.bulk)  # an intake watering never does
TASK_FOR_CARE: Mapping[CareKind, TaskKind] = MappingProxyType(
    {  # the task kind logged care reconciles (care-rules.md section 9.2); repot has no task
        CareKind.water: TaskKind.water,
        CareKind.refill: TaskKind.refill,
        CareKind.water_change: TaskKind.water_change,
        CareKind.flush: TaskKind.flush,
        CareKind.rotate: TaskKind.rotate,
        CareKind.clean_leaves: TaskKind.clean_leaves,
        CareKind.feed: TaskKind.feed,
        CareKind.mist: TaskKind.mist,
        CareKind.humidity_care: TaskKind.humidity_care,
        CareKind.isolate: TaskKind.isolate,
        CareKind.set_traps: TaskKind.set_traps,
        CareKind.pest_check: TaskKind.pest_check,
        CareKind.pest_treatment: TaskKind.pest_treatment,
    }
)
CARE_OF_DONE_TASK: Mapping[TaskKind, CareKind] = MappingProxyType(
    {  # the care entry a "done" completion writes (care-rules.md section 8)
        TaskKind.water_change: CareKind.water_change,
        TaskKind.flush: CareKind.flush,
        TaskKind.rotate: CareKind.rotate,
        TaskKind.clean_leaves: CareKind.clean_leaves,
        TaskKind.mist: CareKind.mist,
        TaskKind.humidity_care: CareKind.humidity_care,
        TaskKind.isolate: CareKind.isolate,
        TaskKind.set_traps: CareKind.set_traps,
        TaskKind.pest_treatment: CareKind.pest_treatment,
        TaskKind.feed: CareKind.feed,
    }
)

# -- readings -------------------------------------------------------------------------------------
SOIL_CHECK_KINDS = (CheckKind.top_2cm, CheckKind.finger_depth, CheckKind.whole_pot)
CHECK_LEVELS: Mapping[CheckKind, tuple[tuple[ReadingLevel, ReadingMeaning], ...]] = (
    MappingProxyType(  # care-rules.md section 1: levels in button order with their meaning
        {
            CheckKind.top_2cm: (
                (ReadingLevel.dry, ReadingMeaning.ready),
                (ReadingLevel.still_moist, ReadingMeaning.not_ready),
                (ReadingLevel.wet, ReadingMeaning.veto),
            ),
            CheckKind.finger_depth: (
                (ReadingLevel.dry, ReadingMeaning.ready),
                (ReadingLevel.moist, ReadingMeaning.not_ready),
                (ReadingLevel.wet, ReadingMeaning.veto),
            ),
            CheckKind.whole_pot: (
                (ReadingLevel.dry_through, ReadingMeaning.ready),
                (ReadingLevel.moist_below, ReadingMeaning.not_ready),
                (ReadingLevel.wet, ReadingMeaning.veto),
            ),
            CheckKind.bark_weight: (
                (ReadingLevel.light_silvery, ReadingMeaning.ready),
                (ReadingLevel.heavy_or_green, ReadingMeaning.not_ready),
                (ReadingLevel.wet, ReadingMeaning.veto),
            ),
            CheckKind.reservoir: (
                (ReadingLevel.empty, ReadingMeaning.ready),
                (ReadingLevel.low, ReadingMeaning.ready),
                (ReadingLevel.fine, ReadingMeaning.veto),
            ),
        }
    )
)
METER_MIN = 1  # a 1-10 moisture meter (starting value)
METER_MAX = 10
METER_DRY_UP_TO = 3  # 1-3 is the first (dry) level
METER_MIDDLE_UP_TO = 7  # 4-7 the second level; 8-10 the third (wet)

# -- tasks ----------------------------------------------------------------------------------------
OPEN_STATES = (TaskState.open, TaskState.snoozed)  # an occurrence still to do
CLAIMABLE_KINDS = (TaskKind.water, TaskKind.refill)  # only waterings can be claimed
ROUND_KINDS = (
    TaskKind.pest_treatment,
)  # each open occurrence is its own round: one entry covers one round, never every open round
READY_KEY_PREFIX = "ready:"  # idempotency key of the watering a ready reading opens
CANCEL_ARCHIVED = (
    "archived"  # cancel_reason when a plant is archived (services.md Inventory rule 7)
)
OBSERVED_KEY = (
    "observed"  # occurrence payload key holding the ObservationKind of an observed completion
)
PRE_SNOOZE_KEY = (
    "pre_snooze"  # occurrence payload key holding the window from before the first snooze
)
CANCEL_UNDONE = "undone"  # cancel_reason when an undo cancels what a record created
OP_COMPLETE = "Tasks.complete"  # operations.method of a completion
OP_COMPLETE_BULK = "Tasks.complete_bulk"  # operations.method of a bulk completion
BULK_SEEN_REVISION = -1  # bulk re-checks every watering as if the revision had moved

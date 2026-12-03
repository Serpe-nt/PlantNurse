"""The guard table of care-rules.md section 4 as pure functions.

Guards limit advice, never records. Nothing here reads a clock or a database: the caller passes the
instant and the plant's facts."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from plantnurse.config import DEFAULTS
from plantnurse.domain.enums import (
    CheckKind,
    DecisionAction,
    FeedAdvice,
    GrowingMedium,
    IssueKey,
    PlantStatus,
    ReadingMeaning,
    WateringSensitivity,
)
from plantnurse.domain.services import CareEntry, Diagnosis, Reading
from plantnurse.engine.constants import REVIEW_CAP_DAYS

TROUBLE_STATUSES = (PlantStatus.stressed, PlantStatus.critical)

# stable guard names stored on a decision (engine.md GuardOverride)
G_TWELVE_HOURS = "twelve_hours"
G_WET_VETO = "wet_veto"
G_CHECK_FIRST = "check_first_trouble"
G_LATEST_NOT_READY = "latest_not_ready"
G_NOT_READY_RECENT = "not_ready_recent"
G_RAIN = "rain"
G_REVIEW_CAP = "review_cap"


def check_kind_for(
    medium: GrowingMedium, sensitivity: WateringSensitivity | None
) -> CheckKind | None:
    """care-rules.md section 1: the depth that matters; None for water culture (never checked)."""
    if medium is GrowingMedium.water_culture:
        return None
    if medium is GrowingMedium.bark:
        return CheckKind.bark_weight
    if medium is GrowingMedium.clay_pebbles_reservoir:
        return CheckKind.reservoir
    if sensitivity is WateringSensitivity.moisture_loving:
        return CheckKind.top_2cm
    if sensitivity is WateringSensitivity.drought_tolerant:
        return CheckKind.whole_pot
    return CheckKind.finger_depth  # average and the unknown class


def medium_noun(medium: GrowingMedium) -> str:
    return {GrowingMedium.bark: "Bark", GrowingMedium.clay_pebbles_reservoir: "Reservoir"}.get(
        medium, "Soil"
    )


@dataclass(frozen=True)
class WaterVerdict:
    """Whether "water" may be advised, and if not, the guard that says so."""

    action: DecisionAction  # water, check_first or skip
    guard: str | None  # the guard that stopped water; None when water is allowed
    reason: str | None  # display-ready, without the evidence line
    blocker: Reading | None  # the reading that stands in the way, when one does
    watering_blocks: CareEntry | None = None  # the watering inside the last 12 hours


@dataclass(frozen=True)
class WaterInputs:
    now: datetime
    medium: GrowingMedium
    status: PlantStatus
    start: CareEntry | None  # the cycle-starting watering; None: no cycle yet
    readings: Sequence[Reading]  # non-voided readings of the current cycle, oldest first
    completed_cycles: int
    recently_upgraded: bool
    rain_blocks: bool  # an exposed outdoor pot with inferred rain in the last 24 hours


def water_verdict(i: WaterInputs) -> WaterVerdict:
    """care-rules.md section 4, rules 1-5 and 9, applied in the order of the rule list."""
    refill = i.medium is GrowingMedium.clay_pebbles_reservoir
    word = "refill" if refill else "watering"
    if i.start is not None and i.now - i.start.happened_at < DEFAULTS.no_water_after_watering:
        return WaterVerdict(
            DecisionAction.skip,
            G_TWELVE_HOURS,
            f"The last {word} was less than 12 hours ago.",
            None,
            i.start,
        )
    if i.medium is GrowingMedium.water_culture:
        return WaterVerdict(DecisionAction.water, None, None, None)  # no reading guards
    vetoes = [
        r
        for r in i.readings
        if r.meaning is ReadingMeaning.veto and i.now - r.happened_at <= DEFAULTS.veto_window
    ]
    if vetoes:
        why = (
            "The reservoir was reported fine"
            if refill
            else f"{medium_noun(i.medium)} was reported wet"
        )
        return WaterVerdict(
            DecisionAction.skip,
            G_WET_VETO,
            f"{why} in the last 24 hours: no {word} yet.",
            vetoes[-1],
        )
    current = i.readings[-1] if i.readings else None
    trouble = (
        i.status in TROUBLE_STATUSES
        or i.start is None
        or i.completed_cycles < DEFAULTS.calibration_cycles
        or i.recently_upgraded
    )
    if trouble:
        if current is None:
            return WaterVerdict(
                DecisionAction.check_first,
                G_CHECK_FIRST,
                f"Check before any {word}: no check yet.",
                None,
            )
        fresh = i.now - current.happened_at <= DEFAULTS.ready_reading_fresh
        if not fresh:
            return WaterVerdict(
                DecisionAction.check_first,
                G_CHECK_FIRST,
                f"Check before any {word}: the last check is more than a day old.",
                current,
            )
        if current.meaning is not ReadingMeaning.ready:
            return WaterVerdict(
                DecisionAction.skip, G_LATEST_NOT_READY, "The latest check says not ready.", current
            )
    else:
        recent = [
            r
            for r in i.readings
            if r.meaning is ReadingMeaning.not_ready
            and i.now - r.happened_at <= DEFAULTS.ready_reading_fresh
        ]
        if recent:
            return WaterVerdict(
                DecisionAction.skip,
                G_NOT_READY_RECENT,
                "A check in the last 24 hours said not ready.",
                recent[-1],
            )
    if i.rain_blocks:
        return WaterVerdict(
            DecisionAction.check_first,
            G_RAIN,
            "It rained in the last 24 hours: check before watering.",
            None,
        )
    return WaterVerdict(DecisionAction.water, None, None, None)


@dataclass(frozen=True)
class FeedVerdict:
    advice: FeedAdvice
    reason: str | None  # why it is held; None when not held


def feed_verdict(
    *,
    medium: GrowingMedium,
    status: PlantStatus,
    dormant: bool,
    diagnosis: Diagnosis | None,
) -> FeedVerdict:
    """care-rules.md section 4 rule 8."""
    restricted = status in TROUBLE_STATUSES or dormant
    if not restricted:
        return FeedVerdict(FeedAdvice.full, None)
    if medium is GrowingMedium.clay_pebbles_reservoir:
        return FeedVerdict(FeedAdvice.half, None)  # the dilute nutrients with every refill
    if diagnosis is not None:
        content = diagnosis.content
        rotten = any(c.issue is IssueKey.overwatering_or_root_rot for c in content.causes)
        if content.nutrient_deficiency and content.roots_sound is not False and not rotten:
            return FeedVerdict(FeedAdvice.half, None)
    reason = "Dormant: no feeding." if dormant else "No feeding while the plant is in trouble."
    return FeedVerdict(FeedAdvice.held, reason)


def review_cap(status: PlantStatus) -> int | None:
    """Review at most this many days out (rule 7); None for a healthy plant."""
    return REVIEW_CAP_DAYS.get(status)

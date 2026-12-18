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
    Language,
    PlantStatus,
    ReadingMeaning,
    WateringSensitivity,
)
from plantnurse.domain.services import CareEntry, Diagnosis, Reading
from plantnurse.engine.constants import REVIEW_CAP_DAYS
from plantnurse.engine.guards.copy import COPY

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


def medium_key(medium: GrowingMedium) -> str:
    """The catalog name of the medium's noun: soil, bark or reservoir."""
    return {GrowingMedium.bark: "bark", GrowingMedium.clay_pebbles_reservoir: "reservoir"}.get(
        medium, "soil"
    )


def medium_noun(medium: GrowingMedium, lang: Language = Language.en) -> str:
    return COPY.t(lang, f"noun.{medium_key(medium)}")


@dataclass(frozen=True)
class WaterVerdict:
    """Whether "water" may be advised, and if not, the guard that says so."""

    action: DecisionAction  # water, check_first or skip
    guard: str | None  # the guard that stopped water; None when water is allowed
    key: str | None  # the catalog key of the reason; None when water is allowed
    blocker: Reading | None  # the reading that stands in the way, when one does
    watering_blocks: CareEntry | None = None  # the watering inside the last 12 hours

    def text(self, lang: Language = Language.en) -> str | None:
        """The reason, display-ready, without the evidence line."""
        return COPY.t(lang, self.key) if self.key is not None else None

    @property
    def reason(self) -> str | None:
        """The English reason: what a stored decision keeps (i18n.md rule 3.8)."""
        return self.text()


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
    word = "refill" if refill else "watering"  # a catalog key part, not a text
    if i.start is not None and i.now - i.start.happened_at < DEFAULTS.no_water_after_watering:
        return WaterVerdict(
            DecisionAction.skip,
            G_TWELVE_HOURS,
            f"verdict.twelve_hours.{word}",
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
        return WaterVerdict(
            DecisionAction.skip,
            G_WET_VETO,
            f"verdict.wet_veto.{medium_key(i.medium)}",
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
                f"verdict.check_first.none.{word}",
                None,
            )
        fresh = i.now - current.happened_at <= DEFAULTS.ready_reading_fresh
        if not fresh:
            return WaterVerdict(
                DecisionAction.check_first,
                G_CHECK_FIRST,
                f"verdict.check_first.stale.{word}",
                current,
            )
        if current.meaning is not ReadingMeaning.ready:
            return WaterVerdict(
                DecisionAction.skip,
                G_LATEST_NOT_READY,
                f"verdict.latest_not_ready.{word}",
                current,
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
                f"verdict.not_ready_recent.{word}",
                recent[-1],
            )
    if i.rain_blocks:
        return WaterVerdict(
            DecisionAction.check_first,
            G_RAIN,
            f"verdict.rain.{word}",
            None,
        )
    return WaterVerdict(DecisionAction.water, None, None, None)


@dataclass(frozen=True)
class FeedVerdict:
    advice: FeedAdvice
    key: str | None  # the catalog key of why it is held; None when not held

    def text(self, lang: Language = Language.en) -> str | None:
        return COPY.t(lang, self.key) if self.key is not None else None


def feed_verdict(
    *,
    medium: GrowingMedium,
    status: PlantStatus,
    dormant: bool,
    diagnosis: Diagnosis | None,
    dark: bool = False,
) -> FeedVerdict:
    """care-rules.md section 4 rule 8, and section 7 rule 7: no feeding in the dark months."""
    restricted = status in TROUBLE_STATUSES or dormant
    if not restricted:
        # a reservoir plant gets its nutrients with a refill (rule 8 (b)), so the dark months change nothing
        if dark and medium is not GrowingMedium.clay_pebbles_reservoir:
            return FeedVerdict(FeedAdvice.held, "feed.dark")
        return FeedVerdict(FeedAdvice.full, None)
    if diagnosis is not None:  # rule 8 (a) applies to every medium, reservoirs included
        content = diagnosis.content
        rotten = any(c.issue is IssueKey.overwatering_or_root_rot for c in content.causes)
        if content.nutrient_deficiency and content.roots_sound is not False and not rotten:
            return FeedVerdict(FeedAdvice.half, None)
    if medium is GrowingMedium.clay_pebbles_reservoir:
        return FeedVerdict(
            FeedAdvice.held, "feed.reservoir"
        )  # rule 8 (b): with a refill only, no chore
    return FeedVerdict(FeedAdvice.held, "feed.dormant" if dormant else "feed.trouble")


def review_cap(status: PlantStatus) -> int | None:
    """Review at most this many days out (rule 7); None for a healthy plant."""
    return REVIEW_CAP_DAYS.get(status)

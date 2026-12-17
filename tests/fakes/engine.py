"""In-memory fakes of the engine protocols (engine.md): Engine, CareGuard, DecisionStore, JobRunner.

FakeEngine implements Engine and CareGuard on the shared FakeStore of tests.fakes.services and wires
itself in as store.guard and store.engine, so FakeCare and FakeTasks consult it. It enforces the guard
table, the seven cases, can_complete's three outcomes, the window table and the snooze limits of
care-rules.md with plantnurse.config.DEFAULTS. It estimates intervals with the engine.md base table;
light, weather and AI are not modelled.

Test controls: engine.sensitivity_override[plant_id] (the watering class when no species profile
gives one), engine.profiles (a ProfileBook; load_household puts the canonical profiles there),
engine.nudges and engine.advisor (optional; alerts, risks and techniques feed advice and attention),
engine.decisions (FakeDecisionStore), store.calls / store.fail_next / store.set_unavailable("Engine").
"""

from __future__ import annotations

import calendar
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any, Protocol

from plantnurse.clock import local_date
from plantnurse.config import DEFAULTS
from plantnurse.container import (
    Daily,
    EveryTick,
    Interval,
    JobFn,
    JobOutcome,
    JobRegistry,
    Monthly,
    Schedule,
    SettingRef,
    WakeFn,
    Weekly,
)
from plantnurse.domain import events as ev
from plantnurse.domain.actor import SYSTEM, Actor, member_actor
from plantnurse.domain.ai import SeasonalInterval, SpeciesProfile, Toxicity
from plantnurse.domain.canonical import content_hash
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import (
    AdviceAlert,
    AttentionItem,
    CareWindow,
    CycleEstimate,
    Decision,
    EstimatorOutput,
    EvaluationState,
    GuardedAdvice,
    Hold,
    LightSummary,
    PlantUpcoming,
    ReadingSummary,
    Upcoming,
    UpcomingDay,
    WateringSummary,
)
from plantnurse.domain.enums import (
    CHORE_KINDS,
    AttentionReason,
    CareKind,
    CareOrigin,
    CheckKind,
    ChoreCadence,
    Compass8,
    DecisionAction,
    DecisionSource,
    DeliveryReason,
    DeliveryState,
    EstimateFlag,
    EvidenceKind,
    FeedAdvice,
    GrowingMedium,
    GrowthSeason,
    HealthLogKind,
    HeightSource,
    HumidityNeed,
    IssueKey,
    Language,
    LightClass,
    NudgeKind,
    NudgeState,
    ObstructionPreset,
    PlantStatus,
    PotMaterial,
    ProfileLevel,
    ProfileSource,
    Railing,
    ReadingLevel,
    ReadingMeaning,
    ReviewTrend,
    StatusSource,
    SunTolerance,
    TaskKind,
    TaskOrigin,
    ToxicityLevel,
    UnavailableReason,
    Urgency,
    WateringSensitivity,
    WindowSizePreset,
)
from plantnurse.domain.errors import NotFound, PermissionDenied, ValidationFailed
from plantnurse.domain.ids import (
    CareEntryId,
    DecisionId,
    MemberId,
    OccurrenceId,
    PlantId,
    ReadingId,
    RoomId,
    SpeciesKey,
)
from plantnurse.domain.light_weather import fallback_dark_months
from plantnurse.domain.nudges import NudgeStore
from plantnurse.domain.presets import POT_DIAMETER_CM
from plantnurse.domain.services import (
    AdviceChanged,
    AlreadyResolved,
    CareEntry,
    CompletionCheck,
    Evidence,
    Fine,
    NewOccurrence,
    NewPlant,
    Occurrence,
    Reading,
)
from tests.fakes.lang import mark
from tests.fakes.services import (
    OPEN_STATES,
    PEST_PROTOCOL_KINDS,
    FakeServices,
    FakeStore,
    logged,
    meaning_of,
    round_half_up,
)

BASE_INTERVALS: dict[WateringSensitivity, tuple[float, float]] = {  # (growing, rest) days
    WateringSensitivity.moisture_loving: (5.0, 8.0),
    WateringSensitivity.average: (8.0, 12.0),
    WateringSensitivity.drought_tolerant: (14.0, 28.0),
}
WATER_CULTURE_DAYS = 7.0
CHORE_KINDS_ROW11 = {
    TaskKind.rotate: "rotate",
    TaskKind.clean_leaves: "clean_leaves",
    TaskKind.feed: "feed",
    TaskKind.pest_check: "pest_check",
    TaskKind.repot_check: "repot_check",
    TaskKind.intake_question: "intake_question",
}
ROW12_WINDOWS: dict[TaskKind, tuple[int, int]] = {  # starting values
    TaskKind.mist: (-3, 3),
    TaskKind.humidity_care: (-3, 3),
    TaskKind.risk_fix: (0, 6),
    TaskKind.seasonal_advice: (0, 6),
    TaskKind.photo_request: (0, 6),
}
NO_SNOOZE_KINDS = (
    TaskKind.follow_up,
    TaskKind.rescue_checkpoint,
    *PEST_PROTOCOL_KINDS,
    TaskKind.check,
    TaskKind.reservoir_check,
    TaskKind.photo_request,
    TaskKind.intake_question,
)
WATERING_KINDS = (TaskKind.water, TaskKind.refill)


def local_instant(zone: tzinfo, day: date, at: time) -> datetime:
    """A local wall time as UTC: a skipped time runs at the next valid minute, a repeated one at
    its first occurrence."""
    naive = datetime.combine(day, at)
    instant = naive.replace(tzinfo=zone, fold=0).astimezone(UTC)
    if instant.astimezone(zone).replace(tzinfo=None) == naive:
        return instant
    probe = instant - timedelta(hours=3)
    while probe.astimezone(zone).replace(tzinfo=None) < naive:
        probe += timedelta(minutes=1)
    return probe


class ProfileBook:
    """A minimal species profile store: put, get, generic_profile (the fake engine's class source)."""

    def __init__(self) -> None:
        self._profiles: dict[SpeciesKey, SpeciesProfile] = {}

    def put(self, profile: SpeciesProfile) -> None:
        self._profiles[profile.species_key] = profile

    async def get(self, species_key: SpeciesKey) -> SpeciesProfile | None:
        return self._profiles.get(species_key)

    def generic_profile(self) -> SpeciesProfile:
        return GENERIC_PROFILE


GENERIC_PROFILE = SpeciesProfile(
    species_key=SpeciesKey("generic plant"),
    profile_id=None,
    version=0,
    level=ProfileLevel.genus,
    source=ProfileSource.generic,
    reviewed=False,
    flags=(),
    scientific_name=None,
    common_name=None,
    light_class=LightClass.medium,
    sun_tolerance=SunTolerance.low,
    watering_sensitivity=WateringSensitivity.average,
    base_intervals=(
        SeasonalInterval(season=GrowthSeason.growing, days=8),
        SeasonalInterval(season=GrowthSeason.rest, days=12),
    ),
    watering_method="soak_and_drain",
    amount_guidance="",
    water_quality_sensitive=False,
    water_quality_note=None,
    humidity_need=HumidityNeed.medium,
    misting_helps=False,
    min_temperature_c=10.0,
    max_temperature_c=30.0,
    frost_tender=True,
    feeding_months=(4, 5, 6, 7, 8, 9),
    feeding_interval_days=14,
    repot_interval_months=24,
    dormancy_months=(),
    dormancy_signs=None,
    pests=(),
    toxicity=Toxicity(
        cats=ToxicityLevel.unknown,
        dogs=ToxicityLevel.unknown,
        children=ToxicityLevel.unknown,
        note=None,
    ),
    crown_rot_prone=False,
    common_problems=(),
    recovery_signs=(),
    created_at=None,
)


class SpeciesLookup(Protocol):
    async def get(self, species_key: SpeciesKey) -> SpeciesProfile | None: ...


def check_kind_for(
    medium: GrowingMedium, sensitivity: WateringSensitivity | None
) -> CheckKind | None:
    """care-rules.md section 1: the check kind for a medium and class (None: water culture)."""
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
    return CheckKind.finger_depth


def care_days(
    items: Sequence[Occurrence],
    preferred_days: Sequence[int],
    from_date: date,
    days: int,
    *,
    drought_waterings: frozenset[OccurrenceId] = frozenset(),
    healthy_plants: frozenset[PlantId] | None = None,
    zone: tzinfo | None = None,
) -> tuple[date, ...]:
    """care-rules.md section 7.1: the care days in from_date .. from_date + days - 1.

    A day is a care day when an open item has reached its latest day (or is overdue; a snoozed item
    counts from its snoozed_until), or it is a preferred weekday and a watering, check or reservoir
    item is inside its window; a preferred day never pulls a drought-tolerant watering before its
    due day (drought_waterings names them). Risk photos, risk fixes and intake questions never make a
    care day. An item of healthy_plants has a start day (the later of its latest day and its local
    creation day) and the two days after it; past those, all such stale items together make a care
    day every third day from the earliest start among them (+5, +8, ...)."""
    out = []
    for offset in range(days):
        day = from_date + timedelta(days=offset)
        stale: list[date] = []
        hit = False
        for o in items:
            if o.state not in OPEN_STATES:
                continue
            rides_along = o.kind in (
                TaskKind.risk_fix,
                TaskKind.intake_question,
                TaskKind.seasonal_advice,
            ) or (
                o.kind is TaskKind.photo_request and (o.source_ref or "").startswith("risk_photo:")
            )
            reached = day >= o.latest_on and (o.snoozed_until is None or day >= o.snoozed_until)
            if reached and not rides_along:
                if healthy_plants is None or o.plant_id not in healthy_plants:
                    hit = True
                else:
                    start = max(o.latest_on, o.snoozed_until or o.latest_on)
                    if zone is not None:
                        start = max(start, local_date(o.created_at, zone))
                    if (day - start).days <= 2:
                        hit = True
                    else:
                        stale.append(start)
            if (
                day.isoweekday() in preferred_days
                and o.kind
                in (TaskKind.water, TaskKind.refill, TaskKind.check, TaskKind.reservoir_check)
                and o.includes(day)
                and not (o.id in drought_waterings and day < o.due_on)
            ):
                hit = True
        if hit or (stale and ((day - min(stale)).days - 2) % 3 == 0):
            out.append(day)
    return tuple(out)


# Days between two chores (care-rules.md section 10 starting values), for the cadence effects only.
CHORE_DAYS: dict[TaskKind, int] = {
    TaskKind.rotate: 14,
    TaskKind.clean_leaves: 30,
    TaskKind.feed: 14,
    TaskKind.mist: 7,
    TaskKind.humidity_care: 7,
    TaskKind.pest_check: 30,
    TaskKind.repot_check: 365,
}


def can_lapse(item: Occurrence) -> bool:
    """care-rules.md 7.11: a recurrence chore, the pest watch's inspection (a protocol pest check),
    an intake question, a risk fix, a risk photo or a seasonal advice item."""
    if item.kind in CHORE_DAYS:
        watch = (
            item.kind is TaskKind.pest_check
            and item.origin is TaskOrigin.pest_protocol
            and (item.source_ref or "").startswith("protocol:")
        )
        return item.origin is TaskOrigin.recurrence or watch
    if item.kind is TaskKind.photo_request:
        return (item.source_ref or "").startswith("risk_photo:")
    return item.kind in (TaskKind.intake_question, TaskKind.risk_fix, TaskKind.seasonal_advice)


def cap_intake(items: list[Occurrence]) -> list[Occurrence]:
    """At most two intake questions in one care message: earliest due first, then plant ID (7.4)."""
    keep = sorted(
        (o for o in items if o.kind is TaskKind.intake_question),
        key=lambda o: (o.due_on, o.plant_id, o.id),
    )[:2]
    return [o for o in items if o.kind is not TaskKind.intake_question or o in keep]


def plant_input_hash(store: FakeStore, plant_id: PlantId) -> str:
    """The fake's stand-in for the evaluation-state input hash: it changes when the plant's
    revision or care-state revision changes (engine.md section 2)."""
    plant = store.plant(plant_id)
    return content_hash(
        {
            "plant": plant_id,
            "revision": plant.revision,
            "care_state_revision": plant.care_state_revision,
            "medium": plant.medium,
        }
    )


class FakeDecisionStore:
    """Stored decisions. add(decision) stands in for the engine's write (arrange.store)."""

    def __init__(self, store: FakeStore) -> None:
        self.s = store
        self.rows: list[Decision] = []

    def add(self, decision: Decision) -> Decision:
        """Store a decision as the engine would: a fresh ID, the plant's current input hash, and
        any older decision of that plant and date superseded."""
        s = self.s
        now = s.now()
        for i, old in enumerate(self.rows):
            if (
                old.plant_id == decision.plant_id
                and old.local_date == decision.local_date
                and old.superseded_at is None
            ):
                self.rows[i] = old.model_copy(update={"superseded_at": now})
        plant = s.plant(decision.plant_id)
        stored = decision.model_copy(
            update={
                "id": DecisionId(s.next_id("decision")),
                "input_hash": plant_input_hash(s, decision.plant_id),
                "plant_revision": plant.revision,
                "care_state_revision": plant.care_state_revision,
            }
        )
        self.rows.append(stored)
        s.emit(
            ev.DecisionStoredEvent,
            decision_id=stored.id,
            plant_id=stored.plant_id,
            local_date=stored.local_date,
            action=stored.action,
            source=stored.source,
            due_on=stored.due_on,
        )
        return stored

    async def current(self, plant_id: PlantId, on: date) -> Decision | None:
        self.s.enter("DecisionStore.current")
        fresh = plant_input_hash(self.s, plant_id) if plant_id in self.s.plants else None
        cands = [
            d
            for d in self.rows
            if d.plant_id == plant_id
            and d.superseded_at is None
            and (d.local_date == on or (d.local_date < on < d.review_on and d.input_hash == fresh))
        ]
        return max(cands, key=lambda d: (d.local_date, d.id)) if cands else None

    async def history(self, plant_id: PlantId, *, limit: int = 20) -> tuple[Decision, ...]:
        self.s.enter("DecisionStore.history")
        rows = [d for d in self.rows if d.plant_id == plant_id]
        return tuple(sorted(rows, key=lambda d: (d.made_at, d.id), reverse=True)[:limit])

    async def for_date(self, on: date) -> tuple[Decision, ...]:
        self.s.enter("DecisionStore.for_date")
        rows = [d for d in self.rows if d.local_date == on and d.superseded_at is None]
        return tuple(sorted(rows, key=lambda d: d.id))

    async def all_covered(self, on: date) -> bool:
        self.s.enter("DecisionStore.all_covered")
        for p in self.s.active_plants():
            if await self.current(p.id, on) is not None:
                continue
            if any(
                d.plant_id == p.id
                and d.local_date == on
                and d.source is DecisionSource.failure_default
                for d in self.rows
            ):
                continue
            return False
        return True


@dataclass
class _Facts:
    plant: Any
    sensitivity: WateringSensitivity | None
    start: Any
    readings: list[Reading] = field(default_factory=list)
    cycles: int = 0


@logged("Engine")
class FakeEngine:
    """Engine and CareGuard in one object (see the module docstring)."""

    def __init__(
        self,
        store: FakeStore,
        *,
        profiles: ProfileBook | None = None,
        decisions: FakeDecisionStore | None = None,
        nudges: NudgeStore | None = None,
        advisor: CareAdvisor | None = None,
    ) -> None:
        self.s = store
        store.guard = self
        store.engine = self
        self.profiles = profiles if profiles is not None else ProfileBook()
        self.decisions = decisions if decisions is not None else FakeDecisionStore(store)
        self.nudges = nudges
        self.advisor = advisor
        self.sensitivity_override: dict[PlantId, WateringSensitivity | None] = {}
        self.cadences: dict[tuple[PlantId, TaskKind], ChoreCadence] = {}  # only non-normal ones
        self.cadence_chosen: set[tuple[PlantId, TaskKind]] = set()  # answered, Keep included
        self._chore_n = 0
        self.lapse_since: date | None = None  # the cut-over day of the lapse rule (set by planning)
        self.tasks: Any = (
            None  # the Tasks fake, set by FakeEngineArrange: the cadence effects need it
        )

    # -- helpers -----------------------------------------------------------------------------------

    def _active(self, plant_id: PlantId) -> Any:
        plant = self.s.plant(plant_id)
        if plant.archived_at is not None:
            raise NotFound("plant", plant_id)
        return self.s.placed(plant_id)

    async def class_of(self, plant_id: PlantId) -> WateringSensitivity | None:
        """The watering class (engine.md rule 12); None is the unknown class."""
        if plant_id in self.sensitivity_override:
            return self.sensitivity_override[plant_id]
        key = self.s.plant(plant_id).species_key
        profile = await self.profiles.get(key) if key is not None else None
        if profile is None or profile.source is ProfileSource.generic:
            return None  # the generic profile is the unknown class (engine.md rule 12)
        return profile.watering_sensitivity

    async def _facts(self, plant_id: PlantId, extra: Reading | None = None) -> _Facts:
        plant = self._active(plant_id)
        start, readings = self.s.cycle_readings(plant_id)
        if extra is not None and extra.id not in {r.id for r in readings}:
            readings = sorted([*readings, extra], key=lambda r: (r.happened_at, r.id))
        return _Facts(
            plant,
            await self.class_of(plant_id),
            start,
            readings,
            len(self.s.cycle_waterings(plant_id)),
        )

    def _when(self, at: datetime) -> str:
        zone = self.s.zone()
        local = at.astimezone(zone)
        if local.date() == self.s.today():
            return f"today at {local:%H:%M}"
        return f"on {local:%a} {local.day} {local:%b} at {local:%H:%M}"

    def _who(self, member_id: Any) -> str:
        return self.s.members[member_id].display_name if member_id in self.s.members else "someone"

    def _reading_evidence(self, r: Reading, medium: GrowingMedium) -> Evidence:
        noun = {
            GrowingMedium.bark: "Bark",
            GrowingMedium.clay_pebbles_reservoir: "Reservoir",
        }.get(medium, "Soil")
        word = r.level.value.replace("_", " ")
        return Evidence(
            kind=EvidenceKind.reading,
            summary=f"{noun} reported {word} {self._when(r.happened_at)} by {self._who(r.member_id)}",
            happened_at=r.happened_at,
            member_id=r.member_id,
            is_estimate=False,
            record_ref=f"reading:{r.id}",
        )

    # -- guarded advice ----------------------------------------------------------------------------

    async def _advice(self, plant_id: PlantId, extra: Reading | None = None) -> GuardedAdvice:
        s = self.s
        f = await self._facts(plant_id, extra)
        plant = f.plant
        now = s.now()
        today = s.today()
        completed = max(0, f.cycles - 1)
        improved = await self._last_improvement(plant_id)
        recently_upgraded = (
            improved is not None
            and sum(1 for w in s.cycle_waterings(plant_id) if w.happened_at > improved) < 2
        )
        trouble = (
            plant.status is not PlantStatus.healthy
            or f.start is None
            or completed < DEFAULTS.calibration_cycles
            or recently_upgraded
        )
        cur = f.readings[-1] if f.readings else None
        holds: list[Hold] = []
        evidence: list[Evidence] = []
        if cur is not None:
            evidence.append(self._reading_evidence(cur, plant.medium))
        if f.start is not None:
            evidence.append(
                Evidence(
                    kind=EvidenceKind.care,
                    summary=f"Watered {self._when(f.start.happened_at)} by {self._who(f.start.member_id)}",
                    happened_at=f.start.happened_at,
                    member_id=f.start.member_id,
                    is_estimate=False,
                    record_ref=f"care:{f.start.id}",
                )
            )
        decision = await self.decisions.current(plant_id, today)
        action = DecisionAction.water
        if decision is not None and decision.action is DecisionAction.alert:
            action = DecisionAction.alert
        elif plant.medium is GrowingMedium.water_culture:
            action = DecisionAction.water  # its watering is a water change on its interval
        else:
            vetoes = [
                r
                for r in f.readings
                if r.meaning is ReadingMeaning.veto and now - r.happened_at <= DEFAULTS.veto_window
            ]
            not_ready = [
                r
                for r in f.readings
                if r.meaning is ReadingMeaning.not_ready
                and now - r.happened_at <= DEFAULTS.ready_reading_fresh
            ]
            if f.start is not None and now - f.start.happened_at < DEFAULTS.no_water_after_watering:
                action = DecisionAction.skip
                holds.append(
                    Hold(
                        kind="water",
                        reason="Watered less than 12 hours ago.",
                        evidence=tuple(evidence),
                    )
                )
            elif vetoes:
                action = DecisionAction.skip
                holds.append(
                    Hold(
                        kind="water",
                        reason="Wet in the last 24 hours: no watering.",
                        evidence=(self._reading_evidence(vetoes[-1], plant.medium),),
                    )
                )
            elif trouble:
                if cur is None:
                    action = DecisionAction.check_first
                elif cur.meaning is not ReadingMeaning.ready:
                    action = DecisionAction.skip
                    holds.append(
                        Hold(
                            kind="water",
                            reason="The latest check says not ready.",
                            evidence=tuple(evidence),
                        )
                    )
                elif now - cur.happened_at > DEFAULTS.ready_reading_fresh:
                    action = DecisionAction.check_first
            elif not_ready:
                action = DecisionAction.skip
                holds.append(
                    Hold(
                        kind="water",
                        reason="Not ready in the last 24 hours.",
                        evidence=tuple(evidence),
                    )
                )
            if action is DecisionAction.water and plant.outdoor and plant.rain_exposed:
                rained = [
                    e
                    for e in s.env_events.values()
                    if e.plant_id == plant_id
                    and now - e.happened_at <= DEFAULTS.ready_reading_fresh
                ]
                if rained:
                    action = DecisionAction.check_first
                    holds.append(
                        Hold(kind="water", reason="Rain in the last 24 hours.", evidence=())
                    )
        est = await self.estimate(plant_id)
        feed, feed_hold = await self._feed(plant_id, plant, f)
        if feed_hold is not None:
            holds.append(feed_hold)
        flags = self._flags(plant, f, est)
        estimates: list[Evidence] = []
        if est.ready_on is not None:
            estimates.append(
                Evidence(
                    kind=EvidenceKind.estimate,
                    summary=f"probably ready {est.ready_on:%a} {est.ready_on.day} {est.ready_on:%b} (estimate)",
                    happened_at=None,
                    member_id=None,
                    is_estimate=True,
                    record_ref=None,
                )
            )
        alerts: list[AdviceAlert] = []
        technique: str | None = None
        amount_range: tuple[int, int] | None = None
        if self.nudges is not None:
            for n in await self.nudges.open_alerts(today, plant_id):
                alerts.append(
                    AdviceAlert(kind="urgent", summary=f"Urgent alert {n.idempotency_key}")
                )
        if self.advisor is not None:
            pest = await self.advisor.active_pest_protocol(plant_id)
            if pest is not None:
                alerts.append(AdviceAlert(kind="pest", summary=pest.text))
            tech = await self.advisor.technique_for(plant_id)
            technique = tech.text
            if tech.amount_min_ml is not None and tech.amount_max_ml is not None:
                amount_range = (tech.amount_min_ml, tech.amount_max_ml)
        return GuardedAdvice(
            plant_id=plant_id,
            computed_at=now,
            plant_revision=plant.revision,
            care_state_revision=plant.care_state_revision,
            action=action,
            next_on=today if action is DecisionAction.check_first else est.ready_on,
            amount_ml=decision.amount_ml if decision is not None else None,
            amount_range_ml=amount_range,
            technique=technique,
            check_kind=(
                check_kind_for(plant.medium, f.sensitivity)
                if action is DecisionAction.check_first
                else None
            ),
            feed=feed,
            holds=tuple(holds),
            evidence=tuple(evidence),
            estimates=tuple(estimates),
            estimate_flags=tuple(flags),
            alerts=tuple(alerts),
            decision_id=decision.id if decision is not None else None,
            decision_source=decision.source if decision is not None else None,
        )

    async def _last_improvement(self, plant_id: PlantId) -> datetime | None:
        rows = [
            h.happened_at
            for h in self.s.health_log
            if h.plant_id == plant_id
            and h.kind is HealthLogKind.status_change
            and h.old_status is not None
            and h.new_status is not None
            and h.new_status < h.old_status
        ]
        return max(rows) if rows else None

    async def _feed(
        self, plant_id: PlantId, plant: Any, f: _Facts
    ) -> tuple[FeedAdvice, Hold | None]:
        key = plant.species_key
        profile = await self.profiles.get(key) if key is not None else None
        dormant = profile is not None and self.s.now().month in profile.dormancy_months
        if plant.status is PlantStatus.healthy and not dormant:
            return FeedAdvice.full, None
        diag = next(
            (
                d
                for d in sorted(self.s.diagnoses.values(), key=lambda d: d.id, reverse=True)
                if d.plant_id == plant_id and d.superseded_by is None and d.closed_at is None
            ),
            None,
        )
        if (
            diag is not None
            and diag.content.nutrient_deficiency
            and diag.content.roots_sound is not False
            and all(c.issue is not IssueKey.overwatering_or_root_rot for c in diag.content.causes)
        ):
            return FeedAdvice.half, None
        if plant.medium is GrowingMedium.clay_pebbles_reservoir:
            # care-rules.md 4.8 b: in trouble or dormant, nutrients only with a refill, no chore
            reason = "No separate feeding now: nutrients come only with a refill, diluted."
            return FeedAdvice.held, Hold(kind="feed", reason=reason, evidence=())
        reason = "Dormant: no feeding." if dormant else "No feeding while the plant is in trouble."
        return FeedAdvice.held, Hold(kind="feed", reason=reason, evidence=())

    def _flags(self, plant: Any, f: _Facts, est: EstimatorOutput) -> list[EstimateFlag]:
        flags: list[EstimateFlag] = []
        if plant.species_key is None:
            flags.append(EstimateFlag.unknown_species)
        if f.sensitivity is None:
            flags.append(EstimateFlag.generic_profile)
        if plant.placement is not None and plant.placement.height_source is HeightSource.default:
            flags.append(EstimateFlag.height_default)
        if f.start is None:
            flags.append(EstimateFlag.no_cycle_yet)
        if est.ready_on is not None:
            flags.append(EstimateFlag.estimator_date)
        return flags

    async def guarded_advice(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> GuardedAdvice:
        return mark(lang, await self._advice(plant_id))

    async def water_allowed(
        self, plant_id: PlantId, *, with_reading: Reading | None = None
    ) -> bool:
        return (await self._advice(plant_id, with_reading)).action is DecisionAction.water

    async def can_complete(
        self, occurrence_id: OccurrenceId, seen_care_revision: int, *, lang: Language = Language.en
    ) -> CompletionCheck:
        occ = self.s.occurrence(occurrence_id)
        if occ.state not in OPEN_STATES:
            assert occ.resolved_at is not None and occ.resolved_via is not None
            return AlreadyResolved(
                by=occ.resolved_by, at=occ.resolved_at, via=occ.resolved_via, state=occ.state
            )
        if occ.kind in WATERING_KINDS and self.s.revision_of(occ.plant_id) != seen_care_revision:
            advice = await self._advice(occ.plant_id)
            if advice.action is not DecisionAction.water:
                return mark(
                    lang,
                    AdviceChanged(
                        current_action=advice.action,
                        evidence=(*advice.evidence, *advice.estimates),
                    ),
                )
        return Fine()

    # -- windows and limits ------------------------------------------------------------------------

    async def window_for(
        self, kind: TaskKind, origin: TaskOrigin, plant_id: PlantId, due_on: date
    ) -> CareWindow:
        plant = self.s.plant(plant_id)
        sens = await self.class_of(plant_id)
        trouble = plant.status is not PlantStatus.healthy

        def window(early: int, late: int) -> CareWindow:
            return CareWindow(
                earliest_on=due_on + timedelta(days=early), latest_on=due_on + timedelta(days=late)
            )

        async def watering_row() -> CareWindow:
            if sens is WateringSensitivity.drought_tolerant:
                interval = (await self.estimate(plant_id)).interval_days
                return window(0, max(3, round_half_up(0.2 * interval)))
            if sens is WateringSensitivity.moisture_loving:
                return window(-1, 0)
            return window(-1, 1)

        if origin is TaskOrigin.ready_reading:  # row 1
            return window(0, 0)
        if kind in (TaskKind.follow_up, TaskKind.rescue_checkpoint, *PEST_PROTOCOL_KINDS):  # row 2
            return window(0, 1)
        if kind in (TaskKind.water, TaskKind.check) and trouble:  # row 3
            return window(0, 0)
        if kind is TaskKind.water:  # rows 4 to 6
            return await watering_row()
        if kind in (
            TaskKind.reservoir_check,
            TaskKind.refill,
            TaskKind.water_change,
            TaskKind.flush,
        ):
            return window(-1, 1)  # row 7
        if origin in (TaskOrigin.calibration, TaskOrigin.first_check):  # rows 8 and 9
            return window(0, 1)
        if kind is TaskKind.check:  # row 10
            return await watering_row()
        if kind in CHORE_KINDS_ROW11:  # row 11
            early, late = DEFAULTS.chore_windows_days[CHORE_KINDS_ROW11[kind]]
            return window(early, late)
        early, late = ROW12_WINDOWS[kind]  # row 12
        return window(early, late)

    async def snooze_limit(self, occurrence_id: OccurrenceId) -> date | None:
        occ = self.s.occurrence(occurrence_id)
        plant = self.s.plant(occ.plant_id)
        if occ.kind in NO_SNOOZE_KINDS or plant.status is not PlantStatus.healthy:
            return None
        if self.s.today() < occ.earliest_on:
            return None  # the window has not opened; a snoozed item's opens at snoozed_until
        sens = await self.class_of(occ.plant_id) or WateringSensitivity.average
        limit = occ.original_latest_on + timedelta(days=DEFAULTS.snooze_allowance_days[sens.value])
        return limit if self.s.today() + timedelta(days=1) <= limit else None

    async def next_check_in_days(self, plant_id: PlantId, meaning: ReadingMeaning) -> int:
        interval = (await self.estimate(plant_id)).interval_days
        if meaning is ReadingMeaning.not_ready:
            return max(1, round_half_up(0.3 * interval))
        if meaning is ReadingMeaning.veto:
            return max(2, round_half_up(0.5 * interval))
        return 0

    # -- the estimator -----------------------------------------------------------------------------

    def _season(self, at: datetime) -> GrowthSeason:
        latitude = self.s.location.latitude if self.s.location is not None else None
        month = at.astimezone(self.s.zone()).month
        return (
            GrowthSeason.rest if month in fallback_dark_months(latitude) else GrowthSeason.growing
        )

    def _unlearned(
        self, plant: Any, sens: WateringSensitivity | None, at: datetime
    ) -> tuple[float, dict[str, float], GrowthSeason]:
        season = self._season(at)
        if plant.medium is GrowingMedium.water_culture:
            return WATER_CULTURE_DAYS, {}, season
        growing, rest = BASE_INTERVALS[sens or WateringSensitivity.average]
        base = growing if season is GrowthSeason.growing else rest
        factors: dict[str, float] = {}
        diameter = plant.pot_diameter_cm or POT_DIAMETER_CM.get(plant.pot_size)
        if diameter is not None and diameter < 12:
            factors["small_pot"] = 0.8
        elif diameter is not None and diameter > 25:
            factors["large_pot"] = 1.2
        if plant.pot_material is PotMaterial.terracotta:
            factors["terracotta"] = 0.85
        if plant.drainage.value == "no":
            factors["no_drainage"] = 1.2
        if plant.outdoor and season is GrowthSeason.growing:
            factors["outdoor"] = 0.7
        interval = base
        for value in factors.values():
            interval *= value
        return interval, factors, season

    def _learned(
        self, plant: Any, sens: WateringSensitivity | None, upto: int | None = None
    ) -> float:
        """The learned factor, recomputed from non-voided history (never stored)."""
        if plant.medium is GrowingMedium.water_culture:
            return 1.0
        waterings = self.s.cycle_waterings(plant.id)
        readings = self.s.live_readings(plant.id)
        ratios: list[float] = []
        for i, w in enumerate(waterings[: len(waterings) if upto is None else upto]):
            nxt = waterings[i + 1] if i + 1 < len(waterings) else None
            rows = [
                r
                for r in readings
                if r.happened_at > w.happened_at
                and r.recorded_at > w.recorded_at
                and (nxt is None or r.happened_at < nxt.happened_at)
            ]
            unlearned = self._unlearned(plant, sens, w.happened_at)[0]
            ready = [r for r in rows if r.meaning is ReadingMeaning.ready]
            if ready:
                elapsed = (ready[0].happened_at - w.happened_at).total_seconds() / 86400
                ratios.append(elapsed / unlearned)
                continue
            late = [
                r
                for r in rows
                if r.meaning is not ReadingMeaning.ready
                and (r.happened_at - w.happened_at).total_seconds() / 86400 >= unlearned
            ]
            if late:
                elapsed = (late[-1].happened_at - w.happened_at).total_seconds() / 86400
                ratios.append((elapsed + 1) / unlearned)
        recent = ratios[-5:]
        if not recent:
            return 1.0
        mean = math.exp(sum(math.log(max(r, 1e-6)) for r in recent) / len(recent))
        return min(2.0, max(0.5, mean))

    async def estimate(self, plant_id: PlantId) -> EstimatorOutput:
        s = self.s
        plant = self._active(plant_id)
        sens = await self.class_of(plant_id)
        unlearned, factors, season = self._unlearned(plant, sens, s.now())
        learned = self._learned(plant, sens)
        interval = unlearned * learned
        waterings = s.cycle_waterings(plant_id)
        zone = s.zone()
        ready_on: date | None = None
        if plant.medium is not GrowingMedium.water_culture or waterings:
            if waterings:
                ready_on = local_date(waterings[-1].happened_at, zone) + timedelta(
                    days=round_half_up(interval)
                )
            else:
                intake = [
                    e
                    for e in s.care_entries.values()
                    if e.plant_id == plant_id and e.origin.value == "intake" and e.voided_at is None
                ]
                if intake:
                    latest = max(intake, key=lambda e: e.happened_at)
                    ready_on = local_date(latest.happened_at, zone) + timedelta(
                        days=round_half_up(interval)
                    )
        return EstimatorOutput(
            interval_days=interval,
            unlearned_interval_days=unlearned,
            ready_on=ready_on,
            learned_factor=learned,
            factors={**factors},
            season=season,
            calibration_cycles_completed=max(0, len(waterings) - 1),
            no_cycle_yet=not waterings,
            is_estimate=True,
        )

    async def cycle_estimates(
        self, plant_id: PlantId, *, limit: int = 6
    ) -> tuple[CycleEstimate, ...]:
        s = self.s
        plant = self._active(plant_id)
        sens = await self.class_of(plant_id)
        waterings = s.cycle_waterings(plant_id)
        readings = s.live_readings(plant_id)
        zone = s.zone()
        out = []
        for i, w in enumerate(waterings):
            nxt = waterings[i + 1] if i + 1 < len(waterings) else None
            rows = [
                r
                for r in readings
                if r.happened_at > w.happened_at
                and r.recorded_at > w.recorded_at
                and (nxt is None or r.happened_at < nxt.happened_at)
            ]
            interval = self._unlearned(plant, sens, w.happened_at)[0] * self._learned(
                plant, sens, i
            )
            ready_on = local_date(w.happened_at, zone) + timedelta(days=round_half_up(interval))
            first_ready = next((r for r in rows if r.meaning is ReadingMeaning.ready), None)
            on_due = [r for r in rows if local_date(r.happened_at, zone) == ready_on]
            out.append(
                CycleEstimate(
                    watering_id=w.id,
                    cycle_started_at=w.happened_at,
                    estimated_ready_on=ready_on,
                    interval_days=interval,
                    first_ready_reading_at=first_ready.happened_at if first_ready else None,
                    reading_at_due=on_due[-1].meaning if on_due else None,
                )
            )
        return tuple(reversed(out))[:limit]

    # -- state, planning views ---------------------------------------------------------------------

    async def evaluation_state(self, plant_id: PlantId) -> EvaluationState:
        s = self.s
        advice = await self._advice(plant_id)
        f = await self._facts(plant_id)
        plant = f.plant
        est = await self.estimate(plant_id)
        key = plant.species_key
        profile = await self.profiles.get(key) if key is not None else None
        now = s.now()

        def summary(r: Reading, in_cycle: bool) -> ReadingSummary:
            return ReadingSummary(
                check_kind=r.check_kind,
                level=r.level,
                meaning=r.meaning,
                happened_at=r.happened_at,
                hours_ago=(now - r.happened_at).total_seconds() / 3600,
                in_current_cycle=in_cycle,
            )

        in_cycle = {r.id for r in f.readings}
        recent_readings = sorted(
            s.live_readings(plant_id), key=lambda r: (r.happened_at, r.id), reverse=True
        )[:5]
        recent_waterings = sorted(
            (
                e
                for e in s.care_entries.values()
                if e.plant_id == plant_id
                and e.voided_at is None
                and e.kind in (CareKind.water, CareKind.refill, CareKind.water_change)
            ),
            key=lambda e: (e.happened_at, e.id),
            reverse=True,
        )[:5]
        symptoms = tuple(
            x.kind for x in s.symptoms.values() if x.plant_id == plant_id and x.closed_at is None
        )
        diag = next(
            (
                d
                for d in sorted(s.diagnoses.values(), key=lambda d: d.id, reverse=True)
                if d.plant_id == plant_id and d.superseded_by is None and d.closed_at is None
            ),
            None,
        )
        notes = sorted(
            (n for n in s.notes.values() if n.plant_id == plant_id),
            key=lambda n: (n.created_at, n.id),
            reverse=True,
        )[:5]
        last = f.start
        return EvaluationState(
            plant_id=plant_id,
            local_date=s.today(),
            plant_revision=plant.revision,
            care_state_revision=plant.care_state_revision,
            species_key=plant.species_key,
            species_name=plant.species_name,
            profile_source=profile.source if profile is not None else ProfileSource.generic,
            profile_reviewed=profile.reviewed if profile is not None else False,
            medium=plant.medium,
            watering_sensitivity=f.sensitivity,
            light_class=profile.light_class if profile is not None else None,
            sun_tolerance=profile.sun_tolerance if profile is not None else None,
            misting_helps=profile.misting_helps if profile is not None else None,
            humidity_need=profile.humidity_need if profile is not None else None,
            feeding_months=profile.feeding_months if profile is not None else (),
            dormant_now=profile is not None and now.month in profile.dormancy_months,
            status=plant.status,
            status_trend=ReviewTrend.unclear,
            recently_upgraded=False,
            new=f.start is None,
            calibrating=max(0, f.cycles - 1) < DEFAULTS.calibration_cycles,
            days_since_watering=(now - last.happened_at).total_seconds() / 86400 if last else None,
            current_reading=summary(f.readings[-1], True) if f.readings else None,
            recent_waterings=tuple(
                WateringSummary(
                    kind=e.kind,
                    happened_at=e.happened_at,
                    days_ago=(now - e.happened_at).total_seconds() / 86400,
                    approximate=e.approximate,
                    origin=e.origin,
                )
                for e in recent_waterings
            ),
            recent_readings=tuple(summary(r, r.id in in_cycle) for r in recent_readings),
            estimate=est,
            light=LightSummary(
                band=None,
                growing_season_dli=None,
                survival_min=None,
                good_growth_min=None,
                direct_sun_hours=None,
                scorch=False,
                unavailable_reason=UnavailableReason.not_computed,
            ),
            outdoor=plant.outdoor,
            rain_exposed=plant.rain_exposed,
            rain_in_last_24h=any(
                e.plant_id == plant_id and now - e.happened_at <= DEFAULTS.ready_reading_fresh
                for e in s.env_events.values()
            ),
            outdoor_weather=None,
            heating_season=None,
            open_symptoms=symptoms,
            open_issue=diag.content.issue_key if diag else None,
            nutrient_deficiency=bool(diag and diag.content.nutrient_deficiency),
            standing_risks=tuple(r.kind for r in await self.advisor.standing_risks(plant_id))
            if self.advisor
            else (),
            technique_method=None,
            amount_range_ml=advice.amount_range_ml,
            pot_size=plant.pot_size,
            drainage=plant.drainage,
            notes=tuple(n.text for n in notes),
            guards=advice,
        )

    @staticmethod
    def _listed(message: Any) -> set[Any]:
        """The occurrence IDs a care message lists (every section)."""
        c = message.content
        ids: set[Any] = set()
        for group in (*c.trouble, *c.rooms):
            ids.update(i.occurrence_id for i in group.items)
        ids.update(i.occurrence_id for i in c.photo_requests)
        for link in c.soil_walks:
            ids.update(link.occurrence_ids)
        return ids

    async def _carried(self, day: date) -> set[Any]:
        """The items of yesterday's care message that the cut-off cancelled."""
        if self.nudges is None:
            return set()
        for m in await self.nudges.nudges_on(day - timedelta(days=1), NudgeKind.care_message):
            if m.state is NudgeState.cancelled and m.cancel_reason is DeliveryReason.cut_off:
                return self._listed(m)
        return set()

    async def _lapsing(self, items: list[Occurrence]) -> set[Any]:
        """Items ignored in 3 care messages that were delivered, from the cut-over day on
        (`lapse_since`, None until planning applied the rule: nothing lapses)."""
        if self.nudges is None or self.lapse_since is None:
            return set()
        today = self.s.today()
        candidates = [o for o in items if can_lapse(o) and o.earliest_on <= today]
        rounds: dict[date, set[Any]] = {}
        for m in await self.nudges.released_care_messages(self.lapse_since):
            if any(d.state is DeliveryState.sent for d in await self.nudges.deliveries(m.id)):
                rounds[m.local_date] = self._listed(m)
        out: set[Any] = set()
        for o in candidates:
            if o.kind is TaskKind.pest_check and o.origin is TaskOrigin.pest_protocol:
                view = (
                    await self.advisor.active_pest_protocol(o.plant_id)
                    if self.advisor is not None
                    else None
                )
                if view is not None and o.source_ref == f"protocol:{view.protocol_id}":
                    continue  # a pest protocol's own inspection never lapses; the watch's does
            start = max(o.due_on, o.snoozed_until or o.due_on)
            if sum(1 for d, ids in rounds.items() if d >= start and o.id in ids) >= 3:
                out.add(o.id)
        return out

    async def upcoming(self, from_date: date, days: int = 14) -> Upcoming:
        s = self.s
        active = {p.id for p in s.active_plants()}
        everything = [o for o in s.open_occurrences() if o.plant_id in active]
        lapsing = await self._lapsing(everything)
        items = [o for o in everything if o.id not in lapsing]
        drought = set()
        for o in items:
            if (
                o.kind is TaskKind.water
                and await self.class_of(o.plant_id) is WateringSensitivity.drought_tolerant
            ):
                drought.add(o.id)
        cdays = set(
            care_days(
                items,
                s.settings.preferred_care_days,
                from_date,
                days,
                drought_waterings=frozenset(drought),
                healthy_plants=frozenset(
                    p.id for p in s.active_plants() if p.status is PlantStatus.healthy
                ),
                zone=s.zone(),
            )
        )
        today = s.today()
        open_ids = {o.id for o in items}
        for i in range(days):  # items carried from a message that missed the cut-off (rule 9)
            day = from_date + timedelta(days=i)
            if day - timedelta(days=1) <= today and open_ids & await self._carried(day):
                cdays.add(day)
        out = []
        for i in range(days):
            day = from_date + timedelta(days=i)
            if day in cdays:
                rows = cap_intake(
                    sorted(
                        (
                            o
                            for o in items
                            if o.includes(day)
                            or (
                                o.latest_on < day
                                and (o.snoozed_until is None or day >= o.snoozed_until)
                            )
                        ),
                        key=lambda o: o.id,
                    )
                )
            else:
                rows = []
            out.append(
                UpcomingDay(
                    day=day,
                    is_care_day=day in cdays,
                    plant_ids=tuple(sorted({o.plant_id for o in rows})),
                    occurrence_ids=tuple(o.id for o in rows),
                )
            )
        first = next((d for d in out if d.is_care_day), None)
        plants: list[PlantUpcoming] = []
        for pid in sorted(active):
            mine = sorted(
                (o for o in items if o.plant_id == pid), key=lambda o: (o.earliest_on, o.id)
            )
            if mine:
                plants.append(
                    PlantUpcoming(
                        plant_id=pid,
                        next_kind=mine[0].kind,
                        next_on=mine[0].earliest_on,
                        occurrence_id=mine[0].id,
                        is_estimate=False,
                    )
                )
            else:
                est = await self.estimate(pid)
                kind = (
                    TaskKind.refill
                    if s.plant(pid).medium is GrowingMedium.clay_pebbles_reservoir
                    else TaskKind.water
                )
                plants.append(
                    PlantUpcoming(
                        plant_id=pid,
                        next_kind=kind if est.ready_on else None,
                        next_on=est.ready_on,
                        occurrence_id=None,
                        is_estimate=True,
                    )
                )
        plants.sort(key=lambda p: (p.next_on is None, p.next_on or date.max, p.plant_id))
        return Upcoming(
            from_date=from_date,
            days=tuple(out),
            next_care_day=first.day if first else None,
            next_care_day_plant_count=len(first.plant_ids) if first else 0,
            plants=tuple(plants),
        )

    async def attention(self) -> tuple[AttentionItem, ...]:
        s = self.s
        today = s.today()
        risks = await self.advisor.open_risks() if self.advisor is not None else ()
        alerts = await self.nudges.open_alerts(today) if self.nudges is not None else ()
        rows: list[tuple[Any, ...]] = []
        for p in s.active_plants():
            overdue = sum(1 for o in s.open_occurrences(p.id) if o.latest_on < today)
            n_alerts = sum(1 for n in alerts if p.id in getattr(n.content, "plant_ids", ()))
            n_risks = sum(1 for r in risks if r.plant_id == p.id)
            reasons = []
            if p.status is PlantStatus.critical:
                reasons.append(AttentionReason.critical)
            elif p.status is PlantStatus.stressed:
                reasons.append(AttentionReason.stressed)
            if overdue:
                reasons.append(AttentionReason.overdue)
            if n_alerts:
                reasons.append(AttentionReason.urgent_alert)
            if n_risks:
                reasons.append(AttentionReason.risk)
            if reasons:
                rows.append((p, overdue, n_alerts, n_risks, tuple(reasons)))
        order = list(PlantStatus)
        rows.sort(
            key=lambda r: (-order.index(r[0].status), -r[1], -r[2], -r[3], r[0].nickname, r[0].id)
        )
        return tuple(
            AttentionItem(
                plant_id=r[0].id,
                rank=i,
                status=r[0].status,
                overdue_count=r[1],
                open_urgent_alerts=r[2],
                open_risks=r[3],
                reasons=r[4],
            )
            for i, r in enumerate(rows, start=1)
        )

    # -- chore cadence (care-rules.md 7.11) -----------------------------------------------------------

    async def chore_cadences(self, plant_id: PlantId) -> dict[TaskKind, ChoreCadence]:
        self._active(plant_id)
        return {k: c for (p, k), c in sorted(self.cadences.items()) if p == plant_id}

    async def cadence_answered(self, plant_id: PlantId, kind: TaskKind) -> bool:
        self._active(plant_id)
        return (plant_id, kind) in self.cadence_chosen

    async def set_chore_cadence(
        self, actor: Actor, plant_id: PlantId, kind: TaskKind, cadence: ChoreCadence
    ) -> None:
        if not actor.can_log_care:
            raise PermissionDenied("set_chore_cadence", actor.kind)
        self._active(plant_id)
        if kind not in CHORE_KINDS:
            raise ValidationFailed("kind", "not_a_chore")
        self.cadence_chosen.add((plant_id, kind))
        old = self.cadences.get((plant_id, kind), ChoreCadence.normal)
        if cadence is ChoreCadence.normal:
            self.cadences.pop((plant_id, kind), None)
        else:
            self.cadences[(plant_id, kind)] = cadence
        if self.tasks is None or cadence is old:
            return
        open_ = [
            o
            for o in self.s.open_occurrences(plant_id)
            if o.kind is kind and o.origin is TaskOrigin.recurrence
        ]
        if (
            cadence is ChoreCadence.stopped
        ):  # engine.md rule 13: withdrawn, none created while stopped
            for o in open_:
                await self.tasks.supersede(SYSTEM, o.id)
        elif cadence is ChoreCadence.half and old is ChoreCadence.normal:  # one more interval
            for o in open_:
                await self._move_chore(o, o.due_on + timedelta(days=CHORE_DAYS[kind]))
        elif (
            cadence is ChoreCadence.normal and old is ChoreCadence.half
        ):  # back, never before today
            for o in open_:
                due = max(self.s.today(), o.due_on - timedelta(days=CHORE_DAYS[kind]))
                await self._move_chore(o, due)
        if old is ChoreCadence.stopped:  # created like a first chore of that kind
            first = self.s.today() + timedelta(days=int(plant_id) % self.chore_days(plant_id, kind))
            await self.next_chore(plant_id, kind, first)

    async def _move_chore(self, occ: Occurrence, due: date) -> None:
        """Re-date an open chore where its kind applies on that day, else withdraw it (recurrence
        makes the next)."""
        if not await self.chore_applies(occ.plant_id, occ.kind, due):
            await self.tasks.supersede(SYSTEM, occ.id)
            return
        win = await self.window_for(occ.kind, TaskOrigin.recurrence, occ.plant_id, due)
        await self.tasks.redate(
            SYSTEM,
            occ.id,
            due_on=due,
            earliest_on=win.earliest_on,
            latest_on=win.latest_on,
            reset_original=True,
        )

    def chore_days(self, plant_id: PlantId, kind: TaskKind) -> int:
        """The days between two chores of this kind for the plant (half as often doubles it)."""
        half = self.cadences.get((plant_id, kind)) is ChoreCadence.half
        return CHORE_DAYS[kind] * (2 if half else 1)

    async def chore_applies(self, plant_id: PlantId, kind: TaskKind, due: date) -> bool:
        """Where recurrence makes a chore: a class (the unknown class has none), misting only when it
        helps, humidity care in the heating season unless the humidity need is low, feeding in the feeding months and not held."""
        if kind is TaskKind.water_change:
            return self.s.plant(plant_id).medium is GrowingMedium.water_culture
        if kind is TaskKind.flush:
            return self.s.plant(plant_id).medium is GrowingMedium.clay_pebbles_reservoir
        if self.s.plant(plant_id).species_key is None:
            return False
        st = await self.evaluation_state(plant_id)
        if st.watering_sensitivity is None:
            return False
        if kind is TaskKind.mist:
            return bool(st.misting_helps)
        if kind is TaskKind.humidity_care:
            return bool(st.heating_season) and st.humidity_need is not HumidityNeed.low
        if kind is TaskKind.feed:
            return due.month in st.feeding_months and st.guards.feed is not FeedAdvice.held
        return True

    async def next_chore(self, plant_id: PlantId, kind: TaskKind, due: date) -> None:
        """Create the plant's next chore of this kind, due that day, unless it is stopped or does not
        apply on that day."""
        if self.tasks is None or self.cadences.get((plant_id, kind)) is ChoreCadence.stopped:
            return
        if not await self.chore_applies(plant_id, kind, due):
            return
        win = await self.window_for(kind, TaskOrigin.recurrence, plant_id, due)
        self._chore_n += 1
        await self.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=plant_id,
                kind=kind,
                origin=TaskOrigin.recurrence,
                due_on=due,
                earliest_on=win.earliest_on,
                latest_on=win.latest_on,
                idempotency_key=f"fake:chore:{plant_id}:{kind.value}:{self._chore_n}",
            ),
        )

    async def evaluate_now(self, plant_id: PlantId) -> Decision:
        """Run one evaluation at once (system): a guarded decision, source fallback, stored."""
        advice = await self._advice(plant_id)
        s = self.s
        today = s.today()
        status = s.plant(plant_id).status
        review = 1 if status is PlantStatus.critical else 3 if status is PlantStatus.stressed else 7
        decision = Decision(
            id=DecisionId(0),
            plant_id=plant_id,
            local_date=today,
            made_at=s.now(),
            source=DecisionSource.fallback,
            proposed_action=None,
            action=advice.action,
            due_on=advice.next_on or today,
            urgency=Urgency.routine,
            amount_ml=advice.amount_ml,
            technique_hint=advice.technique,
            reason=advice.holds[0].reason if advice.holds else "Estimated from the care cycle.",
            confidence=None,
            review_on=today + timedelta(days=review),
            extra_tasks=(),
            status_suggestion=None,
            question=None,
            input_hash="",
            plant_revision=0,
            care_state_revision=0,
            guard_overrides=(),
            clamped_fields=(),
            failure_kind=None,
            superseded_at=None,
        )
        return self.decisions.add(decision)


class FakeCareGuard(FakeEngine):
    """The CareGuard protocol on its own: the guarded water_allowed check (engine.md CareGuard).

    It is the FakeEngine under the name of the protocol it is injected as, so CareGuardConformance
    has a subject named for it."""


# -- the job runner -------------------------------------------------------------------------------


@dataclass
class JobRecord:
    key: str
    name: str
    outcome: JobOutcome
    local_date: date
    started_at: datetime
    finished_at: datetime | None = None
    attempts: int = 1


class FakeJobRunner:
    """JobRunner over a container JobRegistry (engine.md JobRunner rules 1 to 7).

    Controls: runner.records (run key to JobRecord), runner.simulate_crash(name) leaves the current
    run of a job in state running as a restart would. Settings and the time zone come from the store."""

    def __init__(self, store: FakeStore, registry: JobRegistry | None = None) -> None:
        self.s = store
        self.registry = registry if registry is not None else JobRegistry()
        self.records: dict[str, JobRecord] = {}
        self.log: list[str] = []

    # -- schedule arithmetic -----------------------------------------------------------------------

    def _time(self, at: time | SettingRef) -> time:
        return getattr(self.s.settings, at.name) if isinstance(at, SettingRef) else at

    def _utc_at(self, day: date, at: time) -> datetime:
        return local_instant(self.s.zone(), day, at)

    def _scheduled(self, schedule: Schedule, day: date) -> datetime | None:
        """The UTC instant a date-scoped schedule fires on a local date, None if not that date."""
        if isinstance(schedule, Daily):
            return self._utc_at(day, self._time(schedule.at))
        if isinstance(schedule, Weekly):
            return (
                self._utc_at(day, self._time(schedule.at))
                if day.isoweekday() == schedule.weekday
                else None
            )
        if isinstance(schedule, Monthly):
            last = calendar.monthrange(day.year, day.month)[1]
            return (
                self._utc_at(day, self._time(schedule.at))
                if day.day == min(schedule.day, last)
                else None
            )
        return None

    def _key(self, name: str, schedule: Schedule, now: datetime) -> str | None:
        if isinstance(schedule, Interval):
            slot = int(now.timestamp()) // schedule.seconds * schedule.seconds
            return f"{name}:{datetime.fromtimestamp(slot, UTC).isoformat()}"
        if isinstance(schedule, EveryTick):
            return None
        return f"{name}:{local_date(now, self.s.zone()).isoformat()}"

    def _satisfied(self, pred: str, today: date) -> bool:
        """After rule: the predecessor has a run record for today's local date."""
        try:
            job = self.registry.get(pred)
        except LookupError:
            return True
        if isinstance(job.schedule, EveryTick):
            return True
        zone = self.s.zone()
        for rec in self.records.values():
            if rec.name != pred:
                continue
            if isinstance(job.schedule, Interval):
                if rec.finished_at is not None and local_date(rec.finished_at, zone) == today:
                    return True
            elif rec.local_date == today:
                return True
        return False

    # -- running -----------------------------------------------------------------------------------

    async def _execute(self, name: str, key: str | None, now: datetime) -> JobOutcome:
        job = self.registry.get(name)
        rec: JobRecord | None = None
        if key is not None:
            prev = self.records.get(key)
            attempts = prev.attempts + 1 if prev is not None else 1
            rec = JobRecord(
                key, name, JobOutcome.running, local_date(now, self.s.zone()), now, None, attempts
            )
            self.records[key] = rec
        outcome = JobOutcome.ok
        try:
            await job.fn(now)
        except Exception as exc:  # a failing job never stops the runner
            outcome = JobOutcome.failed
            self.log.append(f"{name} failed: {type(exc).__name__}")
        if rec is not None:
            rec.outcome = outcome
            rec.finished_at = self.s.now()
        return outcome

    def simulate_crash(self, name: str, now: datetime | None = None) -> None:
        """Leave the job's current run in state running, as a restart in mid-run would."""
        at = now if now is not None else self.s.now()
        job = self.registry.get(name)
        key = self._key(name, job.schedule, at)
        assert key is not None
        self.records[key] = JobRecord(
            key, name, JobOutcome.running, local_date(at, self.s.zone()), at
        )

    def _due(self, name: str, now: datetime) -> tuple[str | None, bool, datetime | None]:
        """(run key, due now, scheduled instant) for one job."""
        job = self.registry.get(name)
        key = self._key(name, job.schedule, now)
        if key is None:
            return None, True, None
        today = local_date(now, self.s.zone())
        scheduled = (
            now - timedelta(seconds=now.timestamp() % job.schedule.seconds)
            if isinstance(job.schedule, Interval)
            else self._scheduled(job.schedule, today)
        )
        if scheduled is None or now < scheduled:
            return key, False, scheduled
        rec = self.records.get(key)
        if rec is None:
            return key, True, scheduled
        if rec.outcome is JobOutcome.running:
            rec.outcome = JobOutcome.interrupted
        return key, rec.outcome is JobOutcome.interrupted and rec.attempts < 2, scheduled

    async def run_due(self, now: datetime) -> None:
        self.s.enter("JobRunner.run_due")
        ran: set[str] = set()
        progress = True
        while progress:
            progress = False
            for job in self.registry.list():
                if job.name in ran:
                    continue
                key, due, scheduled = self._due(job.name, now)
                if not due:
                    continue
                today = local_date(now, self.s.zone())
                missing = [p for p in job.after if not self._satisfied(p, today)]
                if missing and scheduled is not None and now < scheduled + timedelta(minutes=30):
                    continue
                if missing:
                    self.log.append(f"{job.name} ran without {','.join(missing)} after 30 minutes")
                await self._execute(job.name, key, now)
                ran.add(job.name)
                progress = True

    async def next_due(self, now: datetime) -> datetime | None:
        self.s.enter("JobRunner.next_due")
        zone = self.s.zone()
        today = local_date(now, zone)
        best: datetime | None = None

        def consider(at: datetime | None) -> None:
            nonlocal best
            if at is not None and at > now and (best is None or at < best):
                best = at

        for job in self.registry.list():
            sched = job.schedule
            if isinstance(sched, EveryTick):
                if job.wake is not None:
                    consider(await job.wake(now))
            elif isinstance(sched, Interval):
                slot = int(now.timestamp()) // sched.seconds * sched.seconds + sched.seconds
                consider(datetime.fromtimestamp(slot, UTC))
            else:
                for offset in range(0, 70):
                    at = self._scheduled(sched, today + timedelta(days=offset))
                    if at is not None and at > now:
                        consider(at)
                        break
        return best

    async def run_now(self, name: str, now: datetime) -> JobOutcome:
        self.s.enter("JobRunner.run_now")
        job = self.registry.get(name)
        key = self._key(name, job.schedule, now)
        if key is not None and key in self.records:
            return self.records[key].outcome
        return await self._execute(name, key, now)

    def outcome_of(self, name: str, now: datetime) -> JobOutcome | None:
        job = self.registry.get(name)
        key = self._key(name, job.schedule, now)
        return self.records[key].outcome if key is not None and key in self.records else None


# -- arrange hooks (tests/contracts/engine.py defines the Protocols) -------------------------------


class FakeEngineArrange:
    """EngineArrange on the fakes: plants through FakeInventory, readings and waterings written
    straight into the store with the given times."""

    def __init__(self, services: FakeServices, engine: FakeEngine) -> None:
        self.services = services
        self.engine = engine
        engine.tasks = services.tasks
        self._rooms: dict[bool, RoomId] = {}
        self._n = 0

    async def admin(self) -> Actor:
        s = self.services.store
        member = await self.services.users.ensure_admin(s.admin_telegram_id)
        return member_actor(member.id, member.role)

    async def room(self, outdoor: bool = False) -> RoomId:
        if outdoor not in self._rooms:
            admin = await self.admin()
            inv = self.services.inventory
            if outdoor:
                room = await inv.quick_outdoor(
                    admin, "Arranged balcony", Compass8.s, False, Railing.none
                )
            else:
                room = await inv.quick_room(
                    admin,
                    "Arranged room",
                    Compass8.s,
                    window=WindowSizePreset.medium,
                    obstruction=ObstructionPreset.open_sky,
                )
            self._rooms[outdoor] = room.id
        return self._rooms[outdoor]

    async def plant(
        self,
        *,
        medium: GrowingMedium,
        sensitivity: WateringSensitivity | None,
        status: PlantStatus,
        outdoor: bool = False,
    ) -> PlantId:
        admin = await self.admin()
        self._n += 1
        key = SpeciesKey(f"arranged class {self._n}") if sensitivity is not None else None
        plant = await self.services.inventory.create_plant(
            admin,
            NewPlant(
                room_id=await self.room(outdoor),
                medium=medium,
                species_key=key,
                species_name=f"Arranged {self._n}" if key is not None else None,
            ),
        )
        if key is not None and sensitivity is not None:
            self.engine.profiles.put(
                GENERIC_PROFILE.model_copy(
                    update={
                        "species_key": key,
                        "watering_sensitivity": sensitivity,
                        "source": ProfileSource.seed,
                    }
                )
            )
        if status is not PlantStatus.healthy:
            await self.services.health.set_status(
                admin, plant.id, status, reason="arranged", source=StatusSource.admin
            )
        return plant.id

    async def reading(
        self,
        plant_id: PlantId,
        check_kind: CheckKind,
        level: ReadingLevel,
        *,
        happened_at: datetime,
        recorded_at: datetime,
    ) -> ReadingId:
        s = self.services.store
        admin = await self.admin()
        assert admin.member_id is not None
        row = Reading(
            id=ReadingId(s.next_id("reading")),
            plant_id=plant_id,
            check_kind=check_kind,
            level=level,
            meaning=meaning_of(check_kind, level),
            meter_value=None,
            happened_at=happened_at,
            recorded_at=recorded_at,
            member_id=admin.member_id,
            recorded_by=admin.member_id,
            occurrence_id=None,
            voided_at=None,
            voided_by=None,
            void_reason=None,
        )
        s.readings[row.id] = row
        s.bump(plant_id, set())
        return row.id

    async def watering(
        self,
        plant_id: PlantId,
        *,
        happened_at: datetime,
        recorded_at: datetime,
        origin: CareOrigin = CareOrigin.app,
    ) -> CareEntryId:
        s = self.services.store
        admin = await self.admin()
        assert admin.member_id is not None
        medium = s.plant(plant_id).medium
        kind = {
            GrowingMedium.clay_pebbles_reservoir: CareKind.refill,
            GrowingMedium.water_culture: CareKind.water_change,
        }.get(medium, CareKind.water)
        row = CareEntry(
            id=CareEntryId(s.next_id("care")),
            plant_id=plant_id,
            kind=kind,
            happened_at=happened_at,
            recorded_at=recorded_at,
            approximate=False,
            origin=origin,
            member_id=admin.member_id,
            recorded_by=admin.member_id,
            occurrence_id=None,
            batch_id=None,
            amount_ml=None,
            strength=None,
            check_result=None,
            voided_at=None,
            voided_by=None,
            void_reason=None,
        )
        s.care_entries[row.id] = row
        s.bump(plant_id, set())
        return row.id

    async def occurrence(
        self,
        plant_id: PlantId,
        kind: TaskKind,
        due_on: date,
        *,
        origin: TaskOrigin = TaskOrigin.decision,
    ) -> OccurrenceId:
        window = await self.engine.window_for(kind, origin, plant_id, due_on)
        self._n += 1
        occ = await self.services.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=plant_id,
                kind=kind,
                origin=origin,
                due_on=due_on,
                earliest_on=window.earliest_on,
                latest_on=window.latest_on,
                idempotency_key=f"arranged:{self._n}",
            ),
        )
        return occ.id

    async def resolve(self, occurrence_id: OccurrenceId) -> MemberId:
        admin = await self.admin()
        assert admin.member_id is not None
        occ = self.services.store.occurrence(occurrence_id)
        await self.services.tasks.cancel(admin, occurrence_id, reason="arranged")
        if occ.origin is TaskOrigin.recurrence and occ.kind in CHORE_DAYS:
            # the engine's chore recurrence: the next one an interval after the later of done and due
            today = self.services.store.today()
            await self.engine.next_chore(
                occ.plant_id,
                occ.kind,
                max(today, occ.due_on)
                + timedelta(days=self.engine.chore_days(occ.plant_id, occ.kind)),
            )
        return admin.member_id

    async def snooze(self, occurrence_id: OccurrenceId, until: date) -> None:
        admin = await self.admin()
        await self.services.tasks.snooze(admin, occurrence_id, until)

    async def open_of(self, plant_id: PlantId, kind: TaskKind) -> tuple[Occurrence, ...]:
        found = [o for o in self.services.store.open_occurrences(plant_id) if o.kind is kind]
        return tuple(sorted(found, key=lambda o: (o.due_on, o.id)))


class FakeJobRunnerArrange:
    """JobRunnerArrange: jobs go to the runner's registry; settings and zone to the store."""

    def __init__(self, runner: FakeJobRunner) -> None:
        self.runner = runner

    def add(
        self,
        name: str,
        schedule: Schedule,
        after: Sequence[str],
        fn: JobFn,
        *,
        wake: WakeFn | None = None,
    ) -> None:
        self.runner.registry.add(name, schedule, after, fn, wake=wake)

    async def set_setting(self, name: str, value: time) -> None:
        s = self.runner.s
        s.settings = s.settings.model_copy(update={name: value})

    async def set_time_zone(self, tz: str) -> None:
        s = self.runner.s
        if s.location is not None:
            s.location = s.location.model_copy(update={"time_zone": tz})
        s.default_time_zone = tz


class FakeDecisionStoreArrange(FakeEngineArrange):
    """DecisionStoreArrange (stores a decision as the engine would) and the plant hooks."""

    def __init__(self, services: FakeServices, engine: FakeEngine) -> None:
        super().__init__(services, engine)

    async def store(self, decision: Decision) -> DecisionId:
        return self.engine.decisions.add(decision).id

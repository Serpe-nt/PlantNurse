"""In-memory fakes of the services protocols (services.md), on one shared store (T03).

One FakeStore holds every record, so a watering logged through FakeCare resolves the open task in
FakeTasks and FakeEngine sees it. The fakes enforce the role matrix and the settled care rules
(care-rules.md) with plantnurse.config.DEFAULTS as the one source of numbers.

Test controls, on the store (store.*) and on every fake through it:
- store.calls: a call log of "Class.method" names, oldest first.
- store.fail_next("Care.log_care", exc): the next call of that method raises exc.
- store.set_unavailable("Care", True): every call of that class raises NotAvailable until switched off.
- store.events / store.events_of(EventClass): the in-memory event log (the outbox stand-in).
- store.guard / store.engine: the CareGuard and Engine the services consult (the FakeEngine wires itself in).
"""

from __future__ import annotations

import base64
import functools
import hashlib
import inspect
import io
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any, Literal, TypeVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from PIL import Image, ImageOps

from plantnurse.clock import Clock, local_date
from plantnurse.config import DEFAULTS, HOUSEHOLD_DEFAULTS
from plantnurse.domain import events as ev
from plantnurse.domain import limits
from plantnurse.domain.actor import STRANGER, Actor, member_actor
from plantnurse.domain.enums import (
    ActorKind,
    CareKind,
    CareOrigin,
    CheckKind,
    CheckResult,
    ClaimState,
    ComparisonOutcome,
    Compass8,
    EnvironmentKind,
    FactState,
    FeedAdvice,
    FeedStrength,
    GrowingMedium,
    HealthLogKind,
    HeightPreset,
    HeightSource,
    Language,
    LastWateringBand,
    LazyFact,
    NudgeSwitch,
    ObservationKind,
    ObstructionPreset,
    PhotoSize,
    PhotoSource,
    PlanKind,
    PlantStatus,
    PotSize,
    Railing,
    ReadingLevel,
    ReadingMeaning,
    ResolvedVia,
    Role,
    RoomKind,
    RoomSizePreset,
    SpotDistance,
    SpotSide,
    StatusSource,
    SymptomKind,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
    UnavailableReason,
    ViewType,
    VoidReason,
    Wall,
    WindowSizePreset,
)
from plantnurse.domain.errors import (
    Conflict,
    NotAvailable,
    NotFound,
    PermissionDenied,
    Refused,
    ValidationFailed,
)
from plantnurse.domain.ids import (
    AnalysisId,
    AttachmentId,
    BatchId,
    CareEntryId,
    ComparisonId,
    DiagnosisId,
    EnvironmentEventId,
    GrowthEntryId,
    HealthLogId,
    InviteId,
    LocationId,
    MemberId,
    NoteId,
    OccurrenceId,
    OperationId,
    PlacementId,
    PlantId,
    ProtocolId,
    ReadingId,
    RoomId,
    SpeciesKey,
    SymptomId,
    WindowId,
)
from plantnurse.domain.light_weather import (
    GeocodeCandidate,
    RoomFrame,
    WindowFrame,
    right_when_facing,
    validate_position,
    validate_room_geometry,
    window_span,
)
from plantnurse.domain.presets import (
    COMPASS8_AZIMUTH,
    DEFAULT_CANOPY_HEIGHT_M,
    DEFAULT_POT_HEIGHT_CM,
    HEIGHT_PRESET_M,
    OUTDOOR_FIRST_PLACEMENT_CANOPY_M,
    OUTDOOR_FIRST_PLACEMENT_Y_M,
    POT_DIAMETER_CM,
    QUICK_OUTDOOR_SIZE,
    ROOM_SIZES,
    SILL_PRESET_ABOVE_SILL_M,
    SILL_PRESET_NO_WINDOW_SILL_M,
    SPOT_DISTANCE_M,
    SPOT_FLOOR_MARGIN_M,
    SPOT_SIDE_EXTRA_M,
    STAND_SURFACE_M,
    WINDOW_SIZES,
    obstruction_profile,
)
from plantnurse.domain.services import (
    TASK_RESPONSES,
    AdviceChanged,
    AlreadyResolved,
    Attachment,
    BulkResult,
    BulkSkip,
    CareCycle,
    CareEntry,
    CareInput,
    CareLogged,
    Claim,
    Completed,
    CompletionInput,
    CompletionResult,
    CycleHistory,
    Diagnosis,
    DiagnosisContent,
    EnvironmentEvent,
    Fine,
    GrowthEntry,
    HealthLogEntry,
    HouseholdSettings,
    Invite,
    Location,
    Member,
    NewInvite,
    NewOccurrence,
    NewPlant,
    Note,
    ObstructionProfile,
    Occurrence,
    OutdoorSetup,
    PhotoComparisonRecord,
    Placement,
    PlacementInput,
    Plant,
    PlantDefaults,
    PlantFactsUpdate,
    Reading,
    ReadingInput,
    ReadingRecorded,
    Room,
    RoomGeometry,
    SecondOpinion,
    ServicesBundle,
    SettingsUpdate,
    SetupStatus,
    StagedPlan,
    StoredImage,
    StoreReport,
    Symptom,
    UndoResult,
    UndoTarget,
    WeeklyReview,
    Window,
    WindowDistance,
    WindowInput,
)
from plantnurse.events import Event

if TYPE_CHECKING:
    from plantnurse.domain.engine import CareGuard, Engine

_C = TypeVar("_C")
_E = TypeVar("_E", bound=Event)

SOIL_KINDS = (CheckKind.top_2cm, CheckKind.finger_depth, CheckKind.whole_pot)
# care-rules.md section 1: the levels of each check kind, in button order, with their meaning.
CHECK_LEVELS: Mapping[CheckKind, tuple[tuple[ReadingLevel, ReadingMeaning], ...]] = {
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
WATERINGS = (CareKind.water, CareKind.refill, CareKind.water_change)
CYCLE_ORIGINS = (CareOrigin.app, CareOrigin.task, CareOrigin.bulk)
FUTURE_SLACK = timedelta(minutes=5)
PEST_PROTOCOL_KINDS = (
    TaskKind.isolate,
    TaskKind.pest_treatment,
    TaskKind.pest_inspection,
    TaskKind.set_traps,
)
OPEN_STATES = (TaskState.open, TaskState.snoozed)
BAND_DAYS = {
    LastWateringBand.today: 0,
    LastWateringBand.few_days: 3,
    LastWateringBand.about_week: 7,
    LastWateringBand.longer: 14,
}
LAZY_FACT_ORDER = (
    LazyFact.spot,
    LazyFact.height,
    LazyFact.pot,
    LazyFact.medium,
    LazyFact.last_watering,
    LazyFact.new_to_home,
)


def check_kinds_for(medium: GrowingMedium) -> tuple[CheckKind, ...]:
    """care-rules.md section 1 rule 1: the check kinds that belong to a growing medium."""
    if medium in (GrowingMedium.soil, GrowingMedium.unknown):
        return SOIL_KINDS
    if medium is GrowingMedium.bark:
        return (CheckKind.bark_weight,)
    if medium is GrowingMedium.clay_pebbles_reservoir:
        return (CheckKind.reservoir,)
    return ()


def meaning_of(kind: CheckKind, level: ReadingLevel) -> ReadingMeaning:
    for lvl, meaning in CHECK_LEVELS[kind]:
        if lvl is level:
            return meaning
    raise ValidationFailed("level", "not_for_check_kind")


def _check_sizes(values: Mapping[str, Any]) -> None:
    for name, maximum in (
        ("pot_diameter_cm", 200),
        ("pot_height_cm", 200),
        ("plant_height_cm", 1000),
    ):
        value = values.get(name)
        if value is not None and not (0 < value <= maximum):
            raise ValidationFailed(name, "out_of_range")


def _distance_to(room: Room, window: Window, point: tuple[float, float]) -> float:
    span = window_span(_frame(room), _wframe(window))
    (ax, ay), (bx, by) = span.start, span.end
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((point[0] - ax) * dx + (point[1] - ay) * dy) / (dx * dx + dy * dy)))
    return float(((point[0] - ax - t * dx) ** 2 + (point[1] - ay - t * dy) ** 2) ** 0.5)


def _nearest_pot_size(diameter: float) -> PotSize:
    return min(
        POT_DIAMETER_CM, key=lambda s: (abs(POT_DIAMETER_CM[s] - diameter), -POT_DIAMETER_CM[s])
    )


def round_half_up(value: float) -> int:
    return int(value + 0.5) if value >= 0 else -int(-value + 0.5)


def in_quiet_hours(at: time, start: time, end: time) -> bool:
    if start == end:
        return False
    return start <= at < end if start < end else at >= start or at < end


def _wrap(prefix: str, name: str, fn: Callable[..., Any]) -> Callable[..., Any]:
    if inspect.iscoroutinefunction(fn):

        @functools.wraps(fn)
        async def awrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
            self.s.enter(f"{prefix}.{name}")
            return await fn(self, *args, **kwargs)

        return awrapper

    @functools.wraps(fn)
    def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        self.s.enter(f"{prefix}.{name}")
        return fn(self, *args, **kwargs)

    return wrapper


def logged(prefix: str) -> Callable[[type[_C]], type[_C]]:
    """Class decorator: every public method logs its call and honours injected failures."""

    def decorate(cls: type[_C]) -> type[_C]:
        for name, fn in list(vars(cls).items()):
            if not name.startswith("_") and inspect.isfunction(fn):
                setattr(cls, name, _wrap(prefix, name, fn))
        return cls

    return decorate


@dataclass
class _InviteRow:
    invite: Invite
    code_hash: str
    used_by: MemberId | None = None
    revoked: bool = False


@dataclass(frozen=True)
class _Blob:
    original: bytes
    media_type: str
    width: int
    height: int


class FakeStore:
    """Every record of the services fakes, the clock, the event log and the injected failures."""

    def __init__(
        self, clock: Clock, *, default_time_zone: str = "UTC", admin_telegram_id: int = 100001
    ) -> None:
        self.clock = clock
        self.default_time_zone = default_time_zone
        self.admin_telegram_id = admin_telegram_id
        self.events: list[Event] = []
        self.calls: list[str] = []
        self._fail: dict[str, list[BaseException]] = {}
        self._unavailable: set[str] = set()
        self._ids: dict[str, int] = {}
        self.guard: CareGuard | None = None
        self.engine: Engine | None = None
        # users and household
        self.members: dict[MemberId, Member] = {}
        self.invites: dict[InviteId, _InviteRow] = {}
        self.settings = HouseholdSettings(
            care_round_time=HOUSEHOLD_DEFAULTS.care_round_time,
            evening_reminder_time=HOUSEHOLD_DEFAULTS.evening_reminder_time,
            quiet_hours_start=HOUSEHOLD_DEFAULTS.quiet_hours_start,
            quiet_hours_end=HOUSEHOLD_DEFAULTS.quiet_hours_end,
            routine_cutoff_time=HOUSEHOLD_DEFAULTS.routine_cutoff_time,
            evaluation_time=HOUSEHOLD_DEFAULTS.evaluation_time,
            preferred_care_days=HOUSEHOLD_DEFAULTS.preferred_care_days,
            quiet_week_note_on=HOUSEHOLD_DEFAULTS.quiet_week_note_on,
            plantnet_on=HOUSEHOLD_DEFAULTS.plantnet_on,
            art_on=HOUSEHOLD_DEFAULTS.art_on,
            spend_soft_threshold_usd=(
                None
                if HOUSEHOLD_DEFAULTS.spend_soft_threshold_usd is None
                else Decimal(str(HOUSEHOLD_DEFAULTS.spend_soft_threshold_usd))
            ),
            revision=1,
        )
        self.location: Location | None = None
        # inventory
        self.rooms: dict[RoomId, Room] = {}
        self.plants: dict[PlantId, Plant] = {}
        self.placements: dict[PlantId, list[Placement]] = {}
        self.facts: dict[PlantId, dict[LazyFact, FactState]] = {}
        # photos and messages
        self.attachments: dict[AttachmentId, Attachment] = {}
        self.blobs: dict[str, _Blob] = {}
        self.message_map: dict[tuple[int, int], PlantId] = {}
        # care
        self.care_entries: dict[CareEntryId, CareEntry] = {}
        self.readings: dict[ReadingId, Reading] = {}
        self.env_events: dict[EnvironmentEventId, EnvironmentEvent] = {}
        self.env_keys: set[str] = set()
        # health
        self.health_log: list[HealthLogEntry] = []
        self.symptoms: dict[SymptomId, Symptom] = {}
        self.growth: dict[GrowthEntryId, GrowthEntry] = {}
        self.growth_recorded_by: dict[GrowthEntryId, MemberId] = {}
        self.diagnoses: dict[DiagnosisId, Diagnosis] = {}
        self.comparisons: dict[ComparisonId, PhotoComparisonRecord] = {}
        self.notes: dict[NoteId, Note] = {}
        # tasks
        self.occurrences: dict[OccurrenceId, Occurrence] = {}
        self.idem: dict[str, OccurrenceId] = {}
        self.prior: dict[OccurrenceId, Occurrence] = {}
        self.ops: dict[str, Any] = {}
        self.batch_count = 0

    # -- test controls ---------------------------------------------------------------------------

    def fail_next(self, method: str, exc: BaseException) -> None:
        """The next call of "Class.method" raises exc (queued: several calls queue several)."""
        self._fail.setdefault(method, []).append(exc)

    def set_unavailable(self, prefix: str, on: bool = True) -> None:
        """While on, every method of the class named prefix (for example "Care") raises NotAvailable."""
        (self._unavailable.add if on else self._unavailable.discard)(prefix)

    def enter(self, name: str) -> None:
        self.calls.append(name)
        queue = self._fail.get(name)
        if queue:
            raise queue.pop(0)
        if name.split(".")[0] in self._unavailable:
            raise NotAvailable(UnavailableReason.service_unavailable)

    def events_of(self, kind: type[_E]) -> list[_E]:
        return [e for e in self.events if isinstance(e, kind)]

    # -- ids, time -------------------------------------------------------------------------------

    def next_id(self, kind: str) -> int:
        self._ids[kind] = self._ids.get(kind, 0) + 1
        return self._ids[kind]

    def now(self) -> datetime:
        return self.clock.now()

    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.location.time_zone if self.location else self.default_time_zone)

    def today(self) -> date:
        return local_date(self.now(), self.zone())

    def emit(self, event_cls: type[_E], /, **fields: Any) -> _E:
        event = event_cls(occurred_at=self.now(), **fields)
        self.events.append(event)
        return event

    def check_happened_at(self, value: datetime | None) -> datetime:
        now = self.now()
        if value is None:
            return now
        if value > now + FUTURE_SLACK:
            raise ValidationFailed("happened_at", "future")
        return value

    # -- lookups ---------------------------------------------------------------------------------

    def member(self, member_id: MemberId) -> Member:
        try:
            return self.members[member_id]
        except KeyError:
            raise NotFound("member", member_id) from None

    def member_by_tid(self, telegram_user_id: int) -> Member | None:
        for m in self.members.values():
            if m.telegram_user_id == telegram_user_id:
                return m
        return None

    def active_members(self) -> list[Member]:
        return [m for m in self.members.values() if m.removed_at is None]

    def admin_member(self) -> Member:
        for m in self.members.values():
            if m.role is Role.admin and m.removed_at is None:
                return m
        raise NotFound("member", "admin")

    def plant(self, plant_id: PlantId) -> Plant:
        try:
            return self.plants[plant_id]
        except KeyError:
            raise NotFound("plant", plant_id) from None

    def room(self, room_id: RoomId) -> Room:
        try:
            return self.rooms[room_id]
        except KeyError:
            raise NotFound("room", room_id) from None

    def occurrence(self, occurrence_id: OccurrenceId) -> Occurrence:
        try:
            return self.occurrences[occurrence_id]
        except KeyError:
            raise NotFound("occurrence", occurrence_id) from None

    def active_plants(self) -> list[Plant]:
        return [p for p in self.plants.values() if p.archived_at is None]

    def bump(self, plant_id: PlantId, bumped: set[PlantId]) -> int:
        """Raise the care-state revision once per call and plant (care-rules.md section 3)."""
        plant = self.plant(plant_id)
        if plant_id not in bumped:
            bumped.add(plant_id)
            plant = plant.model_copy(update={"care_state_revision": plant.care_state_revision + 1})
            self.plants[plant_id] = plant
        return plant.care_state_revision

    def revision_of(self, plant_id: PlantId) -> int:
        return self.plant(plant_id).care_state_revision

    def set_plant(self, plant_id: PlantId, **changes: Any) -> Plant:
        plant = self.plant(plant_id).model_copy(update=changes)
        self.plants[plant_id] = plant
        return plant

    def placed(self, plant_id: PlantId) -> Plant:
        """The plant with its current placement filled in."""
        rows = self.placements.get(plant_id, [])
        return self.plants[plant_id].model_copy(update={"placement": rows[-1] if rows else None})

    # -- occurrences: creation and resolution (no event; the calling method emits) ---------------

    def add_occurrence(self, new: NewOccurrence) -> Occurrence:
        existing = self.idem.get(new.idempotency_key)
        if existing is not None:
            return self.occurrences[existing]
        self.plant(new.plant_id)
        occ = Occurrence(
            id=OccurrenceId(self.next_id("occurrence")),
            plant_id=new.plant_id,
            kind=new.kind,
            origin=new.origin,
            state=TaskState.open,
            due_on=new.due_on,
            earliest_on=new.earliest_on,
            latest_on=new.latest_on,
            original_latest_on=new.latest_on,
            snoozed_until=None,
            source_ref=new.source_ref,
            observation=new.observation,
            payload=new.payload,
            issue_key=new.issue_key,
            predecessor_id=new.predecessor_id,
            created_at=self.now(),
            resolved_at=None,
            resolved_by=None,
            resolved_via=None,
            response=None,
            resolved_record=None,
            cancelled_by=None,
            cancel_reason=None,
            batch_id=None,
            claim=None,
        )
        self.occurrences[occ.id] = occ
        self.idem[new.idempotency_key] = occ.id
        return occ

    def resolve(
        self,
        occurrence_id: OccurrenceId,
        state: TaskState,
        via: ResolvedVia,
        by: MemberId | None,
        bumped: set[PlantId],
        *,
        response: TaskResponse | None = None,
        record: str | None = None,
        cancelled_by: MemberId | None = None,
        reason: str | None = None,
        batch_id: BatchId | None = None,
        observed: ObservationKind | None = None,
    ) -> Occurrence:
        old = self.occurrence(occurrence_id)
        self.prior[occurrence_id] = old
        claim = old.claim
        if claim is not None and claim.state is not ClaimState.released:
            claim = claim.model_copy(update={"state": ClaimState.released})
        new = old.model_copy(
            update={
                "state": state,
                "resolved_at": self.now(),
                "resolved_by": by,
                "resolved_via": via,
                "response": response,
                "resolved_record": record,
                "cancelled_by": cancelled_by,
                "cancel_reason": reason,
                "batch_id": batch_id,
                "claim": claim,
                # the answer rides in the payload; undo restores the prior row, which drops it
                **(
                    {}
                    if observed is None
                    else {"payload": {**(old.payload or {}), "observed": observed.value}}
                ),
            }
        )
        self.occurrences[occurrence_id] = new
        self.bump(old.plant_id, bumped)
        return new

    def release_claim_of(self, occurrence_id: OccurrenceId) -> bool:
        occ = self.occurrence(occurrence_id)
        if occ.claim is None or occ.claim.state is ClaimState.released:
            return False
        claim = occ.claim.model_copy(update={"state": ClaimState.released})
        self.occurrences[occurrence_id] = occ.model_copy(update={"claim": claim})
        return True

    def open_occurrences(self, plant_id: PlantId | None = None) -> list[Occurrence]:
        return [
            o
            for o in self.occurrences.values()
            if o.state in OPEN_STATES and (plant_id is None or o.plant_id == plant_id)
        ]

    def check_named(
        self, plant_id: PlantId, facts: set[LazyFact], occurrence_id: OccurrenceId
    ) -> Occurrence:
        """The named occurrence must be an open intake question of the plant asking for one of the facts (rule 9).

        Same checks, same order as the real intake hook; callers run it before they write anything.
        """
        occ = self.occurrence(occurrence_id)
        if occ.plant_id != plant_id or occ.kind is not TaskKind.intake_question:
            raise ValidationFailed("occurrence_id", "not_for_fact")
        if occ.state is not TaskState.open:
            raise Conflict("occurrence_not_open", current=occ)
        if (occ.payload or {}).get("fact") not in {f.value for f in facts}:
            raise ValidationFailed("occurrence_id", "not_for_fact")
        return occ

    def answer_fact(
        self,
        actor: Actor,
        plant_id: PlantId,
        fact: LazyFact,
        state: FactState,
        occurrence_id: OccurrenceId | None,
        bumped: set[PlantId],
    ) -> tuple[OccurrenceId, ...]:
        """Inventory rule 9: set the fact and resolve the intake question that asked for it."""
        target: Occurrence | None = None
        if occurrence_id is not None:
            target = self.check_named(plant_id, {fact}, occurrence_id)
        else:
            for occ in self.open_occurrences(plant_id):
                if (
                    occ.kind is TaskKind.intake_question
                    and (occ.payload or {}).get("fact") == fact.value
                ):
                    target = occ
                    break
        self.facts.setdefault(plant_id, {})[fact] = state
        if target is None or state not in (FactState.answered, FactState.unknown):
            return ()  # "skipped" and "asked" leave the question open
        self.resolve(
            target.id,
            TaskState.done,
            ResolvedVia.task,
            actor.member_id,
            bumped,
            response=TaskResponse.answered,
            record=f"fact:{fact.value}",
        )
        return (target.id,)

    # -- cycles ----------------------------------------------------------------------------------

    def cycle_waterings(self, plant_id: PlantId) -> list[CareEntry]:
        """Cycle-starting waterings (care-rules.md section 2.2), oldest first."""
        rows = [
            e
            for e in self.care_entries.values()
            if e.plant_id == plant_id
            and e.voided_at is None
            and not e.approximate
            and e.kind in WATERINGS
            and e.origin in CYCLE_ORIGINS
        ]
        return sorted(rows, key=lambda e: (e.happened_at, e.id))

    def live_readings(self, plant_id: PlantId) -> list[Reading]:
        rows = [r for r in self.readings.values() if r.plant_id == plant_id and r.voided_at is None]
        return sorted(rows, key=lambda r: (r.happened_at, r.id))

    def cycle_readings(self, plant_id: PlantId) -> tuple[CareEntry | None, list[Reading]]:
        """The current cycle's starting watering and its readings (rules 3 and 4)."""
        waterings = self.cycle_waterings(plant_id)
        readings = self.live_readings(plant_id)
        if not waterings:
            return None, readings
        start = waterings[-1]
        return start, [
            r
            for r in readings
            if r.happened_at > start.happened_at and r.recorded_at > start.recorded_at
        ]

    def new_batch_id(self) -> BatchId:
        self.batch_count += 1
        return BatchId(f"batch{self.batch_count:017d}")  # 22 characters, deterministic


def _need(
    actor: Actor, op: str, *, admin: bool = False, member: bool = False, system: bool = False
) -> None:
    """Role gate: raise PermissionDenied unless the actor's kind is one of those allowed."""
    allowed = (
        (admin and actor.kind is ActorKind.admin)
        or (member and actor.can_log_care)
        or (system and actor.kind is ActorKind.system)
    )
    if not allowed:
        raise PermissionDenied(op, actor.kind)


@logged("Users")
class FakeUsers:
    """Users. Controls: store.members, store.invites; codes are deterministic."""

    def __init__(self, store: FakeStore) -> None:
        self.s = store

    async def resolve(self, telegram_user_id: int) -> Actor:
        m = self.s.member_by_tid(telegram_user_id)
        if m is None or m.removed_at is not None:
            return STRANGER
        return member_actor(m.id, m.role)

    async def member(self, member_id: MemberId) -> Member:
        return self.s.member(member_id)

    async def member_by_telegram_id(self, telegram_user_id: int) -> Member | None:
        return self.s.member_by_tid(telegram_user_id)

    async def members(self, *, include_removed: bool = False) -> tuple[Member, ...]:
        rows = self.s.members.values() if include_removed else self.s.active_members()
        return tuple(sorted(rows, key=lambda m: m.id))

    async def admin(self) -> Member:
        return self.s.admin_member()

    async def ensure_admin(self, telegram_user_id: int) -> Member:
        s = self.s
        m = s.member_by_tid(telegram_user_id)
        if m is None:
            m = Member(
                id=MemberId(s.next_id("member")),
                telegram_user_id=telegram_user_id,
                display_name="Admin",
                role=Role.admin,
                care_messages_on=True,
                urgent_alerts_on=True,
                joined_at=s.now(),
                removed_at=None,
            )
            s.members[m.id] = m
            for other in list(s.members.values()):
                if other.id != m.id and other.role is Role.admin:
                    s.members[other.id] = other.model_copy(update={"role": Role.helper})
                    s.emit(ev.MemberUpdatedEvent, member_id=other.id)  # Users rule 3
            s.emit(ev.MemberJoinedEvent, member_id=m.id, role=Role.admin)
            return m
        if m.role is not Role.admin or m.removed_at is not None:
            m = m.model_copy(update={"role": Role.admin, "removed_at": None})
            s.members[m.id] = m
            for other in list(s.members.values()):
                if other.id != m.id and other.role is Role.admin:
                    s.members[other.id] = other.model_copy(update={"role": Role.helper})
                    s.emit(ev.MemberUpdatedEvent, member_id=other.id)  # Users rule 3
            s.emit(ev.MemberUpdatedEvent, member_id=m.id)
        return m

    async def touch_profile(self, telegram_user_id: int, display_name: str) -> None:
        m = self.s.member_by_tid(telegram_user_id)
        name = display_name[: limits.MEMBER_DISPLAY_NAME]
        if m is None or m.removed_at is not None or m.display_name == name:
            return
        self.s.members[m.id] = m.model_copy(update={"display_name": name})
        self.s.emit(ev.MemberUpdatedEvent, member_id=m.id)

    async def set_language(self, actor: Actor, language: Language) -> Member:
        _need(actor, "set_language", member=True)
        assert actor.member_id is not None
        m = self.s.member(actor.member_id)
        if m.language is not language:
            m = m.model_copy(update={"language": language})
            self.s.members[m.id] = m
            self.s.emit(ev.MemberUpdatedEvent, member_id=m.id)
        return m

    async def create_invite(self, actor: Actor) -> NewInvite:
        _need(actor, "create_invite", admin=True)
        s = self.s
        invite_id = InviteId(s.next_id("invite"))
        raw = hashlib.sha256(f"invite-{invite_id}".encode()).digest()[:24]
        code = base64.urlsafe_b64encode(raw).decode()
        assert actor.member_id is not None
        invite = Invite(
            id=invite_id,
            created_by=actor.member_id,
            created_at=s.now(),
            expires_at=s.now() + DEFAULTS.invite_ttl,
        )
        s.invites[invite_id] = _InviteRow(invite, hashlib.sha256(code.encode()).hexdigest())
        s.emit(ev.InviteCreatedEvent, invite_id=invite_id)
        return NewInvite(invite_id=invite_id, code=code, expires_at=invite.expires_at)

    async def pending_invites(self, actor: Actor) -> tuple[Invite, ...]:
        _need(actor, "pending_invites", admin=True)
        return tuple(
            row.invite
            for row in self.s.invites.values()
            if row.used_by is None and not row.revoked and row.invite.expires_at > self.s.now()
        )

    async def revoke_invite(self, actor: Actor, invite_id: InviteId) -> None:
        _need(actor, "revoke_invite", admin=True)
        row = self.s.invites.get(invite_id)
        if row is None:
            raise NotFound("invite", invite_id)
        if row.used_by is not None or row.revoked or row.invite.expires_at <= self.s.now():
            raise Refused("not_pending")
        row.revoked = True
        self.s.emit(ev.InviteRevokedEvent, invite_id=invite_id)

    async def redeem_invite(self, code: str, telegram_user_id: int, display_name: str) -> Member:
        s = self.s
        digest = hashlib.sha256(code.encode()).hexdigest()
        row = next((r for r in s.invites.values() if r.code_hash == digest), None)
        if row is None:
            raise Refused("unknown")
        if row.used_by is not None:
            raise Refused("used")
        if row.revoked:
            raise Refused("revoked")
        if row.invite.expires_at <= s.now():
            raise Refused("expired")
        existing = s.member_by_tid(telegram_user_id)
        if existing is not None and existing.removed_at is None:
            raise Refused("already_member")
        if len(display_name) > limits.MEMBER_DISPLAY_NAME:
            raise ValidationFailed("display_name", "too_long")
        if existing is None:
            member = Member(
                id=MemberId(s.next_id("member")),
                telegram_user_id=telegram_user_id,
                display_name=display_name,
                role=Role.helper,
                care_messages_on=True,
                urgent_alerts_on=True,
                joined_at=s.now(),
                removed_at=None,
            )
        else:  # a removed member rejoins: the same row, reactivated as a helper
            member = existing.model_copy(
                update={
                    "role": Role.helper,
                    "removed_at": None,
                    "display_name": display_name,
                    "joined_at": s.now(),
                }
            )
        s.members[member.id] = member
        row.used_by = member.id
        s.emit(ev.MemberJoinedEvent, member_id=member.id, role=Role.helper)
        return member

    async def remove_member(
        self, actor: Actor, member_id: MemberId, *, purge_conversations: bool
    ) -> None:
        _need(actor, "remove_member", admin=True)
        s = self.s
        m = s.member(member_id)
        if member_id == actor.member_id:
            raise Refused("self")
        if m.removed_at is not None:
            raise Refused("not_active")
        s.members[member_id] = m.model_copy(update={"removed_at": s.now()})
        released = tuple(
            o.id
            for o in sorted(s.occurrences.values(), key=lambda o: o.id)
            if o.claim is not None
            and o.claim.member_id == member_id
            and o.claim.state is not ClaimState.released
            and s.release_claim_of(o.id)
        )
        s.emit(
            ev.MemberRemovedEvent,
            member_id=member_id,
            telegram_user_id=m.telegram_user_id,
            purge_conversations=purge_conversations,
            released_occurrence_ids=released,
        )

    async def request_conversation_purge(self, actor: Actor, member_id: MemberId) -> None:
        _need(actor, "request_conversation_purge", admin=True)
        self.s.member(member_id)
        self.s.emit(ev.PurgeRequestedEvent, member_id=member_id)

    async def set_switches(
        self,
        actor: Actor,
        member_id: MemberId,
        *,
        care_messages: bool | None = None,
        urgent_alerts: bool | None = None,
    ) -> Member:
        _need(actor, "set_switches", admin=True, member=True)
        if actor.member_id != member_id:
            raise PermissionDenied("set_switches", actor.kind)
        m = self.s.member(member_id)
        changes: dict[str, Any] = {}
        if care_messages is not None:
            changes["care_messages_on"] = care_messages
        if urgent_alerts is not None:
            changes["urgent_alerts_on"] = urgent_alerts
        m = m.model_copy(update=changes)
        self.s.members[member_id] = m
        self.s.emit(
            ev.SwitchesChangedEvent,
            member_id=member_id,
            care_messages_on=m.care_messages_on,
            urgent_alerts_on=m.urgent_alerts_on,
        )
        return m

    async def recipients(self, switch: NudgeSwitch) -> tuple[Member, ...]:
        return tuple(
            m for m in sorted(self.s.active_members(), key=lambda m: m.id) if _on(m, switch)
        )

    async def is_eligible(self, member_id: MemberId, switch: NudgeSwitch) -> bool:
        m = self.s.members.get(member_id)
        return m is not None and m.removed_at is None and _on(m, switch)


def _on(m: Member, switch: NudgeSwitch) -> bool:
    if switch is NudgeSwitch.always_on:
        return m.role is Role.admin
    return m.care_messages_on if switch is NudgeSwitch.care_messages else m.urgent_alerts_on


_CLOCK_TIME_FIELDS = (
    "care_round_time",
    "evening_reminder_time",
    "quiet_hours_start",
    "quiet_hours_end",
    "routine_cutoff_time",
    "evaluation_time",
)


@logged("Household")
class FakeHousehold:
    """Household settings and location. Controls: store.settings, store.location."""

    def __init__(self, store: FakeStore) -> None:
        self.s = store

    async def settings(self) -> HouseholdSettings:
        return self.s.settings

    async def update_settings(self, actor: Actor, update: SettingsUpdate) -> HouseholdSettings:
        _need(actor, "update_settings", admin=True)
        old = self.s.settings
        values = {name: getattr(update, name) for name in update.model_fields_set}
        for name, value in values.items():  # the real service's field checks, in its order
            if value is None and name != "spend_soft_threshold_usd":
                raise ValidationFailed(name, "required")
            if name in _CLOCK_TIME_FIELDS and (
                value.tzinfo is not None or value.second or value.microsecond
            ):
                raise ValidationFailed(name, "not_a_clock_time")
            if name == "spend_soft_threshold_usd" and value is not None:
                try:
                    finite = Decimal(value).is_finite()
                except InvalidOperation:
                    finite = False
                if not finite:
                    raise ValidationFailed(name, "not_a_number")
        new = old.model_copy(update=values)
        self._validate(new)
        changed = tuple(sorted(n for n in values if getattr(old, n) != getattr(new, n)))
        if not changed:
            return old
        new = new.model_copy(update={"revision": old.revision + 1})
        self.s.settings = new
        self.s.emit(ev.SettingsChangedEvent, fields=changed, revision=new.revision)
        return new

    @staticmethod
    def _validate(v: HouseholdSettings) -> None:
        start, end = v.quiet_hours_start, v.quiet_hours_end
        checks: list[tuple[bool, str]] = [
            (in_quiet_hours(v.care_round_time, start, end), "care_round_in_quiet_hours"),
            (v.care_round_time >= v.routine_cutoff_time, "care_round_after_cutoff"),
            (in_quiet_hours(v.evening_reminder_time, start, end), "reminder_in_quiet_hours"),
            (v.evening_reminder_time >= v.routine_cutoff_time, "reminder_after_cutoff"),
            (in_quiet_hours(v.routine_cutoff_time, start, end), "cutoff_in_quiet_hours"),
            (v.evaluation_time >= v.care_round_time, "evaluation_not_before_care_round"),
            (
                any(not 1 <= d <= 7 for d in v.preferred_care_days)
                or list(v.preferred_care_days) != sorted(set(v.preferred_care_days)),
                "bad_weekday",
            ),
            (
                v.spend_soft_threshold_usd is not None and v.spend_soft_threshold_usd < 0,
                "negative_threshold",
            ),
        ]
        for failed, code in checks:
            if failed:
                raise Refused(code)

    async def location(self) -> Location | None:
        return self.s.location

    async def set_location(self, actor: Actor, candidate: GeocodeCandidate) -> Location:
        _need(actor, "set_location", admin=True)
        if not candidate.city.strip():
            raise ValidationFailed("city", "empty")
        if not -90 <= candidate.latitude <= 90:
            raise ValidationFailed("latitude", "out_of_range")
        if not -180 <= candidate.longitude <= 180:
            raise ValidationFailed("longitude", "out_of_range")
        try:
            ZoneInfo(candidate.time_zone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValidationFailed("time_zone", "unknown") from None
        loc = Location(
            id=LocationId(self.s.next_id("location")),
            city=candidate.city,
            region=candidate.region,
            country=candidate.country,
            latitude=round(candidate.latitude, 2),
            longitude=round(candidate.longitude, 2),
            elevation_m=candidate.elevation_m,
            time_zone=candidate.time_zone,
        )
        self.s.location = loc
        self.s.emit(ev.LocationChangedEvent, location_id=loc.id)
        return loc

    async def clear_location(self, actor: Actor) -> None:
        _need(actor, "clear_location", admin=True)
        if self.s.location is None:
            return
        self.s.location = None
        self.s.emit(ev.LocationChangedEvent, location_id=None)

    async def time_zone(self) -> str:
        return self.s.location.time_zone if self.s.location else self.s.default_time_zone

    async def setup_status(self) -> SetupStatus:
        s = self.s
        return SetupStatus(
            has_location=s.location is not None,
            has_room=bool(s.rooms),
            has_plant=bool(s.active_plants()),
            member_count=len(s.active_members()),
            pending_invites=sum(
                1
                for r in s.invites.values()
                if r.used_by is None and not r.revoked and r.invite.expires_at > s.now()
            ),
        )


def _frame(room: Room | RoomGeometry) -> RoomFrame:
    return RoomFrame(
        width_m=room.width_m,
        depth_m=room.depth_m,
        height_m=room.height_m,
        rotation_deg=room.rotation_deg,
    )


def _wframe(w: WindowInput | Window) -> WindowFrame:
    return WindowFrame(
        wall=w.wall,
        offset_m=w.offset_m,
        width_m=w.width_m,
        height_m=w.height_m,
        sill_m=w.sill_m,
        reveal_depth_m=w.reveal_depth_m,
    )


def _check_geometry(g: RoomGeometry, known_windows: set[WindowId]) -> None:
    """Services Inventory rule 1: the fit rule first, then the fields it leaves to Inventory."""
    validate_room_geometry(_frame(g), g.kind, [_wframe(w) for w in g.windows])
    if g.kind is RoomKind.outdoor and g.outdoor is None:
        raise ValidationFailed("outdoor", "required")
    if g.kind is RoomKind.indoor and g.outdoor is not None:
        raise ValidationFailed("outdoor", "not_allowed")
    for i, w in enumerate(g.windows):
        if not 0 < w.glazed_fraction <= 1:
            raise ValidationFailed(f"windows[{i}].glazed_fraction", "out_of_range")
        elevations = w.obstruction.elevations_deg
        if len(elevations) != 24:
            raise ValidationFailed(f"windows[{i}].obstruction", "wrong_length")
        if any(not 0 <= e <= 90 for e in elevations):
            raise ValidationFailed(f"windows[{i}].obstruction", "out_of_range")
        if w.overhang is not None:
            if w.overhang.depth_m <= 0:
                raise ValidationFailed(f"windows[{i}].overhang.depth_m", "out_of_range")
            if not 0 < w.overhang.height_m <= g.height_m:
                raise ValidationFailed(f"windows[{i}].overhang.height_m", "out_of_range")
    if g.outdoor is not None:
        for name in ("slab_height_m", "slab_depth_m", "railing_height_m", "railing_distance_m"):
            if getattr(g.outdoor, name) <= 0:
                raise ValidationFailed(f"outdoor.{name}", "out_of_range")
    for i, w in enumerate(g.windows):
        if w.id is not None and w.id not in known_windows:
            raise ValidationFailed(f"windows[{i}].id", "unknown_window")


def _distance_to_segment(
    p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]
) -> float:
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / length2))
    return float(((p[0] - ax - t * dx) ** 2 + (p[1] - ay - t * dy) ** 2) ** 0.5)


@logged("Inventory")
class FakeInventory:
    """Rooms, plants, placements and lazy facts. Controls: store.rooms, store.plants, store.facts."""

    def __init__(self, store: FakeStore) -> None:
        self.s = store

    # -- rooms -----------------------------------------------------------------------------------

    async def rooms(self) -> tuple[Room, ...]:
        return tuple(sorted(self.s.rooms.values(), key=lambda r: r.id))

    async def room(self, room_id: RoomId) -> Room:
        return self.s.room(room_id)

    def _build_room(self, room_id: RoomId, g: RoomGeometry, revision: int) -> Room:
        windows: list[Window] = []
        existing = {w.id: w for r in self.s.rooms.values() if r.id == room_id for w in r.windows}
        for w in g.windows:
            wid = (
                w.id
                if w.id is not None and w.id in existing
                else WindowId(self.s.next_id("window"))
            )
            spec = w.model_dump(exclude={"id"})
            windows.append(Window(id=wid, room_id=room_id, **spec))
        return Room(
            id=room_id,
            name=g.name,
            kind=g.kind,
            width_m=g.width_m,
            depth_m=g.depth_m,
            height_m=g.height_m,
            rotation_deg=g.rotation_deg,
            wall_reflectance=g.wall_reflectance,
            outdoor=g.outdoor,
            windows=tuple(windows),
            revision=revision,
        )

    def _check_name(self, name: str) -> None:
        if not name.strip():
            raise ValidationFailed("name", "empty")
        if len(name) > limits.ROOM_NAME:
            raise ValidationFailed("name", "too_long")

    async def create_room(self, actor: Actor, geometry: RoomGeometry) -> Room:
        _need(actor, "create_room", admin=True)
        self._check_name(geometry.name)
        _check_geometry(geometry, set())
        room = self._build_room(RoomId(self.s.next_id("room")), geometry, 1)
        self.s.rooms[room.id] = room
        self.s.emit(ev.RoomCreatedEvent, room_id=room.id)
        return room

    async def quick_room(
        self,
        actor: Actor,
        name: str,
        facing: Compass8,
        *,
        size: RoomSizePreset = RoomSizePreset.medium,
        window: WindowSizePreset,
        obstruction: ObstructionPreset,
    ) -> Room:
        _need(actor, "quick_room", admin=True)
        rotation = COMPASS8_AZIMUTH[facing]
        sz = ROOM_SIZES[size]
        ws = WINDOW_SIZES[window]
        spec = WindowInput(
            wall=Wall.A,
            offset_m=(sz.width_m - ws.width_m) / 2,
            width_m=ws.width_m,
            height_m=ws.height_m,
            sill_m=ws.sill_m,
            obstruction=ObstructionProfile(
                elevations_deg=obstruction_profile(obstruction, rotation, Wall.A)
            ),
        )
        geometry = RoomGeometry(
            name=name,
            kind=RoomKind.indoor,
            width_m=sz.width_m,
            depth_m=sz.depth_m,
            height_m=sz.height_m,
            rotation_deg=rotation,
            windows=(spec,),
        )
        return await self.create_room(actor, geometry)

    async def quick_outdoor(
        self, actor: Actor, name: str, facing: Compass8, slab_above: bool, railing: Railing
    ) -> Room:
        _need(actor, "quick_outdoor", admin=True)
        size = QUICK_OUTDOOR_SIZE
        geometry = RoomGeometry(
            name=name,
            kind=RoomKind.outdoor,
            width_m=size.width_m,
            depth_m=size.depth_m,
            height_m=size.height_m,
            rotation_deg=COMPASS8_AZIMUTH[facing],
            outdoor=OutdoorSetup(slab_above=slab_above, railing=railing),
        )
        return await self.create_room(actor, geometry)

    async def save_room(
        self, actor: Actor, room_id: RoomId, expected_revision: int, geometry: RoomGeometry
    ) -> Room:
        _need(actor, "save_room", admin=True)
        old = self.s.room(room_id)
        if old.revision != expected_revision:
            raise Conflict("room_revision", current=old)
        self._check_name(geometry.name)
        _check_geometry(geometry, {w.id for w in old.windows})
        new = self._build_room(room_id, geometry, old.revision + 1)
        removed = tuple(
            sorted(w.id for w in old.windows if w.id not in {x.id for x in new.windows})
        )
        self.s.rooms[room_id] = new
        for rows in self.s.placements.values():
            for i, p in enumerate(rows):
                if p.window_id in removed:
                    rows[i] = p.model_copy(update={"window_id": None})
        self.s.emit(
            ev.RoomChangedEvent, room_id=room_id, revision=new.revision, removed_window_ids=removed
        )
        return new

    # -- plants ----------------------------------------------------------------------------------

    async def plants(
        self, *, room_id: RoomId | None = None, include_archived: bool = False
    ) -> tuple[Plant, ...]:
        rows = [
            self.s.placed(p.id)
            for p in self.s.plants.values()
            if (include_archived or p.archived_at is None)
        ]
        if room_id is not None:
            rows = [p for p in rows if p.placement is not None and p.placement.room_id == room_id]

        def key(p: Plant) -> tuple[str, str, int]:
            name = self.s.rooms[p.placement.room_id].name if p.placement else ""
            return (name, p.nickname, p.id)

        return tuple(sorted(rows, key=key))

    async def plant(self, plant_id: PlantId) -> Plant:
        self.s.plant(plant_id)
        return self.s.placed(plant_id)

    async def plants_in_room(self, room_id: RoomId) -> tuple[Plant, ...]:
        return await self.plants(room_id=room_id)

    async def create_plant(self, actor: Actor, new: NewPlant) -> Plant:
        _need(actor, "create_plant", admin=True, member=True)
        s = self.s
        room = s.room(new.room_id)
        assert actor.member_id is not None
        plant_id = PlantId(s.next_id("plant"))
        nickname = new.nickname or new.species_name or f"Plant {plant_id}"
        if len(nickname) > limits.PLANT_NICKNAME:
            raise ValidationFailed("nickname", "too_long")
        outdoor = room.kind is RoomKind.outdoor
        _check_sizes(new.model_dump())
        pot_size = new.pot_size
        if new.pot_diameter_cm is not None and "pot_size" not in new.model_fields_set:
            pot_size = _nearest_pot_size(new.pot_diameter_cm)
        plant = Plant(
            id=plant_id,
            nickname=nickname,
            species_key=new.species_key,
            species_name=new.species_name,
            species_confidence=new.species_confidence,
            species_confirmed=False,
            medium=new.medium,
            pot_size=pot_size,
            pot_diameter_cm=new.pot_diameter_cm,
            pot_height_cm=new.pot_height_cm,
            pot_material=new.pot_material,
            drainage=new.drainage,
            saucer=None,
            plant_height_cm=None,
            near_radiator=new.near_radiator,
            outdoor=outdoor,
            rain_exposed=new.rain_exposed,
            status=PlantStatus.healthy,
            new_to_home_on=new.new_to_home_on,
            added_by=actor.member_id,
            added_at=s.now(),
            archived_at=None,
            revision=1,
            care_state_revision=0,
            placement=None,
        )
        s.plants[plant_id] = plant
        # services.md Inventory rule 2: a fact the new plant already carries is answered
        given: set[LazyFact] = set()
        if new.medium is not GrowingMedium.unknown:
            given.add(LazyFact.medium)
        if (
            pot_size is not PotSize.unknown
            or new.pot_material.value != "unknown"
            or new.drainage.value != "unknown"
            or new.pot_diameter_cm is not None
            or new.pot_height_cm is not None
        ):
            given.add(LazyFact.pot)
        if new.new_to_home_on is not None:
            given.add(LazyFact.new_to_home)
        s.facts[plant_id] = {f: FactState.answered for f in LAZY_FACT_ORDER if f in given}
        placement = Placement(
            id=PlacementId(s.next_id("placement")),
            plant_id=plant_id,
            room_id=room.id,
            x_m=room.width_m / 2 if outdoor else None,
            y_m=OUTDOOR_FIRST_PLACEMENT_Y_M if outdoor else None,
            canopy_height_m=OUTDOOR_FIRST_PLACEMENT_CANOPY_M
            if outdoor
            else DEFAULT_CANOPY_HEIGHT_M,
            height_preset=HeightPreset.floor if outdoor else HeightPreset.table,
            height_source=HeightSource.default,
            canopy_width_m=None,
            window_id=None,
            spot_distance=None,
            spot_side=None,
            effective_from=s.now(),
            recorded_at=s.now(),
        )
        s.placements[plant_id] = [placement]
        s.emit(ev.PlantCreatedEvent, plant_id=plant_id, room_id=room.id, added_by=actor.member_id)
        return s.placed(plant_id)

    async def last_plant_defaults(self, member_id: MemberId) -> PlantDefaults | None:
        mine = [p for p in self.s.plants.values() if p.added_by == member_id]
        if not mine:
            return None
        p = max(mine, key=lambda p: p.id)
        placement = self.s.placements[p.id][-1]
        return PlantDefaults(
            room_id=placement.room_id,
            medium=p.medium,
            pot_size=p.pot_size,
            pot_diameter_cm=p.pot_diameter_cm,
            pot_height_cm=p.pot_height_cm,
            pot_material=p.pot_material,
            drainage=p.drainage,
        )

    def _may_edit(
        self,
        actor: Actor,
        plant: Plant,
        op: str,
        *,
        facts: set[LazyFact] | None = None,
        occurrence_id: OccurrenceId | None = None,
    ) -> None:
        if actor.kind is ActorKind.admin:
            return
        if actor.kind is ActorKind.helper:
            if self._adder_window(actor, plant):
                return
            if occurrence_id is not None and facts:
                occ = self.s.occurrences.get(occurrence_id)
                if (
                    occ is not None
                    and occ.plant_id == plant.id
                    and occ.kind is TaskKind.intake_question
                    and occ.state is TaskState.open
                    and (occ.payload or {}).get("fact") in {f.value for f in facts}
                ):
                    return
        raise PermissionDenied(op, actor.kind)

    def _adder_window(self, actor: Actor, plant: Plant) -> bool:
        return (
            actor.member_id == plant.added_by
            and self.s.now() - plant.added_at <= DEFAULTS.adder_edit_window
        )

    async def update_facts(
        self,
        actor: Actor,
        plant_id: PlantId,
        update: PlantFactsUpdate,
        *,
        occurrence_id: OccurrenceId | None = None,
    ) -> Plant:
        s = self.s
        plant = s.plant(plant_id)
        fields = sorted(update.model_fields_set)
        fact_of = {
            "medium": LazyFact.medium,
            "pot_size": LazyFact.pot,
            "pot_diameter_cm": LazyFact.pot,
            "pot_height_cm": LazyFact.pot,
            "pot_material": LazyFact.pot,
            "drainage": LazyFact.pot,
            "saucer": LazyFact.pot,
            "new_to_home_on": LazyFact.new_to_home,
        }
        facts = {fact_of[f] for f in fields if f in fact_of}
        # an intake question grants only the fields of its own fact (rule 3)
        grant = facts if all(f in fact_of for f in fields) else set()
        self._may_edit(actor, plant, "update_facts", facts=grant, occurrence_id=occurrence_id)
        values = {f: getattr(update, f) for f in fields}
        for key in (  # the real service's order: required, nickname, sizes
            "medium",
            "pot_size",
            "pot_material",
            "drainage",
            "near_radiator",
            "rain_exposed",
        ):
            if key in values and values[key] is None:
                raise ValidationFailed(key, "required")
        nickname = values.get("nickname")
        if "nickname" in values and (nickname is None or not nickname.strip()):
            raise ValidationFailed("nickname", "empty")
        if nickname is not None and len(nickname.strip()) > limits.PLANT_NICKNAME:
            raise ValidationFailed("nickname", "too_long")
        _check_sizes(values)
        if occurrence_id is not None:
            s.check_named(plant_id, facts, occurrence_id)  # before any write: the call is atomic
        if values.get("pot_diameter_cm") is not None and "pot_size" not in values:
            values["pot_size"] = _nearest_pot_size(values["pot_diameter_cm"])
            values = dict(sorted(values.items()))
        if (  # an explicit size word wins over a typed diameter that points to another size
            values.get("pot_size") is not None
            and "pot_diameter_cm" not in values
            and plant.pot_diameter_cm is not None
            and _nearest_pot_size(plant.pot_diameter_cm) is not values["pot_size"]
        ):
            values["pot_diameter_cm"] = None
            values.setdefault("pot_height_cm", None)
            values = dict(sorted(values.items()))
        if "nickname" in values:
            values["nickname"] = values["nickname"].strip()
        changed = [k for k, v in values.items() if getattr(plant, k) != v]
        s.set_plant(plant_id, **values)
        facts_before = dict(s.facts.get(plant_id, {}))
        bumped: set[PlantId] = set()
        resolved: list[OccurrenceId] = []
        for fact in LAZY_FACT_ORDER:
            if fact in facts:
                oid = (
                    occurrence_id
                    if occurrence_id is not None and fact in self._occ_facts(occurrence_id)
                    else None
                )
                resolved.extend(
                    s.answer_fact(actor, plant_id, fact, FactState.answered, oid, bumped)
                )
        if changed or resolved or s.facts.get(plant_id, {}) != facts_before:
            s.emit(
                ev.PlantFactsChangedEvent,
                plant_id=plant_id,
                fields=tuple(changed),
                resolved_occurrence_ids=tuple(resolved),
            )
        if {"plant_height_cm", "pot_height_cm", "pot_diameter_cm", "pot_size"} & set(changed):
            current = s.placements[plant_id][-1]
            at = None if current.x_m is None or current.y_m is None else (current.x_m, current.y_m)
            stand = self._stand_height(
                s.room(current.room_id),
                s.plant(plant_id),
                current.height_preset,
                current.height_source,
                current.window_id,
                at,
                cleared="plant_height_cm" in changed and values["plant_height_cm"] is None,
            )
            if stand is not None and abs(stand - current.canopy_height_m) > 1e-9:
                added = self._append_placement(plant_id, canopy_height_m=stand)
                self._placement_event(plant_id, added, current.room_id, ())
        return s.placed(plant_id)

    def _occ_facts(self, occurrence_id: OccurrenceId) -> set[LazyFact]:
        occ = self.s.occurrence(occurrence_id)
        value = (occ.payload or {}).get("fact")
        return {LazyFact(value)} if value else set()

    async def set_species(
        self,
        actor: Actor,
        plant_id: PlantId,
        species_key: SpeciesKey | None,
        species_name: str | None,
        confidence: float | None,
        *,
        confirmed: bool = False,
    ) -> Plant:
        plant = self.s.plant(plant_id)
        if actor.kind is not ActorKind.system:
            self._may_edit_species(actor, plant)
        previous = plant.species_key
        self.s.set_plant(
            plant_id,
            species_key=species_key,
            species_name=species_name,
            species_confidence=confidence,
            species_confirmed=confirmed,
            revision=plant.revision + 1,
        )
        self.s.emit(
            ev.SpeciesSetEvent,
            plant_id=plant_id,
            species_key=species_key,
            previous_key=previous,
            confirmed=confirmed,
        )
        return self.s.placed(plant_id)

    def _may_edit_species(self, actor: Actor, plant: Plant) -> None:
        if actor.kind is ActorKind.admin or (
            actor.kind is ActorKind.helper and self._adder_window(actor, plant)
        ):
            return
        raise PermissionDenied("set_species", actor.kind)

    def _append_placement(self, plant_id: PlantId, **changes: Any) -> Placement:
        s = self.s
        current = s.placements[plant_id][-1]
        new = current.model_copy(
            update={
                "id": PlacementId(s.next_id("placement")),
                "effective_from": s.now(),
                "recorded_at": s.now(),
                **changes,
            }
        )
        s.placements[plant_id].append(new)
        s.set_plant(plant_id, revision=s.plant(plant_id).revision + 1)
        return new

    def _placement_event(
        self,
        plant_id: PlantId,
        placement: Placement,
        previous_room: RoomId,
        resolved: tuple[OccurrenceId, ...],
    ) -> None:
        self.s.emit(
            ev.PlacementChangedEvent,
            plant_id=plant_id,
            placement_id=placement.id,
            room_id=placement.room_id,
            previous_room_id=previous_room,
            outdoor=self.s.room(placement.room_id).kind is RoomKind.outdoor,
            effective_from=placement.effective_from,
            resolved_occurrence_ids=resolved,
        )

    async def set_spot(
        self,
        actor: Actor,
        plant_id: PlantId,
        window_id: WindowId | None,
        distance: SpotDistance,
        side: SpotSide,
        *,
        occurrence_id: OccurrenceId | None = None,
    ) -> Placement:
        s = self.s
        plant = s.plant(plant_id)
        self._may_edit(actor, plant, "set_spot", facts={LazyFact.spot}, occurrence_id=occurrence_id)
        current = s.placements[plant_id][-1]
        room = s.room(current.room_id)
        changes: dict[str, Any] = {
            "window_id": window_id,
            "spot_distance": distance,
            "spot_side": side,
        }
        if window_id is not None:
            window = next((w for w in room.windows if w.id == window_id), None)
            if window is None:
                raise ValidationFailed("window_id", "unknown_window")
            frame = _frame(room)
            span = window_span(frame, _wframe(window))
            mid = ((span.start[0] + span.end[0]) / 2, (span.start[1] + span.end[1]) / 2)
            nx, ny = span.outward_normal
            rx, ry = right_when_facing(window.wall)
            lateral = {SpotSide.left: -1.0, SpotSide.centre: 0.0, SpotSide.right: 1.0}[side] * (
                window.width_m / 2 + SPOT_SIDE_EXTRA_M
            )
            d = SPOT_DISTANCE_M[distance]
            margin = SPOT_FLOOR_MARGIN_M
            x = min(max(mid[0] - nx * d + rx * lateral, margin), room.width_m - margin)
            y = min(max(mid[1] - ny * d + ry * lateral, margin), room.depth_m - margin)
            x, y = round(x, 3), round(y, 3)
            stand = self._stand_height(
                room, plant, current.height_preset, current.height_source, window_id, (x, y)
            )
            validate_position(frame, x, y, current.canopy_height_m if stand is None else stand)
            changes.update(x_m=x, y_m=y)
            if stand is not None:
                changes["canopy_height_m"] = stand
        else:
            at = None if current.x_m is None or current.y_m is None else (current.x_m, current.y_m)
            stand = self._stand_height(
                room, plant, current.height_preset, current.height_source, None, at
            )
            if stand is not None:
                changes["canopy_height_m"] = stand
        if occurrence_id is not None:
            s.check_named(plant_id, {LazyFact.spot}, occurrence_id)  # before any write
        placement = self._append_placement(plant_id, **changes)
        bumped: set[PlantId] = set()
        resolved = s.answer_fact(
            actor, plant_id, LazyFact.spot, FactState.answered, occurrence_id, bumped
        )
        self._placement_event(plant_id, placement, current.room_id, resolved)
        return placement

    async def set_height(
        self,
        actor: Actor,
        plant_id: PlantId,
        preset: HeightPreset,
        exact_m: float | None = None,
        *,
        canopy_width_m: float | None = None,
        occurrence_id: OccurrenceId | None = None,
    ) -> Placement:
        s = self.s
        plant = s.plant(plant_id)
        self._may_edit(
            actor, plant, "set_height", facts={LazyFact.height}, occurrence_id=occurrence_id
        )
        current = s.placements[plant_id][-1]
        room = s.room(current.room_id)
        source = HeightSource.entered if preset is HeightPreset.exact else HeightSource.preset
        at = None if current.x_m is None or current.y_m is None else (current.x_m, current.y_m)
        height = self._stand_height(room, plant, preset, source, current.window_id, at)
        if height is None:
            height = self._preset_height(
                room, preset, exact_m, window_id=current.window_id, position=at
            )
        if canopy_width_m is not None and not (
            canopy_width_m > 0 and math.isfinite(canopy_width_m)
        ):
            raise ValidationFailed("canopy_width_m", "out_of_range")
        if current.x_m is not None and current.y_m is not None:
            validate_position(_frame(room), current.x_m, current.y_m, height)
        changes: dict[str, Any] = {
            "canopy_height_m": height,
            "height_preset": preset,
            "height_source": source,
        }
        if canopy_width_m is not None:
            changes["canopy_width_m"] = canopy_width_m
        if occurrence_id is not None:
            s.check_named(plant_id, {LazyFact.height}, occurrence_id)  # before any write
        placement = self._append_placement(plant_id, **changes)
        bumped: set[PlantId] = set()
        resolved = s.answer_fact(
            actor, plant_id, LazyFact.height, FactState.answered, occurrence_id, bumped
        )
        self._placement_event(plant_id, placement, current.room_id, resolved)
        return placement

    def _stand_height(
        self,
        room: Room,
        plant: Plant,
        preset: HeightPreset,
        source: HeightSource,
        window_id: WindowId | None,
        position: tuple[float, float] | None,
        *,
        cleared: bool = False,
    ) -> float | None:
        """Canopy height from the plant's own height (Inventory rule 5); None when it does not
        apply. `cleared`: the plant height was just cleared, so the preset's own height applies."""
        if (
            (plant.plant_height_cm is None and not cleared)
            or preset is HeightPreset.exact
            or source is HeightSource.default
        ):
            return None
        if preset is HeightPreset.sill:
            surface = self._sill_surface(room, window_id, position)
        else:
            surface = STAND_SURFACE_M[preset]
        if plant.plant_height_cm is None:
            return (
                surface + SILL_PRESET_ABOVE_SILL_M
                if preset is HeightPreset.sill
                else HEIGHT_PRESET_M[preset]
            )
        pot_cm = (
            plant.pot_height_cm
            or plant.pot_diameter_cm
            or POT_DIAMETER_CM.get(plant.pot_size, DEFAULT_POT_HEIGHT_CM)
        )
        return min(round(surface + pot_cm / 100 + plant.plant_height_cm / 200, 2), room.height_m)

    @staticmethod
    def _sill_surface(
        room: Room, window_id: WindowId | None, position: tuple[float, float] | None
    ) -> float:
        """The sill of the window the plant stands at: the nearest one when only the position is known, else the lowest."""
        window = next((w for w in room.windows if w.id == window_id), None)
        if window is None and room.windows:
            if position is None:
                window = min(room.windows, key=lambda w: (w.sill_m, w.id))
            else:
                window = min(room.windows, key=lambda w: (_distance_to(room, w, position), w.id))
        return window.sill_m if window is not None else SILL_PRESET_NO_WINDOW_SILL_M

    def _preset_height(
        self,
        room: Room,
        preset: HeightPreset,
        exact_m: float | None,
        *,
        field: str = "exact_m",
        window_id: WindowId | None = None,
        position: tuple[float, float] | None = None,
    ) -> float:
        if preset is HeightPreset.exact:
            if exact_m is None or not exact_m > 0:
                raise ValidationFailed(field, "out_of_range")
            return exact_m
        if preset is HeightPreset.sill:
            return self._sill_surface(room, window_id, position) + SILL_PRESET_ABOVE_SILL_M
        return HEIGHT_PRESET_M[preset]

    async def place(self, actor: Actor, plant_id: PlantId, placement: PlacementInput) -> Placement:
        _need(actor, "place", admin=True)
        if (placement.x_m is None) != (placement.y_m is None):
            raise ValidationFailed("x_m" if placement.x_m is None else "y_m", "incomplete")
        if placement.canopy_width_m is not None and not (
            placement.canopy_width_m > 0 and math.isfinite(placement.canopy_width_m)
        ):
            raise ValidationFailed("canopy_width_m", "out_of_range")
        s = self.s
        plant = s.plant(plant_id)
        current = s.placements[plant_id][-1]
        room = s.room(placement.room_id)
        preset, source = placement.height_preset, HeightSource.preset
        at = (
            None
            if placement.x_m is None or placement.y_m is None
            else (placement.x_m, placement.y_m)
        )
        if preset is None:  # keep preset and source; the height only follows the plant's height
            preset, source = current.height_preset, current.height_source
            stand = self._stand_height(room, plant, preset, source, None, at)
            height = current.canopy_height_m if stand is None else stand
        else:
            if preset is HeightPreset.exact:
                source = HeightSource.entered
            stand = self._stand_height(room, plant, preset, source, None, at)
            height = (
                stand
                if stand is not None
                else self._preset_height(
                    room, preset, placement.canopy_height_m, field="canopy_height_m", position=at
                )
            )
        if placement.x_m is not None and placement.y_m is not None:
            validate_position(_frame(room), placement.x_m, placement.y_m, height)
        when = placement.effective_from or s.now()
        if when > s.now() + FUTURE_SLACK:
            raise ValidationFailed("effective_from", "future")
        if when < current.effective_from:
            raise ValidationFailed("effective_from", "before_current")
        new = Placement(
            id=PlacementId(s.next_id("placement")),
            plant_id=plant_id,
            room_id=room.id,
            x_m=placement.x_m,
            y_m=placement.y_m,
            canopy_height_m=height,
            height_preset=preset,
            height_source=source,
            canopy_width_m=placement.canopy_width_m  # the width belongs to the plant: carried over
            if placement.canopy_width_m is not None
            else current.canopy_width_m,
            window_id=None,
            spot_distance=None,
            spot_side=None,
            effective_from=when,
            recorded_at=s.now(),
        )
        s.placements[plant_id].append(new)
        s.set_plant(
            plant_id,
            revision=s.plant(plant_id).revision + 1,
            outdoor=room.kind is RoomKind.outdoor,
        )
        self._placement_event(plant_id, new, current.room_id, ())
        return new

    async def placement_at(self, plant_id: PlantId, at: datetime) -> Placement | None:
        self.s.plant(plant_id)
        rows = [p for p in self.s.placements[plant_id] if p.effective_from <= at]
        return rows[-1] if rows else None

    async def placements(
        self, plant_id: PlantId, *, since: datetime | None = None
    ) -> tuple[Placement, ...]:
        self.s.plant(plant_id)
        rows = self.s.placements[plant_id]
        if since is None:
            return tuple(rows)
        out = []
        for i, p in enumerate(rows):
            end = rows[i + 1].effective_from if i + 1 < len(rows) else None
            if end is None or end > since:
                out.append(p)
        return tuple(out)

    async def room_placements(
        self, room_id: RoomId, *, since: datetime | None = None
    ) -> tuple[Placement, ...]:
        self.s.room(room_id)
        out: list[Placement] = []
        for rows in self.s.placements.values():
            for i, p in enumerate(rows):
                if p.room_id != room_id:
                    continue
                end = rows[i + 1].effective_from if i + 1 < len(rows) else None
                if since is None or p.effective_from >= since or end is None or end > since:
                    out.append(p)
        return tuple(sorted(out, key=lambda p: (p.effective_from, p.id), reverse=True))

    async def neighbours(self, plant_id: PlantId, radius_m: float) -> tuple[PlantId, ...]:
        s = self.s
        me = s.placements[s.plant(plant_id).id][-1]
        if me.x_m is None or me.y_m is None:
            return ()
        out = []
        for p in s.active_plants():
            if p.id == plant_id:
                continue
            other = s.placements[p.id][-1]
            if other.room_id != me.room_id or other.x_m is None or other.y_m is None:
                continue
            if ((other.x_m - me.x_m) ** 2 + (other.y_m - me.y_m) ** 2) ** 0.5 <= radius_m:
                out.append(p.id)
        return tuple(sorted(out))

    async def nearest_windows(self, plant_id: PlantId) -> tuple[WindowDistance, ...]:
        s = self.s
        me = s.placements[s.plant(plant_id).id][-1]
        room = s.room(me.room_id)
        if room.kind is RoomKind.outdoor or me.x_m is None or me.y_m is None:
            return ()
        frame = _frame(room)
        rows = []
        for w in room.windows:
            span = window_span(frame, _wframe(w))
            d = _distance_to_segment((me.x_m, me.y_m), span.start, span.end)
            rows.append(
                WindowDistance(
                    window_id=w.id,
                    room_id=room.id,
                    distance_m=d,
                    opens_for_airing=w.opens_for_airing,
                )
            )
        return tuple(sorted(rows, key=lambda r: (r.distance_m, r.window_id)))

    async def archive(self, actor: Actor, plant_id: PlantId) -> Plant:
        _need(actor, "archive", admin=True)
        s = self.s
        plant = s.plant(plant_id)
        bumped: set[PlantId] = set()
        cancelled = []
        for occ in sorted(s.open_occurrences(plant_id), key=lambda o: o.id):
            s.resolve(
                occ.id, TaskState.cancelled, ResolvedVia.system, None, bumped, reason="archived"
            )
            cancelled.append(occ.id)
        s.set_plant(plant_id, archived_at=s.now(), revision=plant.revision + 1)
        s.emit(ev.PlantArchivedEvent, plant_id=plant_id, cancelled_occurrence_ids=tuple(cancelled))
        return s.placed(plant_id)

    async def restore(self, actor: Actor, plant_id: PlantId) -> Plant:
        _need(actor, "restore", admin=True)
        plant = self.s.plant(plant_id)
        self.s.set_plant(plant_id, archived_at=None, revision=plant.revision + 1)
        self.s.emit(ev.PlantRestoredEvent, plant_id=plant_id)
        return self.s.placed(plant_id)

    async def purge(self, actor: Actor, plant_id: PlantId) -> None:
        _need(actor, "purge", admin=True)
        s = self.s
        s.plant(plant_id)
        tables: list[dict[Any, Any]] = [
            s.occurrences,
            s.care_entries,
            s.readings,
            s.env_events,
            s.symptoms,
            s.growth,
            s.diagnoses,
            s.comparisons,
            s.notes,
        ]
        for table in tables:
            for key in [k for k, v in table.items() if v.plant_id == plant_id]:
                del table[key]
        s.health_log = [h for h in s.health_log if h.plant_id != plant_id]
        used_by_others = {a.blob_hash for a in s.attachments.values() if a.plant_id != plant_id}
        gone: set[str] = set()
        for aid in [a.id for a in s.attachments.values() if a.plant_id == plant_id]:
            blob_hash = s.attachments.pop(aid).blob_hash
            if blob_hash not in used_by_others and blob_hash in s.blobs:
                gone.update(_copy_hashes(s.blobs.pop(blob_hash), blob_hash))
        for key2 in [k for k, v in s.message_map.items() if v == plant_id]:
            del s.message_map[key2]
        del s.plants[plant_id], s.placements[plant_id], s.facts[plant_id]
        s.emit(ev.PlantPurgedEvent, plant_id=plant_id, blob_hashes=tuple(sorted(gone)))

    async def fact_states(self, plant_id: PlantId) -> Mapping[LazyFact, FactState]:
        self.s.plant(plant_id)
        return dict(self.s.facts.get(plant_id, {}))

    async def next_missing_fact(self, plant_id: PlantId) -> LazyFact | None:
        self.s.plant(plant_id)
        states = self.s.facts.get(plant_id, {})
        for fact in LAZY_FACT_ORDER:
            if states.get(fact) in (None, FactState.skipped, FactState.asked):
                return fact  # an asked row still counts as missing, like the real service
        return None

    async def set_fact_state(
        self,
        actor: Actor,
        plant_id: PlantId,
        fact: LazyFact,
        state: FactState,
        *,
        occurrence_id: OccurrenceId | None = None,
    ) -> None:
        plant = self.s.plant(plant_id)
        self._may_edit(actor, plant, "set_fact_state", facts={fact}, occurrence_id=occurrence_id)
        bumped: set[PlantId] = set()
        before = self.s.facts.get(plant_id, {}).get(fact)
        if before is FactState.answered:
            state = FactState.answered  # an answer is never downgraded (rule 8)
        resolved = self.s.answer_fact(actor, plant_id, fact, state, occurrence_id, bumped)
        if before is state and not resolved:
            return
        self.s.emit(
            ev.FactStateChangedEvent,
            plant_id=plant_id,
            fact=fact,
            state=state,
            resolved_occurrence_ids=resolved,
        )

    async def missing_fact_count(self) -> int:
        count = 0
        for p in self.s.active_plants():
            if await self.next_missing_fact(p.id) is not None:
                count += 1
        return count

    async def can_edit_facts(self, actor: Actor, plant_id: PlantId) -> bool:
        plant = self.s.plant(plant_id)
        return actor.kind is ActorKind.admin or (
            actor.kind is ActorKind.helper and self._adder_window(actor, plant)
        )


# -- photos ---------------------------------------------------------------------------------------

_DERIVED_EDGE = {PhotoSize.px2576: 2576, PhotoSize.px1568: 1568, PhotoSize.thumbnail: 320}


def _encode(img: Image.Image, fmt: str) -> bytes:
    out = io.BytesIO()
    if fmt == "PNG":
        img.save(out, format="PNG")
    else:
        img.convert("RGB").save(out, format="JPEG", quality=90)
    return out.getvalue()


def _derive(blob: _Blob, size: PhotoSize) -> tuple[bytes, int, int]:
    if size is PhotoSize.original:
        return blob.original, blob.width, blob.height
    edge = _DERIVED_EDGE[size]
    img = Image.open(io.BytesIO(blob.original))
    img.load()
    if max(img.size) > edge:  # never upscaled
        img.thumbnail((edge, edge))
    fmt = "PNG" if blob.media_type == "image/png" else "JPEG"
    return _encode(img, fmt), img.size[0], img.size[1]


def _copy_hashes(blob: _Blob, original_hash: str) -> set[str]:
    hashes = {original_hash}
    for size in _DERIVED_EDGE:
        hashes.add(hashlib.sha256(_derive(blob, size)[0]).hexdigest())
    return hashes


@logged("Photos")
class FakePhotos:
    """Photos with real (Pillow) re-encoding and derived copies; no files, bytes live in the store.

    cleanup_unlinked() stands in for the services.photo_cleanup job. Control: store.blobs."""

    def __init__(self, store: FakeStore) -> None:
        self.s = store

    async def add(
        self,
        actor: Actor,
        plant_id: PlantId | None,
        data: bytes,
        *,
        source: PhotoSource,
        operation_id: OperationId,
        album_id: str | None = None,
        view_type: ViewType = ViewType.unknown,
    ) -> Attachment:
        _need(actor, "add_photo", admin=True, member=True)
        s = self.s
        done = s.ops.get(f"photo:{operation_id}")
        if done is not None:
            return s.attachments[done]
        if plant_id is not None:
            s.plant(plant_id)
        try:
            opened = Image.open(io.BytesIO(data))
            fmt = "PNG" if opened.format == "PNG" else "JPEG"
            img: Image.Image = ImageOps.exif_transpose(opened)
            img.load()
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            raise ValidationFailed("data", "not_an_image") from None
        stored = _encode(img, fmt)
        digest = hashlib.sha256(stored).hexdigest()
        s.blobs.setdefault(
            digest,
            _Blob(stored, "image/png" if fmt == "PNG" else "image/jpeg", img.size[0], img.size[1]),
        )
        assert actor.member_id is not None
        att = Attachment(
            id=AttachmentId(s.next_id("attachment")),
            plant_id=plant_id,
            blob_hash=digest,
            attached_at=s.now(),
            source=source,
            album_id=album_id,
            view_type=view_type,
            uploader_id=actor.member_id,
        )
        s.attachments[att.id] = att
        s.ops[f"photo:{operation_id}"] = att.id
        s.emit(
            ev.PhotoAddedEvent,
            attachment_id=att.id,
            plant_id=plant_id,
            source=source,
            uploader_id=att.uploader_id,
        )
        return att

    async def link(
        self, actor: Actor, attachment_ids: tuple[AttachmentId, ...], plant_id: PlantId
    ) -> tuple[Attachment, ...]:
        _need(actor, "link_photo", admin=True, member=True)
        s = self.s
        s.plant(plant_id)
        rows = [self._att(a) for a in attachment_ids]
        for att in rows:
            if actor.kind is not ActorKind.admin and att.uploader_id != actor.member_id:
                raise PermissionDenied("link_photo", actor.kind)
        for att in rows:
            if att.plant_id is not None and att.plant_id != plant_id:
                raise Conflict("linked", current=att)
        linked = []
        for att in rows:
            if att.plant_id is None:
                s.attachments[att.id] = att.model_copy(update={"plant_id": plant_id})
                linked.append(att.id)
        if linked:
            s.emit(ev.PhotoLinkedEvent, attachment_ids=tuple(linked), plant_id=plant_id)
        return tuple(s.attachments[a] for a in attachment_ids)

    async def set_view_type(
        self, actor: Actor, attachment_id: AttachmentId, view_type: ViewType
    ) -> Attachment:
        _need(actor, "set_view_type", system=True)
        att = self._att(attachment_id).model_copy(update={"view_type": view_type})
        self.s.attachments[attachment_id] = att
        return att

    def _att(self, attachment_id: AttachmentId) -> Attachment:
        try:
            return self.s.attachments[attachment_id]
        except KeyError:
            raise NotFound("attachment", attachment_id) from None

    async def attachment(self, attachment_id: AttachmentId) -> Attachment:
        return self._att(attachment_id)

    async def attachments(
        self, plant_id: PlantId, *, limit: int = 50, before: datetime | None = None
    ) -> tuple[Attachment, ...]:
        rows = [
            a
            for a in self.s.attachments.values()
            if a.plant_id == plant_id and (before is None or a.attached_at < before)
        ]
        rows.sort(key=lambda a: (a.attached_at, a.id), reverse=True)
        return tuple(rows[:limit])

    async def stored(self, attachment_id: AttachmentId, size: PhotoSize) -> StoredImage:
        att = self._att(attachment_id)
        blob = self.s.blobs.get(att.blob_hash)
        if blob is None:
            raise NotFound("photo_file", att.blob_hash)
        data, width, height = _derive(blob, size)
        return StoredImage(
            attachment_id=attachment_id,
            size=size,
            data=data,
            media_type=blob.media_type,
            sha256=hashlib.sha256(data).hexdigest(),
            width=width,
            height=height,
        )

    def _may_delete(self, actor: Actor, att: Attachment) -> bool:
        if actor.kind is ActorKind.admin:
            return True
        return (
            actor.kind is ActorKind.helper
            and att.uploader_id == actor.member_id
            and self.s.now() - att.attached_at <= DEFAULTS.photo_delete_window
        )

    async def delete(self, actor: Actor, attachment_id: AttachmentId) -> None:
        att = self._att(attachment_id)
        if not self._may_delete(actor, att):
            raise PermissionDenied("delete_photo", actor.kind)
        self._remove(att)

    def _remove(self, att: Attachment) -> None:
        s = self.s
        del s.attachments[att.id]
        hashes = (
            _copy_hashes(s.blobs[att.blob_hash], att.blob_hash)
            if att.blob_hash in s.blobs
            else {att.blob_hash}
        )
        deleted = not any(a.blob_hash == att.blob_hash for a in s.attachments.values())
        if deleted:
            s.blobs.pop(att.blob_hash, None)
        s.emit(
            ev.PhotoDeletedEvent,
            attachment_id=att.id,
            plant_id=att.plant_id,
            blob_hashes=tuple(sorted(hashes)),
            blob_deleted=deleted,
        )

    async def can_delete(self, actor: Actor, attachment_id: AttachmentId) -> bool:
        return self._may_delete(actor, self._att(attachment_id))

    async def verify_store(self) -> StoreReport:
        referenced = {a.blob_hash for a in self.s.attachments.values()}
        missing = tuple(sorted(h for h in referenced if h not in self.s.blobs))
        mismatched = tuple(
            sorted(
                h
                for h in referenced
                if h in self.s.blobs and hashlib.sha256(self.s.blobs[h].original).hexdigest() != h
            )
        )
        return StoreReport(referenced=len(referenced), missing=missing, mismatched=mismatched)

    async def cleanup_unlinked(self) -> tuple[AttachmentId, ...]:
        """The services.photo_cleanup job: remove unlinked attachments older than the TTL."""
        old = [
            a
            for a in sorted(self.s.attachments.values(), key=lambda a: a.id)
            if a.plant_id is None and self.s.now() - a.attached_at > DEFAULTS.unlinked_photo_ttl
        ]
        for att in old:
            self._remove(att)
        return tuple(a.id for a in old)


@logged("MessageMap")
class FakeMessageMap:
    """Maps a sent message to its one plant. No actor, no event."""

    def __init__(self, store: FakeStore) -> None:
        self.s = store

    async def record(self, chat_id: int, message_id: int, plant_id: PlantId) -> None:
        self.s.message_map[(chat_id, message_id)] = plant_id

    async def lookup(self, chat_id: int, message_id: int) -> PlantId | None:
        return self.s.message_map.get((chat_id, message_id))


@logged("Notes")
class FakeNotes:
    """Plant notes, newest first."""

    def __init__(self, store: FakeStore) -> None:
        self.s = store

    async def add(
        self, actor: Actor, plant_id: PlantId, text: str, *, source: Literal["chat", "card"]
    ) -> Note:
        _need(actor, "add_note", admin=True, member=True)
        s = self.s
        s.plant(plant_id)
        if not text:
            raise ValidationFailed("text", "empty")
        if len(text) > limits.NOTE:
            raise ValidationFailed("text", "too_long")
        assert actor.member_id is not None
        note = Note(
            id=NoteId(s.next_id("note")),
            plant_id=plant_id,
            text=text,
            source=source,
            member_id=actor.member_id,
            created_at=s.now(),
        )
        s.notes[note.id] = note
        s.emit(ev.NoteAddedEvent, note_id=note.id, plant_id=plant_id)
        return note

    async def list(self, plant_id: PlantId, *, since: datetime | None = None) -> tuple[Note, ...]:
        self.s.plant(plant_id)
        rows = [
            n
            for n in self.s.notes.values()
            if n.plant_id == plant_id and (since is None or n.created_at >= since)
        ]
        return tuple(sorted(rows, key=lambda n: (n.created_at, n.id), reverse=True))


# -- care -----------------------------------------------------------------------------------------

_TASK_FOR_CARE: Mapping[CareKind, TaskKind] = {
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


@logged("Care")
class FakeCare:
    """Care entries, readings, undo and cycles (care-rules.md sections 1 to 3).

    Needs store.guard (the FakeEngine wires itself in) to decide whether a ready reading opens a
    must-do watering; without one a ready reading never opens it."""

    def __init__(self, store: FakeStore) -> None:
        self.s = store

    # -- shared internals (used by FakeTasks too) --------------------------------------------------

    def _acting_member(self, actor: Actor, wanted: MemberId | None) -> MemberId:
        assert actor.member_id is not None
        if wanted is None:
            return actor.member_id
        self.s.member(wanted)
        return wanted

    def log_entry(
        self,
        actor: Actor,
        plant_id: PlantId,
        care: CareInput,
        bumped: set[PlantId],
        *,
        origin: CareOrigin,
        occurrence_id: OccurrenceId | None = None,
        batch_id: BatchId | None = None,
        approximate: bool | None = None,
        happened_at: datetime | None = None,
        reconcile: bool = True,
    ) -> tuple[CareEntry, tuple[OccurrenceId, ...]]:
        s = self.s
        s.plant(plant_id)
        if care.strength is not None and care.kind is not CareKind.feed:
            raise ValidationFailed("strength", "feed_only")
        if care.check_result is not None and care.kind is not CareKind.pest_check:
            raise ValidationFailed("check_result", "pest_check_only")
        if care.amount_ml is not None and care.amount_ml <= 0:
            raise ValidationFailed("amount_ml", "out_of_range")
        when = s.check_happened_at(happened_at or care.happened_at)
        member = self._acting_member(actor, care.member_id)
        assert actor.member_id is not None
        entry = CareEntry(
            id=CareEntryId(s.next_id("care")),
            plant_id=plant_id,
            kind=care.kind,
            happened_at=when,
            recorded_at=s.now(),
            approximate=care.approximate if approximate is None else approximate,
            origin=origin,
            member_id=member,
            recorded_by=actor.member_id,
            occurrence_id=occurrence_id,
            batch_id=batch_id,
            amount_ml=care.amount_ml,
            strength=care.strength,
            check_result=care.check_result,
            voided_at=None,
            voided_by=None,
            void_reason=None,
        )
        s.care_entries[entry.id] = entry
        s.bump(plant_id, bumped)
        resolved: list[OccurrenceId] = []
        if reconcile and origin is not CareOrigin.intake:
            kinds = {_TASK_FOR_CARE.get(care.kind)}
            if care.kind is CareKind.water:
                kinds.add(TaskKind.check)
            if care.kind is CareKind.refill:
                kinds.add(TaskKind.reservoir_check)
            for occ in sorted(s.open_occurrences(plant_id), key=lambda o: o.id):
                if occ.kind in kinds and occ.id != occurrence_id:
                    s.resolve(
                        occ.id,
                        TaskState.done,
                        ResolvedVia.care,
                        member,
                        bumped,
                        record=f"care:{entry.id}",
                    )
                    resolved.append(occ.id)
        return entry, tuple(resolved)

    async def record(
        self,
        actor: Actor,
        plant_id: PlantId,
        reading: ReadingInput,
        bumped: set[PlantId],
        *,
        occurrence_id: OccurrenceId | None = None,
        happened_at: datetime | None = None,
    ) -> tuple[Reading, ReadingRecorded]:
        """Store a reading and its side effects; returns the reading and the result (no event)."""
        s = self.s
        plant = s.plant(plant_id)
        kinds = check_kinds_for(plant.medium)
        if reading.check_kind not in kinds:
            raise ValidationFailed("check_kind", "not_for_medium")
        if (reading.level is None) == (reading.meter_value is None):
            raise ValidationFailed("level", "exactly_one_of_level_and_meter_value")
        if reading.meter_value is not None:
            if reading.check_kind not in SOIL_KINDS:
                raise ValidationFailed("meter_value", "soil_only")
            if not 1 <= reading.meter_value <= 10:
                raise ValidationFailed("meter_value", "out_of_range")
            idx = 0 if reading.meter_value <= 3 else (1 if reading.meter_value <= 7 else 2)
            level = CHECK_LEVELS[reading.check_kind][idx][0]
        else:
            assert reading.level is not None
            level = reading.level
        meaning = meaning_of(reading.check_kind, level)
        when = s.check_happened_at(happened_at or reading.happened_at)
        member = self._acting_member(actor, reading.member_id)
        assert actor.member_id is not None
        row = Reading(
            id=ReadingId(s.next_id("reading")),
            plant_id=plant_id,
            check_kind=reading.check_kind,
            level=level,
            meaning=meaning,
            meter_value=reading.meter_value,
            happened_at=when,
            recorded_at=s.now(),
            member_id=member,
            recorded_by=actor.member_id,
            occurrence_id=occurrence_id,
            voided_at=None,
            voided_by=None,
            void_reason=None,
        )
        s.readings[row.id] = row
        s.bump(plant_id, bumped)
        resolved: list[OccurrenceId] = []
        released: list[OccurrenceId] = []
        for occ in sorted(s.open_occurrences(plant_id), key=lambda o: o.id):
            if occ.kind in (TaskKind.check, TaskKind.reservoir_check) and occ.id != occurrence_id:
                s.resolve(
                    occ.id,
                    TaskState.done,
                    ResolvedVia.care,
                    member,
                    bumped,
                    record=f"reading:{row.id}",
                )
                resolved.append(occ.id)
            elif (
                meaning is not ReadingMeaning.ready
                and occ.kind in (TaskKind.water, TaskKind.refill)
                and s.release_claim_of(occ.id)
            ):
                released.append(occ.id)
        opened: OccurrenceId | None = None
        if meaning is ReadingMeaning.ready and s.guard is not None:
            opened = await self._open_must_do(plant_id, row, bumped)
        return row, ReadingRecorded(
            reading=row,
            opened_watering_id=opened,
            resolved_occurrence_ids=tuple(resolved),
            released_claim_ids=tuple(released),
            care_state_revision=s.revision_of(plant_id),
        )

    async def _open_must_do(
        self, plant_id: PlantId, reading: Reading, bumped: set[PlantId]
    ) -> OccurrenceId | None:
        """A ready reading that makes watering allowed opens one must-do watering for today."""
        s = self.s
        assert s.guard is not None
        allowed = await s.guard.water_allowed(plant_id, with_reading=reading)
        if not allowed:
            return None
        kind = (
            TaskKind.refill
            if s.plant(plant_id).medium is GrowingMedium.clay_pebbles_reservoir
            else TaskKind.water
        )
        existing = [
            o
            for o in s.open_occurrences(plant_id)
            if o.origin is TaskOrigin.ready_reading and o.kind is kind
        ]
        if existing:
            return existing[0].id
        for occ in sorted(s.open_occurrences(plant_id), key=lambda o: o.id):
            if occ.origin is TaskOrigin.decision and occ.kind in (TaskKind.water, TaskKind.refill):
                s.resolve(occ.id, TaskState.superseded, ResolvedVia.system, None, bumped)
        today = s.today()
        new = s.add_occurrence(
            NewOccurrence(
                plant_id=plant_id,
                kind=kind,
                origin=TaskOrigin.ready_reading,
                due_on=today,
                earliest_on=today,
                latest_on=today,
                idempotency_key=f"ready:{reading.id}",
                source_ref=f"reading:{reading.id}",
            )
        )
        return new.id

    # -- protocol ----------------------------------------------------------------------------------

    async def log_care(
        self,
        actor: Actor,
        plant_id: PlantId,
        care: CareInput,
        *,
        occurrence_id: OccurrenceId | None = None,
        operation_id: OperationId | None = None,
    ) -> CareLogged:
        _need(actor, "log_care", admin=True, member=True)
        s = self.s
        key = f"care:{operation_id}"
        if operation_id is not None and key in s.ops:
            return s.ops[key]  # type: ignore[no-any-return]
        bumped: set[PlantId] = set()
        entry, resolved = self.log_entry(
            actor, plant_id, care, bumped, origin=CareOrigin.app, occurrence_id=occurrence_id
        )
        result = CareLogged(
            entry=entry,
            resolved_occurrence_ids=resolved,
            care_state_revision=s.revision_of(plant_id),
        )
        if operation_id is not None:
            s.ops[key] = result
        self._emit_care(entry, result)
        return result

    def _emit_care(self, entry: CareEntry, result: CareLogged) -> None:
        self.s.emit(
            ev.CareLoggedEvent,
            entry_id=entry.id,
            plant_id=entry.plant_id,
            kind=entry.kind,
            origin=entry.origin,
            approximate=entry.approximate,
            member_id=entry.member_id,
            resolved_occurrence_ids=result.resolved_occurrence_ids,
            care_state_revision=result.care_state_revision,
        )

    async def log_intake_watering(
        self,
        actor: Actor,
        plant_id: PlantId,
        band: LastWateringBand,
        *,
        occurrence_id: OccurrenceId | None = None,
    ) -> CareEntry | None:
        _need(actor, "log_intake_watering", admin=True, member=True)
        s = self.s
        s.plant(plant_id)
        if band is LastWateringBand.unknown:
            return None
        bumped: set[PlantId] = set()
        when = s.now() - timedelta(days=BAND_DAYS[band])
        entry, _ = self.log_entry(
            actor,
            plant_id,
            CareInput(kind=CareKind.water),
            bumped,
            origin=CareOrigin.intake,
            approximate=True,
            happened_at=when,
            reconcile=False,
        )
        resolved = s.answer_fact(
            actor, plant_id, LazyFact.last_watering, FactState.answered, occurrence_id, bumped
        )
        self._emit_care(
            entry,
            CareLogged(
                entry=entry,
                resolved_occurrence_ids=resolved,
                care_state_revision=s.revision_of(plant_id),
            ),
        )
        return entry

    async def record_reading(
        self,
        actor: Actor,
        plant_id: PlantId,
        reading: ReadingInput,
        *,
        occurrence_id: OccurrenceId | None = None,
        operation_id: OperationId | None = None,
    ) -> ReadingRecorded:
        _need(actor, "record_reading", admin=True, member=True)
        s = self.s
        key = f"reading:{operation_id}"
        if operation_id is not None and key in s.ops:
            return s.ops[key]  # type: ignore[no-any-return]
        bumped: set[PlantId] = set()
        _, result = await self.record(actor, plant_id, reading, bumped, occurrence_id=occurrence_id)
        if operation_id is not None:
            s.ops[key] = result
        self.emit_reading(result)
        return result

    def emit_reading(self, result: ReadingRecorded) -> None:
        r = result.reading
        self.s.emit(
            ev.ReadingRecordedEvent,
            reading_id=r.id,
            plant_id=r.plant_id,
            meaning=r.meaning,
            opened_watering_id=result.opened_watering_id,
            resolved_occurrence_ids=result.resolved_occurrence_ids,
            released_claim_ids=result.released_claim_ids,
            care_state_revision=result.care_state_revision,
        )

    # -- undo and void -----------------------------------------------------------------------------

    def _records(
        self, target: UndoTarget
    ) -> list[tuple[str, int, PlantId, MemberId, datetime, bool]]:
        """(ref kind, id, plant, recorded_by, recorded_at, voided) for every record of the target."""
        s = self.s
        out: list[tuple[str, int, PlantId, MemberId, datetime, bool]] = []
        if target.kind == "care":
            if target.id is None or CareEntryId(target.id) not in s.care_entries:
                raise NotFound("care_entry", target.id)
            e = s.care_entries[CareEntryId(target.id)]
            out.append(
                ("care", e.id, e.plant_id, e.recorded_by, e.recorded_at, e.voided_at is not None)
            )
        elif target.kind == "reading":
            if target.id is None or ReadingId(target.id) not in s.readings:
                raise NotFound("reading", target.id)
            r = s.readings[ReadingId(target.id)]
            out.append(
                ("reading", r.id, r.plant_id, r.recorded_by, r.recorded_at, r.voided_at is not None)
            )
        elif target.kind == "growth":
            if target.id is None or GrowthEntryId(target.id) not in s.growth:
                raise NotFound("growth_entry", target.id)
            g = s.growth[GrowthEntryId(target.id)]
            out.append(
                (
                    "growth",
                    g.id,
                    g.plant_id,
                    s.growth_recorded_by[g.id],
                    g.recorded_at,
                    g.voided_at is not None,
                )
            )
        else:
            rows = [e for e in s.care_entries.values() if e.batch_id == target.batch_id]
            if target.batch_id is None or not rows:
                raise NotFound("batch", target.batch_id)
            for e in sorted(rows, key=lambda e: e.id):
                out.append(
                    (
                        "care",
                        e.id,
                        e.plant_id,
                        e.recorded_by,
                        e.recorded_at,
                        e.voided_at is not None,
                    )
                )
        return out

    def _undo_allowed(
        self, actor: Actor, records: list[tuple[str, int, PlantId, MemberId, datetime, bool]]
    ) -> bool:
        if actor.kind is ActorKind.admin:
            return True
        return actor.kind is ActorKind.helper and all(r[3] == actor.member_id for r in records)

    async def can_undo(self, actor: Actor, target: UndoTarget) -> bool:
        records = self._records(target)
        if all(r[5] for r in records) or not self._undo_allowed(actor, records):
            return False
        return all(self.s.now() - r[4] <= DEFAULTS.undo_window for r in records)

    async def undo(self, actor: Actor, target: UndoTarget) -> UndoResult:
        _need(actor, "undo", admin=True, member=True)
        records = self._records(target)
        if not self._undo_allowed(actor, records):
            raise PermissionDenied("undo", actor.kind)
        if all(r[5] for r in records):
            return self._noop(records)
        if any(self.s.now() - r[4] > DEFAULTS.undo_window for r in records):
            raise Refused("undo_expired")
        return self._void(actor, target, records, VoidReason.undo)

    async def void(self, actor: Actor, target: UndoTarget) -> UndoResult:
        _need(actor, "void", admin=True)
        records = self._records(target)
        if all(r[5] for r in records):
            return self._noop(records)
        return self._void(actor, target, records, VoidReason.admin_void)

    def _noop(
        self, records: list[tuple[str, int, PlantId, MemberId, datetime, bool]]
    ) -> UndoResult:
        plants = tuple(sorted({r[2] for r in records}))
        return UndoResult(
            undone=False,
            plant_ids=plants,
            reopened_occurrence_ids=(),
            cancelled_occurrence_ids=(),
            care_state_revision=max(self.s.revision_of(p) for p in plants),
        )

    def _void(
        self,
        actor: Actor,
        target: UndoTarget,
        records: list[tuple[str, int, PlantId, MemberId, datetime, bool]],
        reason: VoidReason,
    ) -> UndoResult:
        s = self.s
        bumped: set[PlantId] = set()
        now = s.now()
        reopened: list[OccurrenceId] = []
        cancelled: list[OccurrenceId] = []
        for kind, rid, plant_id, _, _, voided in records:
            if voided:
                continue
            ref = f"{kind}:{rid}"
            if kind == "care":
                s.care_entries[CareEntryId(rid)] = s.care_entries[CareEntryId(rid)].model_copy(
                    update={"voided_at": now, "voided_by": actor.member_id, "void_reason": reason}
                )
            elif kind == "reading":
                s.readings[ReadingId(rid)] = s.readings[ReadingId(rid)].model_copy(
                    update={"voided_at": now, "voided_by": actor.member_id, "void_reason": reason}
                )
            else:
                s.growth[GrowthEntryId(rid)] = s.growth[GrowthEntryId(rid)].model_copy(
                    update={"voided_at": now}
                )
            s.bump(plant_id, bumped)
            for occ in sorted(s.occurrences.values(), key=lambda o: o.id):
                if occ.state is TaskState.done and occ.resolved_record == ref:
                    if (
                        s.plant(plant_id).archived_at is not None
                    ):  # Inventory rule 7: nothing reopens
                        s.resolve(
                            occ.id,
                            TaskState.cancelled,
                            ResolvedVia.system,
                            None,
                            bumped,
                            reason="archived",
                        )
                        cancelled.append(occ.id)
                        continue
                    prior = s.prior[occ.id]
                    back: dict[str, Any] = {
                        "claim": None,
                        "state": TaskState.open,
                        "snoozed_until": None,
                    }
                    if pre := (prior.payload or {}).get(
                        "pre_snooze"
                    ):  # the window before the snooze
                        back["earliest_on"], back["latest_on"] = map(date.fromisoformat, pre)
                        back["payload"] = {
                            k: v for k, v in (prior.payload or {}).items() if k != "pre_snooze"
                        } or None
                    s.occurrences[occ.id] = prior.model_copy(update=back)
                    reopened.append(occ.id)
            for occ in sorted(s.open_occurrences(plant_id), key=lambda o: o.id):
                if (
                    occ.source_ref == ref
                    or (kind == "reading" and s.idem.get(f"ready:{rid}") == occ.id)
                    or occ.predecessor_id in reopened
                ):
                    s.resolve(
                        occ.id,
                        TaskState.cancelled,
                        ResolvedVia.system,
                        None,
                        bumped,
                        reason="undone",
                    )
                    cancelled.append(occ.id)
        plants = tuple(sorted({r[2] for r in records}))
        result = UndoResult(
            undone=True,
            plant_ids=plants,
            reopened_occurrence_ids=tuple(reopened),
            cancelled_occurrence_ids=tuple(cancelled),
            care_state_revision=max(s.revision_of(p) for p in plants),
        )
        s.emit(
            ev.VoidedEvent,
            target_kind=target.kind,
            record_ids=tuple(r[1] for r in records),
            plant_ids=plants,
            reason=reason,
            reopened_occurrence_ids=result.reopened_occurrence_ids,
            cancelled_occurrence_ids=result.cancelled_occurrence_ids,
        )
        return result

    # -- queries -----------------------------------------------------------------------------------

    async def entries(
        self,
        plant_id: PlantId,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int | None = None,
        include_voided: bool = False,
    ) -> tuple[CareEntry, ...]:
        self.s.plant(plant_id)
        rows = [
            e
            for e in self.s.care_entries.values()
            if e.plant_id == plant_id
            and (include_voided or e.voided_at is None)
            and (since is None or e.happened_at >= since)
            and (until is None or e.happened_at < until)
        ]
        rows.sort(key=lambda e: (e.happened_at, e.id), reverse=True)
        return tuple(rows if limit is None else rows[:limit])

    async def readings(
        self,
        plant_id: PlantId,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int | None = None,
        include_voided: bool = False,
    ) -> tuple[Reading, ...]:
        self.s.plant(plant_id)
        rows = [
            r
            for r in self.s.readings.values()
            if r.plant_id == plant_id
            and (include_voided or r.voided_at is None)
            and (since is None or r.happened_at >= since)
            and (until is None or r.happened_at < until)
        ]
        rows.sort(key=lambda r: (r.happened_at, r.id), reverse=True)
        return tuple(rows if limit is None else rows[:limit])

    async def care_cycle(self, plant_id: PlantId) -> CareCycle:
        self.s.plant(plant_id)
        start, readings = self.s.cycle_readings(plant_id)
        return CareCycle(
            started_by=start,
            current_reading=readings[-1] if readings else None,
            readings=tuple(readings),
        )

    async def cycles(self, plant_id: PlantId, *, limit: int = 6) -> tuple[CycleHistory, ...]:
        s = self.s
        s.plant(plant_id)
        waterings = s.cycle_waterings(plant_id)
        readings = s.live_readings(plant_id)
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
            out.append(CycleHistory(watering=w, next_watering=nxt, readings=tuple(rows)))
        return tuple(reversed(out))[:limit]

    async def last_watering(
        self, plant_id: PlantId, *, include_intake: bool = False
    ) -> CareEntry | None:
        s = self.s
        s.plant(plant_id)
        rows = s.cycle_waterings(plant_id)
        if include_intake:
            rows += [
                e
                for e in s.care_entries.values()
                if e.plant_id == plant_id
                and e.origin is CareOrigin.intake
                and e.kind is CareKind.water
                and e.voided_at is None
            ]
        return max(rows, key=lambda e: (e.happened_at, e.id)) if rows else None

    async def record_environment_event(
        self,
        actor: Actor,
        plant_id: PlantId,
        kind: EnvironmentKind,
        *,
        amount_mm: float | None,
        period_start: datetime,
        period_end: datetime,
        dedupe_key: str,
    ) -> EnvironmentEvent | None:
        _need(actor, "record_environment_event", system=True)
        s = self.s
        s.plant(plant_id)
        if dedupe_key in s.env_keys:
            return None
        s.env_keys.add(dedupe_key)
        row = EnvironmentEvent(
            id=EnvironmentEventId(s.next_id("environment")),
            plant_id=plant_id,
            kind=kind,
            amount_mm=amount_mm,
            period_start=period_start,
            period_end=period_end,
            happened_at=period_end,
            recorded_at=s.now(),
        )
        s.env_events[row.id] = row
        s.emit(
            ev.EnvironmentRecordedEvent, environment_event_id=row.id, plant_id=plant_id, kind=kind
        )
        return row

    async def environment_events(
        self, plant_id: PlantId, *, since: datetime | None = None
    ) -> tuple[EnvironmentEvent, ...]:
        self.s.plant(plant_id)
        rows = [
            e
            for e in self.s.env_events.values()
            if e.plant_id == plant_id and (since is None or e.happened_at >= since)
        ]
        return tuple(sorted(rows, key=lambda e: (e.happened_at, e.id), reverse=True))


@logged("Health")
class FakeHealth:
    """Status, symptoms, growth, diagnoses, plans, reviews and photo comparisons."""

    def __init__(self, store: FakeStore) -> None:
        self.s = store

    def _log(
        self, plant_id: PlantId, actor: Actor, kind: HealthLogKind, **fields: Any
    ) -> HealthLogEntry:
        s = self.s
        entry = HealthLogEntry(
            id=HealthLogId(s.next_id("health_log")),
            plant_id=plant_id,
            kind=kind,
            old_status=fields.get("old_status"),
            new_status=fields.get("new_status"),
            source=fields.get("source"),
            reason=fields.get("reason"),
            plan_kind=fields.get("plan_kind"),
            payload=fields.get("payload"),
            diagnosis_id=fields.get("diagnosis_id"),
            protocol_id=fields.get("protocol_id"),
            actor_kind=actor.kind,
            member_id=actor.member_id,
            happened_at=s.now(),
            recorded_at=s.now(),
        )
        s.health_log.append(entry)
        return entry

    async def set_status(
        self,
        actor: Actor,
        plant_id: PlantId,
        status: PlantStatus,
        *,
        reason: str,
        source: StatusSource,
    ) -> Plant:
        _need(actor, "set_status", admin=True, system=True)
        s = self.s
        plant = s.plant(plant_id)
        old = plant.status
        if status == old:
            raise Refused("unchanged")
        improving = status < old
        if actor.kind is ActorKind.system:
            if improving:
                raise Refused("system_cannot_improve")
            if source not in (StatusSource.diagnosis, StatusSource.rescue, StatusSource.review):
                raise ValidationFailed("source", "not_for_system")
        elif improving and list(PlantStatus).index(old) - list(PlantStatus).index(status) > 1:
            raise Refused("one_level_at_a_time")
        s.set_plant(plant_id, status=status, revision=plant.revision + 1)
        self._log(
            plant_id,
            actor,
            HealthLogKind.status_change,
            old_status=old,
            new_status=status,
            source=source,
            reason=reason,
        )
        s.emit(
            ev.StatusChangedEvent,
            plant_id=plant_id,
            old_status=old,
            new_status=status,
            source=source,
        )
        return s.placed(plant_id)

    async def status_history(
        self, plant_id: PlantId, *, since: datetime | None = None
    ) -> tuple[HealthLogEntry, ...]:
        self.s.plant(plant_id)
        rows = [
            h
            for h in self.s.health_log
            if h.plant_id == plant_id
            and h.kind is HealthLogKind.status_change
            and (since is None or h.happened_at >= since)
        ]
        return tuple(sorted(rows, key=lambda h: (h.happened_at, h.id), reverse=True))

    async def last_improvement(self, plant_id: PlantId) -> datetime | None:
        rows = [
            h.happened_at
            for h in await self.status_history(plant_id)
            if h.old_status is not None and h.new_status is not None and h.new_status < h.old_status
        ]
        return max(rows) if rows else None

    async def record_symptom(
        self,
        actor: Actor,
        plant_id: PlantId,
        kind: SymptomKind,
        *,
        note: str | None = None,
        observed_at: datetime | None = None,
    ) -> Symptom:
        _need(actor, "record_symptom", admin=True, member=True)
        s = self.s
        s.plant(plant_id)
        if note is not None and len(note) > limits.SYMPTOM_NOTE:
            raise ValidationFailed("note", "too_long")
        assert actor.member_id is not None
        row = Symptom(
            id=SymptomId(s.next_id("symptom")),
            plant_id=plant_id,
            kind=kind,
            note=note,
            observed_at=s.check_happened_at(observed_at),
            recorded_at=s.now(),
            member_id=actor.member_id,
            closed_at=None,
            closed_by=None,
        )
        s.symptoms[row.id] = row
        s.emit(ev.SymptomRecordedEvent, symptom_id=row.id, plant_id=plant_id, kind=kind)
        return row

    async def close_symptom(
        self,
        actor: Actor,
        symptom_id: SymptomId,
        *,
        closed_at: datetime | None = None,
        occurrence_id: OccurrenceId | None = None,
    ) -> Symptom:
        _need(actor, "close_symptom", admin=True, member=True)
        s = self.s
        row = s.symptoms.get(symptom_id)
        if row is None:
            raise NotFound("symptom", symptom_id)
        if row.closed_at is not None:
            return row
        # a symptom cannot be gone before it was seen (services.md §2), as the real service clamps
        gone = max(s.check_happened_at(closed_at), row.observed_at)
        row = row.model_copy(update={"closed_at": gone, "closed_by": actor.member_id})
        s.symptoms[symptom_id] = row
        s.emit(ev.SymptomClosedEvent, symptom_id=symptom_id, plant_id=row.plant_id)
        return row

    async def open_symptoms(self, plant_id: PlantId) -> tuple[Symptom, ...]:
        return await self.symptoms(plant_id)

    async def symptoms(
        self, plant_id: PlantId, *, since: datetime | None = None, include_closed: bool = False
    ) -> tuple[Symptom, ...]:
        self.s.plant(plant_id)
        rows = [
            r
            for r in self.s.symptoms.values()
            if r.plant_id == plant_id
            and (include_closed or r.closed_at is None)
            and (since is None or r.observed_at >= since)
        ]
        return tuple(sorted(rows, key=lambda r: (r.observed_at, r.id), reverse=True))

    def add_growth(
        self,
        actor: Actor,
        plant_id: PlantId,
        note: str | None,
        when: datetime | None,
        occurrence_id: OccurrenceId | None,
    ) -> GrowthEntry:
        s = self.s
        s.plant(plant_id)
        if note is not None and len(note) > limits.NOTE:
            raise ValidationFailed("note", "too_long")
        assert actor.member_id is not None
        row = GrowthEntry(
            id=GrowthEntryId(s.next_id("growth")),
            plant_id=plant_id,
            note=note,
            happened_at=s.check_happened_at(when),
            recorded_at=s.now(),
            member_id=actor.member_id,
            occurrence_id=occurrence_id,
            voided_at=None,
        )
        s.growth[row.id] = row
        s.growth_recorded_by[row.id] = actor.member_id
        return row

    async def record_growth(
        self,
        actor: Actor,
        plant_id: PlantId,
        *,
        note: str | None = None,
        happened_at: datetime | None = None,
        occurrence_id: OccurrenceId | None = None,
        operation_id: OperationId | None = None,
    ) -> GrowthEntry:
        _need(actor, "record_growth", admin=True, member=True)
        s = self.s
        key = f"growth:{operation_id}"
        if operation_id is not None and key in s.ops:
            return s.ops[key]  # type: ignore[no-any-return]
        row = self.add_growth(actor, plant_id, note, happened_at, occurrence_id)
        if operation_id is not None:
            s.ops[key] = row
        s.emit(ev.GrowthRecordedEvent, entry_id=row.id, plant_id=plant_id)
        return row

    async def growth(
        self, plant_id: PlantId, *, since: datetime | None = None
    ) -> tuple[GrowthEntry, ...]:
        self.s.plant(plant_id)
        rows = [
            g
            for g in self.s.growth.values()
            if g.plant_id == plant_id
            and g.voided_at is None
            and (since is None or g.happened_at >= since)
        ]
        return tuple(sorted(rows, key=lambda g: (g.happened_at, g.id), reverse=True))

    async def record_diagnosis(
        self,
        actor: Actor,
        plant_id: PlantId,
        content: DiagnosisContent,
        *,
        analysis_id: AnalysisId | None,
    ) -> Diagnosis:
        _need(actor, "record_diagnosis", system=True)
        s = self.s
        s.plant(plant_id)
        new_id = DiagnosisId(s.next_id("diagnosis"))
        superseded = []
        for d in sorted(s.diagnoses.values(), key=lambda d: d.id):
            if (
                d.plant_id == plant_id
                and d.superseded_by is None
                and d.closed_at is None
                and d.content.issue_key == content.issue_key
            ):
                s.diagnoses[d.id] = d.model_copy(update={"superseded_by": new_id})
                superseded.append(d.id)
        due = (
            s.today() + timedelta(days=content.follow_up.due_in_days) if content.follow_up else None
        )
        row = Diagnosis(
            id=new_id,
            plant_id=plant_id,
            analysis_id=analysis_id,
            content=content,
            follow_up_due_on=due,
            recorded_at=s.now(),
            superseded_by=None,
            closed_at=None,
        )
        s.diagnoses[new_id] = row
        s.emit(
            ev.DiagnosisRecordedEvent,
            diagnosis_id=new_id,
            plant_id=plant_id,
            issue_key=content.issue_key,
            pest_type=content.pest_type,
            follow_up_due_on=due,
            follow_up_observation=content.follow_up.observation if content.follow_up else None,
            risks_noticed=content.risks_noticed,
            superseded_ids=tuple(superseded),
        )
        return row

    async def open_diagnosis(self, plant_id: PlantId) -> Diagnosis | None:
        self.s.plant(plant_id)
        rows = [
            d
            for d in self.s.diagnoses.values()
            if d.plant_id == plant_id and d.superseded_by is None and d.closed_at is None
        ]
        return max(rows, key=lambda d: d.id) if rows else None

    async def diagnoses(self, plant_id: PlantId) -> tuple[Diagnosis, ...]:
        self.s.plant(plant_id)
        rows = [d for d in self.s.diagnoses.values() if d.plant_id == plant_id]
        return tuple(sorted(rows, key=lambda d: d.id, reverse=True))

    async def close_diagnosis(self, actor: Actor, diagnosis_id: DiagnosisId) -> None:
        _need(actor, "close_diagnosis", admin=True, system=True)
        d = self.s.diagnoses.get(diagnosis_id)
        if d is None:
            raise NotFound("diagnosis", diagnosis_id)
        if d.closed_at is not None:
            return
        self.s.diagnoses[diagnosis_id] = d.model_copy(update={"closed_at": self.s.now()})
        self.s.emit(ev.DiagnosisClosedEvent, diagnosis_id=diagnosis_id, plant_id=d.plant_id)

    async def record_plan(
        self,
        actor: Actor,
        plant_id: PlantId,
        kind: PlanKind,
        plan: StagedPlan | SecondOpinion,
        *,
        diagnosis_id: DiagnosisId | None = None,
        protocol_id: ProtocolId | None = None,
    ) -> HealthLogEntry:
        _need(actor, "record_plan", system=True)
        self.s.plant(plant_id)
        if isinstance(plan, SecondOpinion) != (kind is PlanKind.second_opinion):
            raise ValidationFailed("plan", "wrong_type_for_kind")
        entry = self._log(
            plant_id,
            actor,
            HealthLogKind.second_opinion if kind is PlanKind.second_opinion else HealthLogKind.plan,
            plan_kind=kind,
            payload=plan.model_dump(mode="json"),
            diagnosis_id=diagnosis_id,
            protocol_id=protocol_id,
        )
        self.s.emit(
            ev.PlanRecordedEvent,
            health_log_id=entry.id,
            plant_id=plant_id,
            plan_kind=kind,
            diagnosis_id=diagnosis_id,
            protocol_id=protocol_id,
        )
        return entry

    async def plans(
        self,
        plant_id: PlantId,
        *,
        since: datetime | None = None,
        kinds: tuple[PlanKind, ...] | None = None,
    ) -> tuple[HealthLogEntry, ...]:
        self.s.plant(plant_id)
        rows = [
            h
            for h in self.s.health_log
            if h.plant_id == plant_id
            and h.plan_kind is not None
            and (kinds is None or h.plan_kind in kinds)
            and (since is None or h.happened_at >= since)
        ]
        return tuple(sorted(rows, key=lambda h: (h.happened_at, h.id), reverse=True))

    async def latest_plan(
        self, plant_id: PlantId, kind: PlanKind | None = None
    ) -> HealthLogEntry | None:
        rows = await self.plans(plant_id, kinds=None if kind is None else (kind,))
        return rows[0] if rows else None

    async def record_review(
        self, actor: Actor, plant_id: PlantId, review: WeeklyReview
    ) -> HealthLogEntry:
        _need(actor, "record_review", system=True)
        self.s.plant(plant_id)
        entry = self._log(
            plant_id, actor, HealthLogKind.weekly_review, payload=review.model_dump(mode="json")
        )
        self.s.emit(ev.ReviewRecordedEvent, health_log_id=entry.id, plant_id=plant_id)
        return entry

    async def latest_review(self, plant_id: PlantId) -> HealthLogEntry | None:
        self.s.plant(plant_id)
        rows = [
            h
            for h in self.s.health_log
            if h.plant_id == plant_id and h.kind is HealthLogKind.weekly_review
        ]
        return max(rows, key=lambda h: (h.happened_at, h.id)) if rows else None

    async def record_photo_comparison(
        self,
        actor: Actor,
        plant_id: PlantId,
        earlier: AttachmentId,
        later: AttachmentId,
        outcome: ComparisonOutcome,
        evidence: str,
        *,
        analysis_id: AnalysisId | None = None,
    ) -> PhotoComparisonRecord:
        _need(actor, "record_photo_comparison", system=True)
        s = self.s
        s.plant(plant_id)
        if outcome is ComparisonOutcome.inconclusive:
            raise Refused("inconclusive_not_recorded")
        for att in (earlier, later):
            if att not in s.attachments:
                raise NotFound("attachment", att)
        row = PhotoComparisonRecord(
            id=ComparisonId(s.next_id("comparison")),
            plant_id=plant_id,
            earlier_attachment_id=earlier,
            later_attachment_id=later,
            outcome=outcome,
            evidence=evidence,
            recorded_at=s.now(),
        )
        s.comparisons[row.id] = row
        s.emit(ev.PhotoComparedEvent, comparison_id=row.id, plant_id=plant_id, outcome=outcome)
        return row

    async def photo_comparisons(self, plant_id: PlantId) -> tuple[PhotoComparisonRecord, ...]:
        self.s.plant(plant_id)
        rows = [c for c in self.s.comparisons.values() if c.plant_id == plant_id]
        return tuple(sorted(rows, key=lambda c: c.id, reverse=True))


# -- tasks ----------------------------------------------------------------------------------------

_DONE_CARE = {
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


@logged("Tasks")
class FakeTasks:
    """Task occurrences: create, complete, undo (through FakeCare), snooze, claims, bulk.

    Needs store.guard (CareGuard) and store.engine (snooze limit, feed advice); with none, every
    completion is fine and snooze is refused."""

    def __init__(self, store: FakeStore, care: FakeCare, health: FakeHealth) -> None:
        self.s = store
        self._care = care
        self._health = health

    # -- system writes -----------------------------------------------------------------------------

    async def create(self, actor: Actor, new: NewOccurrence) -> Occurrence:
        _need(actor, "create_occurrence", system=True)
        s = self.s
        existed = new.idempotency_key in s.idem
        occ = s.add_occurrence(new)
        if existed:
            return occ
        if new.kind is TaskKind.follow_up:
            for other in sorted(s.open_occurrences(new.plant_id), key=lambda o: o.id):
                if (
                    other.id != occ.id
                    and other.kind is TaskKind.follow_up
                    and other.issue_key == new.issue_key
                ):
                    s.resolve(other.id, TaskState.superseded, ResolvedVia.system, None, set())
        s.emit(
            ev.OccurrenceCreatedEvent,
            occurrence_id=occ.id,
            plant_id=occ.plant_id,
            kind=occ.kind,
            origin=occ.origin,
            due_on=occ.due_on,
            latest_on=occ.latest_on,
        )
        return occ

    async def redate(
        self,
        actor: Actor,
        occurrence_id: OccurrenceId,
        *,
        due_on: date,
        earliest_on: date,
        latest_on: date,
        reset_original: bool = False,
    ) -> Occurrence:
        _need(actor, "redate_occurrence", system=True)
        s = self.s
        occ = s.occurrence(occurrence_id)
        if occ.state not in OPEN_STATES:
            raise Conflict("occurrence_not_open", current=occ)
        changes: dict[str, Any] = {
            "due_on": due_on,
            "earliest_on": earliest_on,
            "latest_on": latest_on,
            "state": TaskState.open,
            "snoozed_until": None,
        }
        if reset_original:
            changes["original_latest_on"] = latest_on
        if "pre_snooze" in (occ.payload or {}):
            changes["payload"] = {
                k: v for k, v in (occ.payload or {}).items() if k != "pre_snooze"
            } or None
        occ = occ.model_copy(update=changes)
        s.occurrences[occurrence_id] = occ
        s.emit(
            ev.OccurrenceRedatedEvent,
            occurrence_id=occurrence_id,
            plant_id=occ.plant_id,
            due_on=due_on,
            earliest_on=earliest_on,
            latest_on=latest_on,
        )
        return occ

    def _emit_resolved(
        self,
        occ: Occurrence,
        revision: int,
        *,
        closed_diagnosis_id: DiagnosisId | None = None,
        closed_symptom_ids: tuple[SymptomId, ...] = (),
        resolved_occurrence_ids: tuple[OccurrenceId, ...] = (),
    ) -> None:
        self.s.emit(
            ev.OccurrenceResolvedEvent,
            occurrence_id=occ.id,
            plant_id=occ.plant_id,
            kind=occ.kind,
            origin=occ.origin,
            state=occ.state,
            via=occ.resolved_via,
            by=occ.resolved_by,
            response=occ.response,
            record_ref=occ.resolved_record,
            closed_diagnosis_id=closed_diagnosis_id,
            closed_symptom_ids=closed_symptom_ids,
            resolved_occurrence_ids=resolved_occurrence_ids,
            care_state_revision=revision,
        )

    async def supersede(
        self, actor: Actor, occurrence_id: OccurrenceId, *, by: OccurrenceId | None = None
    ) -> Occurrence:
        _need(actor, "supersede_occurrence", system=True)
        s = self.s
        occ = s.occurrence(occurrence_id)
        if occ.state not in OPEN_STATES:
            raise Conflict("occurrence_not_open", current=occ)
        if by is not None:
            s.occurrence(by)
        new = s.resolve(
            occurrence_id,
            TaskState.superseded,
            ResolvedVia.system,
            None,
            set(),
            record=f"occurrence:{by}" if by is not None else None,
        )
        self._emit_resolved(new, s.revision_of(new.plant_id))
        return new

    async def cancel(self, actor: Actor, occurrence_id: OccurrenceId, *, reason: str) -> Occurrence:
        s = self.s
        occ = s.occurrence(occurrence_id)
        if actor.kind is ActorKind.helper:
            if occ.kind is not TaskKind.follow_up:
                raise PermissionDenied("cancel_occurrence", actor.kind)
        else:
            _need(actor, "cancel_occurrence", admin=True, system=True)
        if occ.state not in OPEN_STATES:
            raise Conflict("occurrence_not_open", current=occ)
        member = actor.member_id
        new = s.resolve(
            occurrence_id,
            TaskState.cancelled,
            ResolvedVia.task if member is not None else ResolvedVia.system,
            member,
            set(),
            cancelled_by=member,
            reason=reason,
        )
        self._emit_resolved(new, s.revision_of(new.plant_id))
        return new

    # -- reads -------------------------------------------------------------------------------------

    async def get(self, occurrence_id: OccurrenceId) -> Occurrence:
        return self.s.occurrence(occurrence_id)

    async def open_for_plant(self, plant_id: PlantId) -> tuple[Occurrence, ...]:
        return tuple(sorted(self.s.open_occurrences(plant_id), key=lambda o: o.id))

    async def open_all(self) -> tuple[Occurrence, ...]:
        return tuple(sorted(self.s.open_occurrences(), key=lambda o: o.id))

    async def due_on(self, day: date, *, include_overdue: bool = True) -> tuple[Occurrence, ...]:
        out = []
        for o in self.s.open_occurrences():
            overdue_key = (
                o.snoozed_until if o.state is TaskState.snoozed and o.snoozed_until else o.latest_on
            )
            if o.includes(day) or (include_overdue and overdue_key < day):
                out.append(o)
        return tuple(sorted(out, key=lambda o: o.id))

    async def resolved_between(self, start: date, end: date) -> tuple[Occurrence, ...]:
        zone = self.s.zone()
        out = [
            o
            for o in self.s.occurrences.values()
            if o.resolved_at is not None and start <= local_date(o.resolved_at, zone) <= end
        ]
        return tuple(sorted(out, key=lambda o: o.id))

    async def with_latest_between(self, start: date, end: date) -> tuple[Occurrence, ...]:
        out = [o for o in self.s.occurrences.values() if start <= o.original_latest_on <= end]
        return tuple(sorted(out, key=lambda o: o.id))

    async def batch(self, batch_id: BatchId) -> tuple[Occurrence, ...]:
        return tuple(
            sorted(
                (o for o in self.s.occurrences.values() if o.batch_id == batch_id),
                key=lambda o: o.id,
            )
        )

    # -- completion --------------------------------------------------------------------------------

    @staticmethod
    def _already(occ: Occurrence) -> AlreadyResolved:
        assert occ.resolved_at is not None and occ.resolved_via is not None
        return AlreadyResolved(
            by=occ.resolved_by, at=occ.resolved_at, via=occ.resolved_via, state=occ.state
        )

    async def _check(
        self, actor: Actor, occurrence_id: OccurrenceId, seen: int
    ) -> Fine | AlreadyResolved | AdviceChanged:
        if self.s.guard is None:
            return Fine()
        # The answer goes to the acting member: its evidence is in their language (i18n.md §4).
        lang = self.s.member(actor.member_id).language if actor.member_id else Language.en
        return await self.s.guard.can_complete(occurrence_id, seen, lang=lang)

    async def complete(
        self,
        actor: Actor,
        occurrence_id: OccurrenceId,
        seen_care_revision: int,
        response: CompletionInput,
        *,
        operation_id: OperationId,
        override_stale: bool = False,
    ) -> CompletionResult:
        _need(actor, "complete", admin=True, member=True)
        s = self.s
        key = f"complete:{operation_id}"
        if key in s.ops:
            return s.ops[key]  # type: ignore[no-any-return]
        occ = s.occurrence(occurrence_id)
        if occ.state not in OPEN_STATES:
            result: CompletionResult = self._already(occ)
            s.ops[key] = result
            return result
        check = await self._check(actor, occurrence_id, seen_care_revision)
        if isinstance(check, AlreadyResolved):
            return check
        if isinstance(check, AdviceChanged) and not (
            override_stale and occ.kind in (TaskKind.water, TaskKind.refill)
        ):
            return check
        result = await self._do_complete(
            actor, occ, response, origin=CareOrigin.task, via=ResolvedVia.task
        )
        s.ops[key] = result
        return result

    async def _do_complete(
        self,
        actor: Actor,
        occ: Occurrence,
        resp: CompletionInput,
        *,
        origin: CareOrigin,
        via: ResolvedVia,
        batch_id: BatchId | None = None,
        emit: bool = True,
        side_resolved: set[OccurrenceId] | None = None,
    ) -> Completed:
        s = self.s
        kind = occ.kind
        if resp.response not in TASK_RESPONSES[kind]:
            raise ValidationFailed("response", "not_for_kind")
        bumped: set[PlantId] = set()
        plant_id = occ.plant_id
        record: str | None = None
        observed: ObservationKind | None = None
        closed_diag: DiagnosisId | None = None
        closed_syms: tuple[SymptomId, ...] = ()
        care = self._care
        side: set[OccurrenceId] = set()  # other open occurrences the care entry resolved

        def log(care_kind: CareKind, **extra: Any) -> str:
            entry, resolved = care.log_entry(
                actor,
                plant_id,
                CareInput(kind=care_kind, amount_ml=resp.amount_ml, **extra),
                bumped,
                origin=origin,
                occurrence_id=occ.id,
                batch_id=batch_id,
                happened_at=resp.happened_at,
            )
            side.update(resolved)
            return f"care:{entry.id}"

        if resp.response is TaskResponse.reading:
            if resp.check_kind is None:
                raise ValidationFailed("check_kind", "required")
            _, rr = await care.record(
                actor,
                plant_id,
                ReadingInput(
                    check_kind=resp.check_kind, level=resp.level, meter_value=resp.meter_value
                ),
                bumped,
                occurrence_id=occ.id,
                happened_at=resp.happened_at,
            )
            record = f"reading:{rr.reading.id}"
            side.update(rr.resolved_occurrence_ids)
            if kind in (TaskKind.water, TaskKind.refill):  # "Not yet": the task stays open
                rr = rr.model_copy(update={"care_state_revision": s.revision_of(plant_id)})
                care.emit_reading(rr)
                return Completed(
                    occurrence=s.occurrence(occ.id),
                    record_ref=record,
                    care_state_revision=s.revision_of(plant_id),
                )
        elif kind in (TaskKind.water, TaskKind.refill):
            record = log(CareKind.water if kind is TaskKind.water else CareKind.refill)
        elif kind is TaskKind.feed:
            strength = resp.strength
            if strength is None:
                feed = (
                    (await s.engine.guarded_advice(plant_id)).feed
                    if s.engine is not None
                    else FeedAdvice.full
                )
                strength = FeedStrength.half if feed is FeedAdvice.half else FeedStrength.full
            record = log(CareKind.feed, strength=strength)
        elif kind in _DONE_CARE:
            record = log(_DONE_CARE[kind])
        elif kind in (TaskKind.pest_check, TaskKind.pest_inspection, TaskKind.repot_check):
            if kind is not TaskKind.repot_check:
                result = (
                    CheckResult.nothing_found
                    if resp.response is TaskResponse.nothing_found
                    else CheckResult.found_something
                )
                record = log(CareKind.pest_check, check_result=result)
        elif resp.response is TaskResponse.observed:
            if resp.observation is None:
                raise ValidationFailed("observation", "required")
            observed = resp.observation
            if resp.observation is ObservationKind.new_growth:
                row = self._health.add_growth(actor, plant_id, None, resp.happened_at, occ.id)
                record = f"growth:{row.id}"
            elif resp.observation is ObservationKind.symptom_gone:
                closed_diag, closed_syms = self._close_for(occ)
        elif resp.response is TaskResponse.photo_sent:
            if resp.attachment_id is None or resp.attachment_id not in s.attachments:
                raise ValidationFailed("attachment_id", "required")
            record = f"attachment:{resp.attachment_id}"
        elif kind is TaskKind.intake_question:
            fact = LazyFact((occ.payload or {})["fact"])
            if s.facts.get(plant_id, {}).get(fact) is not FactState.answered:  # rule 8
                s.facts.setdefault(plant_id, {})[fact] = FactState.skipped
        # not_now, acknowledged, risk_fix and seasonal_advice: the response only
        assert actor.member_id is not None
        new = s.resolve(
            occ.id,
            TaskState.done,
            via,
            actor.member_id,
            bumped,
            response=resp.response,
            record=record,
            batch_id=batch_id,
            observed=observed,
        )
        revision = s.revision_of(plant_id)
        if side_resolved is not None:
            side_resolved.update(side)
        if emit:
            self._emit_resolved(
                new,
                revision,
                closed_diagnosis_id=closed_diag,
                closed_symptom_ids=closed_syms,
                resolved_occurrence_ids=tuple(sorted(side)),
            )
        return Completed(occurrence=new, record_ref=record, care_state_revision=revision)

    def _close_for(self, occ: Occurrence) -> tuple[DiagnosisId | None, tuple[SymptomId, ...]]:
        s = self.s
        diag: Diagnosis | None = None
        ref = occ.source_ref or ""
        if ref.startswith("diagnosis:") and DiagnosisId(int(ref.split(":")[1])) in s.diagnoses:
            diag = s.diagnoses[DiagnosisId(int(ref.split(":")[1]))]
        else:
            rows = [
                d
                for d in s.diagnoses.values()
                if d.plant_id == occ.plant_id and d.superseded_by is None and d.closed_at is None
            ]
            diag = max(rows, key=lambda d: d.id) if rows else None
        closed_diag: DiagnosisId | None = None
        if diag is not None and diag.closed_at is None:
            s.diagnoses[diag.id] = diag.model_copy(update={"closed_at": s.now()})
            closed_diag = diag.id
        syms = []
        for sym in sorted(s.symptoms.values(), key=lambda x: x.id):
            if (
                sym.plant_id == occ.plant_id
                and sym.closed_at is None
                and sym.recorded_at <= s.now()
            ):
                s.symptoms[sym.id] = sym.model_copy(update={"closed_at": s.now()})
                syms.append(sym.id)
        return closed_diag, tuple(syms)

    async def complete_bulk(
        self, actor: Actor, occurrence_ids: tuple[OccurrenceId, ...], *, operation_id: OperationId
    ) -> BulkResult:
        _need(actor, "complete_bulk", admin=True, member=True)
        s = self.s
        key = f"bulk:{operation_id}"
        if key in s.ops:
            return s.ops[key]  # type: ignore[no-any-return]
        completed: list[Completed] = []
        skipped: list[BulkSkip] = []
        batch_id: BatchId | None = None
        side_resolved: set[OccurrenceId] = set()
        for oid in occurrence_ids:
            occ = s.occurrences.get(oid)
            if occ is None:
                skipped.append(BulkSkip(occurrence_id=oid, reason="not_found"))
            elif occ.kind not in (TaskKind.water, TaskKind.refill):
                skipped.append(BulkSkip(occurrence_id=oid, reason="not_watering"))
            elif occ.state not in OPEN_STATES:
                skipped.append(BulkSkip(occurrence_id=oid, reason="already_resolved"))
            else:
                check = await self._check(actor, oid, s.revision_of(occ.plant_id))
                if isinstance(check, AdviceChanged):
                    skipped.append(BulkSkip(occurrence_id=oid, reason="advice_changed"))
                    continue
                if batch_id is None:
                    batch_id = s.new_batch_id()
                completed.append(
                    await self._do_complete(
                        actor,
                        occ,
                        CompletionInput(response=TaskResponse.watered),
                        origin=CareOrigin.bulk,
                        via=ResolvedVia.bulk,
                        batch_id=batch_id,
                        emit=False,
                        side_resolved=side_resolved,
                    )
                )
        result = BulkResult(batch_id=batch_id, completed=tuple(completed), skipped=tuple(skipped))
        if completed:
            assert batch_id is not None and actor.member_id is not None
            entries = sorted(e.id for e in s.care_entries.values() if e.batch_id == batch_id)
            s.emit(
                ev.BulkCompletedEvent,
                batch_id=batch_id,
                occurrence_ids=tuple(c.occurrence.id for c in completed),
                entry_ids=tuple(entries),
                plant_ids=tuple(sorted({c.occurrence.plant_id for c in completed})),
                member_id=actor.member_id,
                resolved_occurrence_ids=tuple(sorted(side_resolved)),
            )
        s.ops[key] = result
        return result

    # -- snooze and claims -------------------------------------------------------------------------

    async def snooze(self, actor: Actor, occurrence_id: OccurrenceId, until: date) -> Occurrence:
        _need(actor, "snooze", admin=True, member=True)
        s = self.s
        occ = s.occurrence(occurrence_id)
        if occ.state not in OPEN_STATES:
            raise Conflict("occurrence_not_open", current=occ)
        if until <= s.today():
            raise ValidationFailed("until", "not_after_today")
        if s.today() < occ.earliest_on:  # a snoozed one's earliest_on is its snoozed_until
            raise Refused("not_open_yet")
        limit = await s.engine.snooze_limit(occurrence_id) if s.engine is not None else None
        if limit is None:
            raise Refused("not_allowed")
        if until > limit:
            raise Refused("past_limit")
        claim = occ.claim
        if claim is not None and claim.state is not ClaimState.released:
            claim = claim.model_copy(update={"state": ClaimState.released})
        payload = dict(occ.payload or {})
        payload.setdefault("pre_snooze", [occ.earliest_on.isoformat(), occ.latest_on.isoformat()])
        occ = occ.model_copy(
            update={
                "payload": payload,
                "state": TaskState.snoozed,
                "snoozed_until": until,
                "earliest_on": until,
                "latest_on": max(occ.latest_on, until),
                "claim": claim,
            }
        )
        s.occurrences[occurrence_id] = occ
        s.emit(
            ev.OccurrenceSnoozedEvent,
            occurrence_id=occurrence_id,
            plant_id=occ.plant_id,
            until=until,
        )
        return occ

    async def claim(self, actor: Actor, occurrence_id: OccurrenceId) -> Occurrence:
        _need(actor, "claim", admin=True, member=True)
        s = self.s
        occ = s.occurrence(occurrence_id)
        if occ.kind not in (TaskKind.water, TaskKind.refill):
            raise Refused("not_claimable")
        if occ.state not in OPEN_STATES:
            raise Conflict("occurrence_not_open", current=occ)
        current = occ.claim
        if (
            current is not None
            and current.state in (ClaimState.active, ClaimState.expired_unconfirmed)
            and current.member_id != actor.member_id
        ):
            raise Refused("already_claimed")
        assert actor.member_id is not None
        claim = Claim(
            member_id=actor.member_id,
            claimed_at=s.now(),
            expires_at=s.now() + DEFAULTS.claim_ttl,
            state=ClaimState.active,
        )
        occ = occ.model_copy(update={"claim": claim})
        s.occurrences[occurrence_id] = occ
        s.emit(
            ev.ClaimMadeEvent,
            occurrence_id=occurrence_id,
            plant_id=occ.plant_id,
            member_id=actor.member_id,
            expires_at=claim.expires_at,
        )
        return occ

    def _live_claim(self, occ: Occurrence) -> Claim:
        if occ.claim is None or occ.claim.state is ClaimState.released:
            raise Refused("no_claim")
        return occ.claim

    async def release_claim(self, actor: Actor, occurrence_id: OccurrenceId) -> Occurrence:
        _need(actor, "release_claim", admin=True, member=True)
        s = self.s
        occ = s.occurrence(occurrence_id)
        claim = self._live_claim(occ)
        if actor.kind is not ActorKind.admin and claim.member_id != actor.member_id:
            raise PermissionDenied("release_claim", actor.kind)
        s.release_claim_of(occurrence_id)
        s.emit(
            ev.ClaimReleasedEvent,
            occurrence_id=occurrence_id,
            plant_id=occ.plant_id,
            member_id=claim.member_id,
            reason="released",
        )
        return s.occurrence(occurrence_id)

    async def answer_claim(
        self,
        actor: Actor,
        occurrence_id: OccurrenceId,
        *,
        watered: bool,
        happened_at: datetime | None = None,
    ) -> CompletionResult:
        _need(actor, "answer_claim", admin=True, member=True)
        s = self.s
        occ = s.occurrence(occurrence_id)
        claim = self._live_claim(occ)
        if claim.member_id != actor.member_id:
            raise PermissionDenied("answer_claim", actor.kind)
        if not watered:
            s.release_claim_of(occurrence_id)
            s.emit(
                ev.ClaimReleasedEvent,
                occurrence_id=occurrence_id,
                plant_id=occ.plant_id,
                member_id=claim.member_id,
                reason="not_watered",
            )
            return Completed(
                occurrence=s.occurrence(occurrence_id),
                record_ref=None,
                care_state_revision=s.revision_of(occ.plant_id),
            )
        return await self.complete(
            actor,
            occurrence_id,
            s.revision_of(occ.plant_id),
            CompletionInput(response=TaskResponse.watered, happened_at=happened_at),
            operation_id=OperationId(f"claim:{occurrence_id}:{claim.claimed_at:%Y%m%dT%H%M%S}"),
            override_stale=True,
        )

    async def expire_claims(self, now: datetime) -> tuple[OccurrenceId, ...]:
        s = self.s
        expired = []
        for occ in sorted(s.occurrences.values(), key=lambda o: o.id):
            c = occ.claim
            if (
                occ.state in OPEN_STATES
                and c is not None
                and c.state is ClaimState.active
                and c.expires_at <= now
            ):
                s.occurrences[occ.id] = occ.model_copy(
                    update={"claim": c.model_copy(update={"state": ClaimState.expired_unconfirmed})}
                )
                expired.append(
                    ev.ExpiredClaim(
                        occurrence_id=occ.id, plant_id=occ.plant_id, member_id=c.member_id
                    )
                )
        if expired:
            s.emit(ev.ClaimExpiredEvent, expired=tuple(expired))
        return tuple(e.occurrence_id for e in expired)


class FakeServices:
    """All services fakes on one shared store.

    The FakeEngine (tests.fakes.engine) registers itself as store.guard and store.engine."""

    def __init__(
        self, clock: Clock, *, default_time_zone: str = "UTC", admin_telegram_id: int = 100001
    ) -> None:
        self.store = FakeStore(
            clock, default_time_zone=default_time_zone, admin_telegram_id=admin_telegram_id
        )
        self.users = FakeUsers(self.store)
        self.household = FakeHousehold(self.store)
        self.inventory = FakeInventory(self.store)
        self.care = FakeCare(self.store)
        self.health = FakeHealth(self.store)
        self.notes = FakeNotes(self.store)
        self.tasks = FakeTasks(self.store, self.care, self.health)
        self.photos = FakePhotos(self.store)
        self.message_map = FakeMessageMap(self.store)

    @property
    def bundle(self) -> ServicesBundle:
        return ServicesBundle(
            users=self.users,
            household=self.household,
            inventory=self.inventory,
            care=self.care,
            health=self.health,
            notes=self.notes,
            tasks=self.tasks,
            photos=self.photos,
            message_map=self.message_map,
        )


class FakeServicesArrange:
    """ServicesArrange: the wired bundle, the canonical household's IDs, a member actor each, the events."""

    def __init__(
        self, services: FakeServices, ids: Mapping[str, int], admin: Actor, helper: Actor
    ) -> None:
        self.services = services
        self.bundle = services.bundle
        self.ids = ids
        self.admin = admin
        self.helper = helper

    async def events(self, event_type: str) -> list[Any]:
        return [e for e in self.services.store.events if e.event_type == event_type]

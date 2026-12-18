"""Occurrences from decisions, readings, plants, diagnoses and recurrence (care-rules.md sections 7, 10).

Every method is safe to run twice: occurrences carry idempotency keys, and what is re-dated is re-dated
only when it differs from what the rules now say.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Literal

from plantnurse.clock import local_date
from plantnurse.config import DEFAULTS
from plantnurse.container import Container
from plantnurse.domain import events as ev
from plantnurse.domain.actor import SYSTEM, Actor
from plantnurse.domain.engine import Decision, DecisionStore, Engine, EvaluationState
from plantnurse.domain.enums import (
    CHORE_KINDS as DOMAIN_CHORE_KINDS,
)
from plantnurse.domain.enums import (
    CareKind,
    CareOrigin,
    ChoreCadence,
    DecisionAction,
    FeedAdvice,
    GrowingMedium,
    HumidityNeed,
    PlantStatus,
    ReadingMeaning,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from plantnurse.domain.ids import OccurrenceId, PlantId, ReadingId
from plantnurse.domain.light_weather import growing_start
from plantnurse.domain.services import (
    Care,
    CareEntry,
    Inventory,
    NewOccurrence,
    Occurrence,
    Plant,
    Tasks,
)
from plantnurse.engine.care_windows import constants as k
from plantnurse.engine.care_windows.cadence import Cadences, interval_days
from plantnurse.engine.care_windows.calibration import assign_days
from plantnurse.engine.care_windows.part import CareWindowsImpl
from plantnurse.engine.estimator.model import round_half_up
from plantnurse.engine.estimator.service import EstimatorService
from plantnurse.engine.guards.facts import load_facts
from plantnurse.state import JsonValue

logger = logging.getLogger(__name__)

DECISION_KINDS = (TaskKind.water, TaskKind.refill, TaskKind.check, TaskKind.reservoir_check)
WATERING_CARE = (CareKind.water, CareKind.refill, CareKind.water_change)
OPEN_STATES = (TaskState.open, TaskState.snoozed)
CHORE_KINDS = tuple(k.CHORE_INTERVAL_DAYS)
MEDIUM_CHORES = (TaskKind.water_change, TaskKind.flush)  # decided by the growing medium alone


# the open chores whose applicability depends on the profile, the weather or a guard (the rest need no state)
_STATE_KINDS = frozenset({TaskKind.mist, TaskKind.humidity_care, TaskKind.feed})


@dataclass(frozen=True)
class _Want:
    """The one watering or check occurrence a plant should have from its decision."""

    kind: TaskKind
    due: date
    key: str | None  # None: only an existing occurrence is re-dated
    source_ref: str | None = None


class Planner:
    def __init__(self, container: Container, part: CareWindowsImpl) -> None:
        self.c = container
        self.part = part
        self.deps = part.deps
        self.state = container.state_for(k.PACKAGE)
        self.cadences = Cadences(container)

    # -- small helpers --------------------------------------------------------------------------

    async def _get(self, key: str) -> JsonValue | None:
        async with self.c.db.session() as session:
            return await self.state.get(session, key)

    async def _set(self, key: str, value: JsonValue) -> None:
        async with self.c.db.transaction() as session:
            await self.state.set(session, key, value)

    async def _del(self, key: str) -> None:
        async with self.c.db.transaction() as session:
            await self.state.delete(session, key)

    async def _plant(self, plant_id: PlantId) -> Plant | None:
        """The plant when it exists and is active: the engine creates nothing for any other."""
        try:
            plant = await self.deps.get(Inventory).plant(plant_id)
        except NotFound:
            return None
        return None if plant.archived_at is not None else plant

    async def _active(self) -> tuple[Plant, ...]:
        return tuple(sorted(await self.deps.get(Inventory).plants(), key=lambda p: p.id))

    async def _supersede(self, occ: Occurrence, by: OccurrenceId | None = None) -> None:
        try:
            await self.deps.get(Tasks).supersede(SYSTEM, occ.id, by=by)
        except Conflict:  # resolved meanwhile: nothing to do
            return

    @staticmethod
    def _check_kind(plant: Plant) -> TaskKind:
        reservoir = plant.medium is GrowingMedium.clay_pebbles_reservoir
        return TaskKind.reservoir_check if reservoir else TaskKind.check

    @staticmethod
    def _watering_kind(plant: Plant) -> TaskKind:
        reservoir = plant.medium is GrowingMedium.clay_pebbles_reservoir
        return TaskKind.refill if reservoir else TaskKind.water

    async def _troubled(self, plant_id: PlantId) -> bool:
        """Stressed, critical, new or calibrating: such a plant needs a ready reading before water."""
        facts = await load_facts(self.deps, plant_id)
        return (
            facts.plant.status is not PlantStatus.healthy
            or facts.start is None
            or facts.completed_cycles < DEFAULTS.calibration_cycles
        )

    # -- the watering or check occurrence of a plant (decision origin) ----------------------------

    def _floor_key(self, plant_id: PlantId) -> str:
        return f"{k.STATE_PREFIX}recheck:{plant_id}"

    def _cleared_key(self, plant_id: PlantId) -> str:
        """The ID of the ready reading that cleared the floor: an older reading's repeated event must not
        set it again (events are delivered at least once, in any order)."""
        return f"{k.STATE_PREFIX}recheck_cleared:{plant_id}"

    async def _floor(self, plant_id: PlantId, today: date) -> tuple[date, int] | None:
        """The earliest day of the next check after a not-ready or wet reading; None once it has passed."""
        raw = await self._get(self._floor_key(plant_id))
        if not isinstance(raw, dict):
            return None
        not_before, reading_id = raw.get("not_before"), raw.get("reading_id")
        if not isinstance(not_before, str) or not isinstance(reading_id, int):
            return None
        day = date.fromisoformat(not_before)
        return (day, reading_id) if day >= today else None

    async def _wanted(
        self,
        plant: Plant,
        today: date,
        mine: list[Occurrence],
    ) -> _Want | Literal["drop"] | None:
        decision = await self.deps.get(DecisionStore).current(plant.id, today)
        floor = await self._floor(plant.id, today)
        watering, check = self._watering_kind(plant), self._check_kind(plant)
        if floor is not None and await self._troubled(plant.id):
            due = floor[0]
            if decision is not None and decision.action is DecisionAction.check_first:
                due = max(due, decision.due_on)
            return _Want(
                check, due, f"engine:recheck:{floor[1]}:{check.value}", f"reading:{floor[1]}"
            )
        want: _Want | None = None
        if decision is not None and await self._watered_since(plant.id, decision.made_at):
            return "drop"  # advice made before the watering: no item until a newer decision exists
        if decision is not None and await self._watering_voided_since(plant.id, decision.made_at):
            return None  # made with a watering that is now undone: keep what the undo reopened
        if decision is not None:
            kinds = {DecisionAction.water: watering, DecisionAction.check_first: check}
            if decision.action in kinds:
                kind = kinds[decision.action]
                want = _Want(
                    kind,
                    decision.due_on,
                    f"engine:decision:{decision.id}:{kind.value}",
                    f"decision:{decision.id}",
                )
            else:  # a guard's skip or an alert: no task; a "not yet" skip gives its item early
                want = await self._after_guard(plant, decision) or await self._early(
                    plant, decision, today
                )
                if want is None:
                    return "drop"
        elif floor is not None and mine:  # a healthy plant's open item, after "Not yet"
            want = _Want(mine[0].kind, mine[0].due_on, None)
        if want is not None and floor is not None and floor[0] > want.due:
            want = _Want(
                want.kind,
                floor[0],
                # the decision is in the key: one superseded by a later "skip" must not block the next
                f"engine:recheck:{floor[1]}:{want.kind.value}:{decision.id if decision else 0}",
                f"reading:{floor[1]}",  # undoing the reading cancels the item made from it
            )
        return want

    async def _after_guard(self, plant: Plant, decision: Decision) -> _Want | None:
        """A skip a guard made has no say once the guards agree with what was proposed: a watering voided
        after the decision lifts its 12-hour hold, and the item the decision asked for comes back
        (services.md care undo rule 4; care-rules.md 9 rule 3, 10)."""
        proposed = {
            o.from_action for o in decision.guard_overrides if o.to_action is decision.action
        }
        kinds = {
            DecisionAction.water: self._watering_kind(plant),
            DecisionAction.check_first: self._check_kind(plant),
        }
        if not proposed & kinds.keys():
            return None
        advice = await self.deps.get(Engine).guarded_advice(plant.id)
        if advice.action not in proposed or advice.action not in kinds:
            return None
        kind = kinds[advice.action]
        return _Want(
            kind,
            advice.next_on or decision.due_on,
            f"engine:decision:{decision.id}:{kind.value}",
            f"decision:{decision.id}",
        )

    async def _early(self, plant: Plant, decision: Decision, today: date) -> _Want | None:
        """A "not yet" skip (no guard made it) gives its watering or check from the earliest day of the
        window of its due day, so a care day inside the window can take it (care-rules.md 7.1, 10; engine.md
        section 4 rule 1). The kind is the guarded advice's; windows that open on the due day (a stressed
        or drought-tolerant plant) never come early."""
        if decision.action is not DecisionAction.skip or decision.guard_overrides:
            return None
        windows = {
            kind: await self.part.window_for(kind, TaskOrigin.decision, plant.id, decision.due_on)
            for kind in (self._watering_kind(plant), self._check_kind(plant))
        }
        if all(w.earliest_on > today for w in windows.values()):
            return None  # the usual case: asked before the (costly) guarded advice
        advice = await self.deps.get(Engine).guarded_advice(plant.id)
        if advice.action is DecisionAction.check_first:
            kind = self._check_kind(plant)
        elif advice.action is DecisionAction.water:  # no guard stands in the way
            kind = self._watering_kind(plant)
        else:  # a guard's skip, or an alert: nothing is asked early
            return None
        if windows[kind].earliest_on > today:
            return None
        return _Want(
            kind,
            decision.due_on,
            f"engine:decision:{decision.id}:{kind.value}",
            f"decision:{decision.id}",
        )

    async def _watered_since(self, plant_id: PlantId, made_at: datetime) -> bool:
        """A non-voided watering of any origin was recorded after the decision was made. A tie counts as
        later: one clock reading for both means the decision was made without seeing the watering."""
        # 31 days back by happened_at is enough: the re-evaluation the entry queued corrects anything older
        entries = await self.deps.get(Care).entries(plant_id, since=made_at - timedelta(days=31))
        return any(
            e.kind in (CareKind.water, CareKind.refill) and e.recorded_at >= made_at
            for e in entries
        )

    async def _watering_voided_since(self, plant_id: PlantId, made_at: datetime) -> bool:
        """A watering the decision was made with (recorded at or before it) was voided after it: the
        decision is stale until the re-evaluation the void queued replaces it (care-rules.md 9 rule 3)."""
        entries = await self.deps.get(Care).entries(
            plant_id, since=made_at - timedelta(days=31), include_voided=True
        )
        return any(
            e.kind in (CareKind.water, CareKind.refill)
            and e.voided_at is not None
            and e.recorded_at <= made_at < e.voided_at
            for e in entries
        )

    async def _drop_stale(
        self, plant_id: PlantId, open_: tuple[Occurrence, ...]
    ) -> tuple[Occurrence, ...]:
        """Supersede what the guards no longer allow: a must-do watering after a veto or a later not-ready
        reading (skip; a stale ready reading is "check first" and keeps its item) and a feed chore
        while feeding is held (care-rules.md 4.8, 10). Returns what is still open."""
        ready = [
            o
            for o in open_
            if o.origin is TaskOrigin.ready_reading and o.kind in (TaskKind.water, TaskKind.refill)
        ]
        feeds = [o for o in open_ if o.kind is TaskKind.feed and o.origin is TaskOrigin.recurrence]
        if not ready and not feeds:
            return open_
        advice = await self.deps.get(Engine).guarded_advice(plant_id)
        gone = [
            *(ready if advice.action is DecisionAction.skip else []),
            *(feeds if advice.feed is FeedAdvice.held else []),
        ]
        for occ in gone:
            await self._supersede(occ)
            if occ.kind is TaskKind.feed:  # a recurrence chore: its key must not block the next one
                await self._new_chore_key(occ)
        return tuple(o for o in open_ if o not in gone)

    async def sync_plant(self, plant_id: PlantId, today: date | None = None) -> None:
        """Bring the plant's watering or check occurrence in line with its current decision."""
        plant = await self._plant(plant_id)
        if plant is None:
            return
        today = today or await self.deps.today()
        tasks = self.deps.get(Tasks)
        open_ = await tasks.open_for_plant(plant_id)
        open_ = await self._drop_stale(plant_id, open_)
        if plant.medium is GrowingMedium.water_culture:
            for occ in open_:  # no check kind belongs to water culture (care-rules.md 1 rule 1)
                if occ.kind in (TaskKind.check, TaskKind.reservoir_check):
                    await self._supersede(occ)
            return  # its water change is a recurrence
        mine = [o for o in open_ if o.origin is TaskOrigin.decision and o.kind in DECISION_KINDS]
        if any(o.origin in (TaskOrigin.first_check, TaskOrigin.ready_reading) for o in open_):
            for (
                occ
            ) in mine:  # a first check or a must-do watering stands in for the decision's item
                await self._supersede(occ)
            return
        want = await self._wanted(plant, today, mine)
        if want is None:
            return  # no decision yet: leave what is there
        if want == "drop":
            for occ in mine:
                await self._supersede(occ)
            return
        cur = next((o for o in mine if o.kind is want.kind), None)
        if (
            cur is not None
        ):  # one item per kind: an undo that reopened one beside a fresh one leaves one
            for extra in mine:
                if extra.kind is want.kind and extra.id != cur.id:
                    await self._supersede(extra, by=cur.id)
        win = await self.part.window_for(want.kind, TaskOrigin.decision, plant_id, want.due)
        if cur is None:  # nothing of this kind: what is there is replaced
            if want.key is None:
                return
            new = await tasks.create(
                SYSTEM,
                NewOccurrence(
                    plant_id=plant_id,
                    kind=want.kind,
                    origin=TaskOrigin.decision,
                    due_on=want.due,
                    earliest_on=win.earliest_on,
                    latest_on=win.latest_on,
                    idempotency_key=want.key,
                    source_ref=want.source_ref,
                ),
            )
            if new.state in OPEN_STATES:
                for old in mine:
                    await self._supersede(old, by=new.id)
            return
        same_window = (cur.earliest_on, cur.latest_on) == (win.earliest_on, win.latest_on)
        if cur.due_on == want.due and (same_window or cur.state is TaskState.snoozed):
            return
        if (
            cur.due_on <= today
            and want.due <= today
            and (cur.state is TaskState.snoozed or win.latest_on >= cur.latest_on)
        ):
            return  # due now or overdue stays as it is, only a narrower window goes through; no sliding
        try:
            await tasks.redate(
                SYSTEM,
                cur.id,
                due_on=want.due,
                earliest_on=win.earliest_on,
                latest_on=win.latest_on,
                reset_original=cur.due_on != want.due or win.latest_on < cur.original_latest_on,
            )
        except Conflict:
            return

    async def on_reading(self, event: ev.ReadingRecordedEvent) -> None:
        """A not-ready or wet reading sets the earliest day of the next check (care-rules.md 7.3)."""
        await self._apply_reading(
            event.plant_id, event.reading_id, event.meaning, event.occurred_at
        )

    async def _apply_reading(
        self, plant_id: PlantId, reading_id: ReadingId, meaning: ReadingMeaning, at: datetime
    ) -> None:
        plant = await self._plant(plant_id)
        if plant is None:
            return
        raw = await self._get(self._floor_key(plant.id))
        stored = raw.get("reading_id") if isinstance(raw, dict) else None
        cleared = await self._get(self._cleared_key(plant.id))
        newest = max(
            (x for x in (stored, cleared) if isinstance(x, int) and not isinstance(x, bool)),
            default=None,
        )
        if newest is not None and newest > int(reading_id):
            pass  # a repeat of an older reading's event: the newer reading's floor (or clearing) stands
        elif meaning is ReadingMeaning.ready:
            await self._del(self._floor_key(plant.id))
            await self._set(self._cleared_key(plant.id), int(reading_id))
        else:
            days = await self.deps.get(Engine).next_check_in_days(plant.id, meaning)
            if await self._troubled(plant.id):
                days = min(k.TROUBLE_NEXT_CHECK_CAP_DAYS, days)
            base = local_date(at, await self.deps.zone())
            await self._set(
                self._floor_key(plant.id),
                {
                    "not_before": (base + timedelta(days=days)).isoformat(),
                    "reading_id": int(reading_id),
                },
            )
            await self._del(self._cleared_key(plant.id))
        await self.sync_plant(plant.id)

    async def on_voided(self, event: ev.VoidedEvent) -> None:
        for plant_id in event.plant_ids:
            raw = await self._get(self._floor_key(plant_id))
            if (
                event.target_kind == "reading"
                and isinstance(raw, dict)
                and raw.get("reading_id") in {int(r) for r in event.record_ids}
            ):
                await self._del(self._floor_key(plant_id))  # undoing a reading undoes its effect
            if event.target_kind == "reading" and await self._get(self._cleared_key(plant_id)) in {
                int(r) for r in event.record_ids
            }:
                await self._del(self._cleared_key(plant_id))
            await self.sync_plant(plant_id)

    # -- first check -------------------------------------------------------------------------------

    async def ensure_first_check(self, plant: Plant) -> None:
        """A new plant (no cycle) gets one first check, due the day after it was created."""
        if plant.medium is GrowingMedium.water_culture:
            return
        if (await self.deps.get(Care).care_cycle(plant.id)).started_by is not None:
            return
        kind = self._check_kind(plant)
        due = local_date(plant.added_at, await self.deps.zone()) + timedelta(
            days=k.FIRST_CHECK_DELAY_DAYS
        )
        win = await self.part.window_for(kind, TaskOrigin.first_check, plant.id, due)
        await self._create_after_archive(
            NewOccurrence(
                plant_id=plant.id,
                kind=kind,
                origin=TaskOrigin.first_check,
                due_on=due,
                earliest_on=win.earliest_on,
                latest_on=win.latest_on,
                idempotency_key=f"engine:first_check:{plant.id}",
            )
        )

    async def _create_after_archive(self, new: NewOccurrence) -> Occurrence:
        """Tasks.create hands back the row of a known key, so one an archive cancelled would hide the
        occurrence a restore must make again (services.md section 7): try the next key (":a1", ...) until
        the row is not an archived one. Stateless, so a repeat finds the same row."""
        tasks = self.deps.get(Tasks)
        occ = await tasks.create(SYSTEM, new)
        n = 0
        while occ.state is TaskState.cancelled and occ.cancel_reason == k.CANCEL_ARCHIVED:
            n += 1
            occ = await tasks.create(
                SYSTEM, new.model_copy(update={"idempotency_key": f"{new.idempotency_key}:a{n}"})
            )
        return occ

    # -- calibration -------------------------------------------------------------------------------

    async def reconcile_calibration(self, today: date) -> None:
        """One extra check in each of a plant's first three cycles, at most five due per day."""
        care, tasks = self.deps.get(Care), self.deps.get(Tasks)
        zone = await self.deps.zone()
        by_ref = {
            o.source_ref: o
            for o in await tasks.open_all()
            if o.origin is TaskOrigin.calibration and o.source_ref is not None
        }
        movable: list[tuple[date, PlantId, tuple[Plant, CareEntry, Occurrence | None]]] = []
        pinned: set[OccurrenceId] = set()
        asked: list[tuple[Plant, CareEntry]] = []
        for plant in await self._active():
            if plant.medium is GrowingMedium.water_culture:
                continue
            cycles = await care.cycles(plant.id, limit=1000)
            if not cycles or len(cycles) > DEFAULTS.calibration_cycles:
                continue
            entry = cycles[0].watering
            occ = by_ref.get(f"care:{entry.id}")
            if occ is not None and occ.due_on > today:
                payload = occ.payload or {}
                ideal = date.fromisoformat(str(payload.get("ideal_on", occ.due_on.isoformat())))
                movable.append((ideal, plant.id, (plant, entry, occ)))
                pinned.add(occ.id)
            elif occ is None and not await self._calibration_asked(plant.id, entry.id):
                movable.append(
                    (
                        await self._calibration_ideal(plant, entry, zone),
                        plant.id,
                        (plant, entry, None),
                    )
                )
            elif occ is None:
                asked.append((plant, entry))
        # a check an archive cancelled is asked again by the restore
        for plant, entry in await self._archived_checks(asked, today):
            movable.append(
                (await self._calibration_ideal(plant, entry, zone), plant.id, (plant, entry, None))
            )
        fixed = Counter(o.due_on for o in by_ref.values() if o.id not in pinned)
        slots = assign_days(
            fixed,
            [(ideal, pid, i) for i, (ideal, pid, _) in enumerate(movable)],
            today,
            DEFAULTS.calibration_checks_per_day,
        )
        for i, (ideal, _pid, (plant, entry, occ)) in enumerate(movable):
            day, kind = slots[i], self._check_kind(plant)
            win = await self.part.window_for(kind, TaskOrigin.calibration, plant.id, day)
            if occ is None:
                await self._create_after_archive(
                    NewOccurrence(
                        plant_id=plant.id,
                        kind=kind,
                        origin=TaskOrigin.calibration,
                        due_on=day,
                        earliest_on=win.earliest_on,
                        latest_on=win.latest_on,
                        idempotency_key=f"engine:calibration:{entry.id}",
                        source_ref=f"care:{entry.id}",  # undoing the watering cancels it
                        payload={"ideal_on": ideal.isoformat()},
                    ),
                )
                await self._calibration_asked(plant.id, entry.id, mark=True)
            elif day != occ.due_on:
                try:
                    await tasks.redate(
                        SYSTEM,
                        occ.id,
                        due_on=day,
                        earliest_on=win.earliest_on,
                        latest_on=win.latest_on,
                        reset_original=True,
                    )
                except Conflict:
                    continue

    async def _calibration_ideal(self, plant: Plant, entry: CareEntry, zone: tzinfo) -> date:
        interval = (await self.deps.get(Engine).estimate(plant.id)).interval_days
        share = max(k.CALIBRATION_MIN_DAYS, round_half_up(k.CALIBRATION_SHARE * interval))
        return local_date(entry.happened_at, zone) + timedelta(days=share)

    async def _archived_checks(
        self, asked: list[tuple[Plant, CareEntry]], today: date
    ) -> list[tuple[Plant, CareEntry]]:
        """The asked cycles whose newest check row an archive cancelled (so no open one is left): a restore
        makes them again (services.md section 7). A done or otherwise cancelled one is not asked again."""
        if not asked:
            return []
        zone = await self.deps.zone()
        since = min(local_date(e.happened_at, zone) for _, e in asked)
        newest: dict[str, Occurrence] = {}
        for o in sorted(
            await self.deps.get(Tasks).resolved_between(since, today), key=lambda o: o.id
        ):
            if o.origin is TaskOrigin.calibration and o.source_ref is not None:
                newest[o.source_ref] = o
        return [
            (p, e)
            for p, e in asked
            if (last := newest.get(f"care:{e.id}")) is not None
            and last.state is TaskState.cancelled
            and last.cancel_reason == k.CANCEL_ARCHIVED
        ]

    async def _calibration_asked(
        self, plant_id: PlantId, entry_id: int, *, mark: bool = False
    ) -> bool:
        """Whether this cycle's calibration check was ever created (so a done one is not asked again)."""
        key = f"{k.STATE_PREFIX}calib:{plant_id}"
        raw = await self._get(key)
        asked = [int(x) for x in raw if isinstance(x, int)] if isinstance(raw, list) else []
        if mark and entry_id not in asked:
            await self._set(key, [*asked, int(entry_id)])
        return int(entry_id) in asked

    async def on_care_logged(self, event: ev.CareLoggedEvent) -> None:
        for occurrence_id in event.resolved_occurrence_ids:  # chores that logged care resolved
            await self._after_resolved(event.plant_id, occurrence_id)
        if (
            event.kind in WATERING_CARE
            and event.origin is not CareOrigin.intake
            and not event.approximate
        ):
            await self.reconcile_calibration(await self.deps.today())
        if event.origin is CareOrigin.intake and event.resolved_occurrence_ids:
            await self.on_intake_answered(event)

    async def on_intake_answered(
        self,
        event: ev.FactStateChangedEvent
        | ev.PlantFactsChangedEvent
        | ev.PlacementChangedEvent
        | ev.CareLoggedEvent,
    ) -> None:
        """An answer resolved an intake question: the next missing fact may be asked at once."""
        plant = await self._plant(event.plant_id)
        if plant is not None and event.resolved_occurrence_ids:
            await self.ensure_intake(plant, await self.deps.today())

    # -- diagnosis follow-ups -----------------------------------------------------------------------

    async def on_diagnosis(self, event: ev.DiagnosisRecordedEvent) -> None:
        """A follow-up exists the moment the diagnosis does; nobody has to accept it."""
        if event.follow_up_due_on is None or await self._plant(event.plant_id) is None:
            return
        win = await self.part.window_for(
            TaskKind.follow_up,
            TaskOrigin.diagnosis_follow_up,
            event.plant_id,
            event.follow_up_due_on,
        )
        await self.deps.get(Tasks).create(
            SYSTEM,
            NewOccurrence(
                plant_id=event.plant_id,
                kind=TaskKind.follow_up,
                origin=TaskOrigin.diagnosis_follow_up,
                due_on=event.follow_up_due_on,
                earliest_on=win.earliest_on,
                latest_on=win.latest_on,
                idempotency_key=f"engine:follow_up:{event.diagnosis_id}",
                source_ref=f"diagnosis:{event.diagnosis_id}",
                observation=event.follow_up_observation,
                issue_key=event.issue_key,
            ),
        )

    # -- chores --------------------------------------------------------------------------------------

    def _chore_key(self, plant_id: PlantId, kind: TaskKind) -> str:
        return f"{k.STATE_PREFIX}chore:{plant_id}:{kind.value}"

    @staticmethod
    def _chore_applies(kind: TaskKind, plant: Plant, st: EvaluationState | None, due: date) -> bool:
        if kind is TaskKind.water_change:
            return plant.medium is GrowingMedium.water_culture
        if kind is TaskKind.flush:
            return plant.medium is GrowingMedium.clay_pebbles_reservoir
        if st is None or st.watering_sensitivity is None:  # chores wait for a species class
            return False
        if kind is TaskKind.mist:
            return bool(st.misting_helps)
        if kind is TaskKind.humidity_care:
            # only where the air matters: a low humidity need (succulents) gets none; None: not known
            return bool(st.heating_season) and st.humidity_need is not HumidityNeed.low
        if kind is TaskKind.feed:
            return due.month in st.feeding_months and st.guards.feed is not FeedAdvice.held
        return True

    async def _chore_step(
        self,
        plant: Plant,
        st: EvaluationState | None,
        kind: TaskKind,
        today: date,
        *,
        catch_up: bool,
    ) -> None:
        cadence = await self.cadences.get(plant.id, kind)
        if cadence is ChoreCadence.stopped:
            return  # none is created while a member has stopped it (care-rules.md 7.11)
        interval = interval_days(kind, cadence)
        saved = await self._get(self._chore_key(plant.id, kind))
        prev: OccurrenceId | None = None
        rec = str(saved.get("rec", "")) if isinstance(saved, dict) else ""
        if isinstance(saved, dict) and isinstance(saved.get("anchor"), str):
            due = date.fromisoformat(str(saved["anchor"])) + timedelta(days=interval)
            due = max(due, today) if catch_up else due
            prev_id = saved.get("prev")
            prev = OccurrenceId(prev_id) if isinstance(prev_id, int) else None
        else:
            due = today + timedelta(days=int(plant.id) % interval)
        if not self._chore_applies(kind, plant, st, due):
            return
        win = await self.part.window_for(kind, TaskOrigin.recurrence, plant.id, due)
        made = await self._create_after_archive(
            NewOccurrence(
                plant_id=plant.id,
                kind=kind,
                origin=TaskOrigin.recurrence,
                due_on=due,
                earliest_on=win.earliest_on,
                latest_on=win.latest_on,
                idempotency_key=f"engine:chore:{plant.id}:{kind.value}:{due.isoformat()}:{rec}",
                predecessor_id=prev,
            )
        )
        # a Stop may have landed between the read above and the write: its supersede pass saw nothing
        if await self.cadences.get(plant.id, kind) is ChoreCadence.stopped:
            await self._supersede(made)

    async def chore_cadences(self, plant_id: PlantId) -> dict[TaskKind, ChoreCadence]:
        if await self._plant(plant_id) is None:
            raise NotFound("plant", plant_id)
        return await self.cadences.all(plant_id)

    async def cadence_answered(self, plant_id: PlantId, kind: TaskKind) -> bool:
        """True once any set_chore_cadence was made for the plant and kind, Keep included."""
        if await self._plant(plant_id) is None:
            raise NotFound("plant", plant_id)
        return await self.cadences.chosen(plant_id, kind)

    async def set_chore_cadence(
        self, actor: Actor, plant_id: PlantId, kind: TaskKind, cadence: ChoreCadence
    ) -> None:
        """engine.md section 1 rule 13: admin or helper; half doubles the interval, stopped withdraws
        the open one and creates none, back to normal creates the next like a first chore."""
        if not actor.can_log_care:
            raise PermissionDenied("set_chore_cadence", actor.kind)
        plant = await self._plant(plant_id)
        if plant is None:
            raise NotFound("plant", plant_id)
        if kind not in DOMAIN_CHORE_KINDS:
            raise ValidationFailed("kind", "not_a_chore")
        await self.cadences.mark_chosen(plant_id, kind)  # an answer, whatever it is: final
        old = await self.cadences.get(plant_id, kind)
        if cadence is old and cadence is not ChoreCadence.stopped:
            return
        # a repeated Stop still withdraws: an earlier try may have failed after the set
        if cadence is not old:
            await self.cadences.set(plant_id, kind, cadence)
        open_ = [
            o
            for o in await self.deps.get(Tasks).open_for_plant(plant_id)
            if o.kind is kind and o.origin is TaskOrigin.recurrence
        ]
        today = await self.deps.today()
        if cadence is ChoreCadence.stopped:
            for occ in open_:
                await self._supersede(occ)
        elif cadence is ChoreCadence.half and old is ChoreCadence.normal:
            for occ in open_:  # one more interval after its due day
                await self._move_quietly(
                    occ, plant, occ.due_on + timedelta(days=interval_days(kind))
                )
        elif cadence is ChoreCadence.normal and old is ChoreCadence.half:
            for occ in open_:  # back by the extra interval half gave it, never before today
                due = max(today, occ.due_on - timedelta(days=interval_days(kind)))
                await self._move_quietly(occ, plant, due)
        # back from stopped: like a first chore of that kind, under a key of its own
        if old is ChoreCadence.stopped and cadence is not old:
            step = interval_days(kind, cadence)
            first = today + timedelta(days=int(plant_id) % step)
            n = await self.cadences.next_resume(plant_id, kind)
            await self._set(
                self._chore_key(plant_id, kind),
                {
                    "anchor": (first - timedelta(days=step)).isoformat(),
                    "rec": f"resume:{today.isoformat()}:{n}",
                },
            )
            await self.ensure_chores(plant, today)

    async def _move_quietly(self, occ: Occurrence, plant: Plant, due: date) -> None:
        try:
            await self.move_item(occ, plant, due)
        except Conflict:  # resolved meanwhile
            return

    async def applies_on(self, plant: Plant, kind: TaskKind, due: date) -> bool:
        """The check recurrence makes before it creates a chore (the same one, `_chore_applies`)."""
        st = (
            await self.deps.get(Engine).evaluation_state(plant.id)
            if plant.species_key is not None
            else None
        )
        if st is None and kind not in MEDIUM_CHORES:
            return False
        return self._chore_applies(kind, plant, st, due)

    async def move_item(self, occ: Occurrence, plant: Plant, due: date) -> None:
        """Re-date an item to `due` with the window of its kind (`reset_original`); a recurrence chore
        whose kind does not apply on that day is superseded instead, and recurrence makes the next
        (care-rules.md 7.11, re-dates through applicability)."""
        if occ.origin is TaskOrigin.recurrence and not await self.applies_on(plant, occ.kind, due):
            await self._supersede(occ)
            return
        win = await self.part.window_for(occ.kind, occ.origin, plant.id, due)
        await self.deps.get(Tasks).redate(
            SYSTEM,
            occ.id,
            due_on=due,
            earliest_on=win.earliest_on,
            latest_on=win.latest_on,
            reset_original=True,
        )

    async def ensure_chores(self, plant: Plant, today: date) -> None:
        """Create every chore the plant has none open for (first ones, or ones a season held back)."""
        open_ = await self.deps.get(Tasks).open_for_plant(plant.id)
        missing = [
            kind
            for kind in CHORE_KINDS
            if not any(o.kind is kind and o.origin is TaskOrigin.recurrence for o in open_)
        ]
        if not missing:
            return
        # a plant without a species has no class: only the medium's own chores can apply, and those
        # read nothing from the state, so it is not built for them
        st = (
            await self.deps.get(Engine).evaluation_state(plant.id)
            if plant.species_key is not None
            else None
        )
        for kind in missing:
            if st is None and kind not in MEDIUM_CHORES:
                continue
            await self._chore_step(plant, st, kind, today, catch_up=True)

    async def _care_date(
        self, plant_id: PlantId, record_ref: str | None, fallback: datetime
    ) -> date:
        zone = await self.deps.zone()
        if record_ref is not None and record_ref.startswith("care:"):
            wanted = int(record_ref.removeprefix("care:"))
            entries = await self.deps.get(Care).entries(plant_id, limit=200, include_voided=True)
            for entry in entries:
                if int(entry.id) == wanted:
                    return local_date(entry.happened_at, zone)
        return local_date(fallback, zone)

    async def on_resolved(self, event: ev.OccurrenceResolvedEvent) -> None:
        if (
            event.state is TaskState.done
            and event.record_ref
            and event.record_ref.startswith("reading:")
        ):
            # a check completed with a reading emits no reading_recorded (events.md section 2): re-date from it here
            reading_id = ReadingId(int(event.record_ref.removeprefix("reading:")))
            for reading in await self.deps.get(Care).readings(event.plant_id):
                if reading.id == reading_id:
                    await self._apply_reading(
                        event.plant_id, reading_id, reading.meaning, event.occurred_at
                    )
                    break
        await self._after_resolved(event.plant_id, event.occurrence_id)
        for other in event.resolved_occurrence_ids:  # chores the same care entry resolved
            await self._after_resolved(event.plant_id, other)

    async def _after_resolved(self, plant_id: PlantId, occurrence_id: OccurrenceId) -> None:
        """A chore resolved starts the next one; a resolved check or watering lets the decision's item
        come back. Read from the stored occurrence, so a repeated event changes nothing."""
        plant = await self._plant(plant_id)
        if plant is None:
            return
        occ = await self.deps.get(Tasks).get(occurrence_id)
        # a member's cancel counts as a skip, the system's (an archive) does not
        chore_done = occ.state is TaskState.done or (
            occ.state is TaskState.cancelled and occ.cancelled_by is not None
        )
        if occ.origin is TaskOrigin.recurrence and occ.kind in k.CHORE_INTERVAL_DAYS and chore_done:
            assert occ.resolved_at is not None
            # done early never shortens the interval: count from the later of done and due (QA Q9)
            anchor = max(
                await self._care_date(plant.id, occ.resolved_record, occ.resolved_at), occ.due_on
            )
            await self._set(
                self._chore_key(plant.id, occ.kind),
                {
                    "anchor": anchor.isoformat(),
                    # the predecessor's ID keeps two chores resolved at one instant apart
                    "rec": f"{occ.resolved_record or occ.resolved_at.isoformat()}:{occ.id}",
                    "prev": int(occ.id),
                },
            )
            st = await self.deps.get(Engine).evaluation_state(plant.id)
            await self._chore_step(plant, st, occ.kind, await self.deps.today(), catch_up=False)
        if occ.kind in DECISION_KINDS:
            await self.sync_plant(plant.id)

    # -- intake questions ----------------------------------------------------------------------------

    async def ensure_intake(self, plant: Plant, today: date) -> None:
        """One lazy-fact question per plant at a time. After an answer the next missing fact is asked
        at once; after "not now", a cancel or anything else unanswered, only after a gap."""
        tasks = self.deps.get(Tasks)
        if any(o.kind is TaskKind.intake_question for o in await tasks.open_for_plant(plant.id)):
            return
        key = f"{k.STATE_PREFIX}intake:{plant.id}"
        raw = await self._get(key)
        if isinstance(raw, dict) and isinstance(raw.get("last"), str):
            since = date.fromisoformat(str(raw["last"]))
            prev_id = raw.get("id")
            if isinstance(prev_id, int):
                prev = await tasks.get(OccurrenceId(prev_id))
                if (prev.state is TaskState.done and prev.response is TaskResponse.answered) or (
                    prev.state is TaskState.cancelled and prev.cancel_reason == k.CANCEL_ARCHIVED
                ):
                    # answered, or cancelled by an archive: no wait
                    since = today - timedelta(days=k.INTAKE_ASK_GAP_DAYS)
                elif prev.resolved_at is not None:
                    since = local_date(prev.resolved_at, await self.deps.zone())
            if today - since < timedelta(days=k.INTAKE_ASK_GAP_DAYS):
                return
        fact = await self.deps.get(Inventory).next_missing_fact(plant.id)
        if fact is None:
            return
        # spread: at most N due per day across the household, the excess to the next day with room;
        # callers go in plant ID order, so the order is stable (care-rules.md 7.4)
        load = Counter(
            o.due_on for o in await tasks.open_all() if o.kind is TaskKind.intake_question
        )
        due = today
        while load[due] >= k.INTAKE_QUESTIONS_PER_DAY:
            due += timedelta(days=1)
        win = await self.part.window_for(
            TaskKind.intake_question, TaskOrigin.intake_question, plant.id, due
        )
        asked = await self._create_after_archive(
            NewOccurrence(
                plant_id=plant.id,
                kind=TaskKind.intake_question,
                origin=TaskOrigin.intake_question,
                due_on=due,
                earliest_on=win.earliest_on,
                latest_on=win.latest_on,
                idempotency_key=f"engine:intake:{plant.id}:{fact.value}:{today.isoformat()}",
                payload={"fact": fact.value},
            )
        )
        await self._set(key, {"last": today.isoformat(), "id": int(asked.id)})

    # -- whole-plant and whole-household passes ------------------------------------------------------

    async def plant_pass(self, plant_id: PlantId, today: date | None = None) -> None:
        """Everything a plant should have: first check, decision item, chores, intake question."""
        plant = await self._plant(plant_id)
        if plant is None:
            return
        today = today or await self.deps.today()
        await self.ensure_first_check(plant)
        await self.sync_plant(plant_id, today)
        await self.ensure_chores(plant, today)
        await self.ensure_intake(plant, today)

    # -- spring wake-up (engine.md section 4 rule 1; owner decision 2026-12-13) -----------------------

    @staticmethod
    def _spring_start(day: date, dark: tuple[int, ...]) -> date | None:
        """The first day of the growing run that `day` is in, when a dark month came just before it."""
        if day.month in dark or not dark:
            return None
        year, month = day.year, day.month
        for _ in range(12):
            prev_year, prev_month = (year - 1, 12) if month == 1 else (year, month - 1)
            if prev_month in dark:
                return growing_start(date(prev_year, prev_month, 1), dark)
            year, month = prev_year, prev_month
        return None

    async def spring_wake_up(self, local_day: date) -> None:
        """Once a year, on the first evaluation on or after the growing start
        and at most SPRING_WINDOW_DAYS after it: bring every active plant's
        open repot_check (due within 180 days) and first feed of the season to that day. Safe to run twice."""
        dark = await EstimatorService(self.deps).dark_months()
        start = self._spring_start(local_day, dark)
        if start is None or local_day > start + timedelta(days=k.SPRING_WINDOW_DAYS):
            return  # a later first evaluation (a fresh install in summer) runs no round that year
        marker = f"{k.SPRING_MARKER_PREFIX}{start.year}"
        if await self._get(marker) is not None:
            return
        woken_key = f"{marker}:woken"  # plants a failed round already woke: a retry skips them
        stored = await self._get(woken_key)
        woken = {i for i in stored if isinstance(i, int)} if isinstance(stored, list) else set()
        dark_from = datetime.combine(
            self._dark_run_start(start, dark), time.min, tzinfo=await self.deps.zone()
        )
        failed = False
        for plant in await self._active():
            if int(plant.id) in woken:
                continue
            try:  # one plant's error never blocks the others (QA Q26)
                await self._wake_plant(plant, local_day, dark_from)
                woken.add(int(plant.id))
            except Exception as exc:
                failed = True
                logger.error(
                    "spring wake-up failed",
                    extra={"plant_id": int(plant.id), "error_type": type(exc).__name__},
                )
        if not failed:
            await self._set(marker, {"on": local_day.isoformat()})
            await self._del(woken_key)
        else:  # the next evaluation in the window retries the failed plants only
            ids: list[JsonValue] = [*sorted(woken)]
            await self._set(woken_key, ids)

    @staticmethod
    def _dark_run_start(start: date, dark: tuple[int, ...]) -> date:
        """The first day of the run of dark months that ended just before the growing `start`."""
        year, month = (start.year - 1, 12) if start.month == 1 else (start.year, start.month - 1)
        for _ in range(12):
            prev_year, prev_month = (year - 1, 12) if month == 1 else (year, month - 1)
            if prev_month not in dark:
                break
            year, month = prev_year, prev_month
        return date(year, month, 1)

    async def _wake_plant(self, plant: Plant, local_day: date, dark_from: datetime) -> None:
        """One plant's part of the spring round."""
        tasks = self.deps.get(Tasks)
        horizon = local_day + timedelta(days=k.SPRING_REPOT_HORIZON_DAYS)
        await self.ensure_chores(plant, local_day)  # a feed a dark month held back exists now
        open_ = await tasks.open_for_plant(plant.id)
        feed_ok = False
        if plant.species_key is not None and plant.medium is not GrowingMedium.water_culture:
            st = await self.deps.get(Engine).evaluation_state(plant.id)
            feed_ok = local_day.month in st.feeding_months and st.guards.feed is not FeedAdvice.held
            if feed_ok:  # not the first of the season when one was fed since the dark months began
                fed = await self.deps.get(Care).entries(plant.id, since=dark_from)
                feed_ok = not any(e.kind is CareKind.feed for e in fed)
        for occ in open_:
            first_feed = occ.kind is TaskKind.feed and occ.origin is TaskOrigin.recurrence
            repot = occ.kind is TaskKind.repot_check and occ.due_on <= horizon
            if occ.state is not TaskState.open or occ.due_on <= local_day:
                continue
            if not (repot or (first_feed and feed_ok)):
                continue
            win = await self.part.window_for(occ.kind, occ.origin, plant.id, local_day)
            try:
                await tasks.redate(
                    SYSTEM,
                    occ.id,
                    due_on=local_day,
                    earliest_on=win.earliest_on,
                    latest_on=win.latest_on,
                    reset_original=True,
                )
            except Conflict:  # resolved meanwhile
                continue

    @staticmethod
    def _known_not_to_apply(
        kind: TaskKind, plant: Plant, st: EvaluationState | None, due: date
    ) -> bool:
        """The inverse of _chore_applies for an open chore: True only when the kind is KNOWN not to apply.
        An unknown class, profile or weather (None, ()) withdraws nothing; creation still waits for them."""
        if kind is TaskKind.water_change:
            return plant.medium is not GrowingMedium.water_culture
        if kind is TaskKind.flush:
            return plant.medium is not GrowingMedium.clay_pebbles_reservoir
        if st is None or st.watering_sensitivity is None:
            return False
        if kind is TaskKind.mist:
            return st.misting_helps is False
        if kind is TaskKind.humidity_care:
            return st.heating_season is False or st.humidity_need is HumidityNeed.low
        if kind is TaskKind.feed:
            # a known class means a known profile, so () is a profile that takes no feeding
            off_season = due.month not in st.feeding_months
            return off_season or st.guards.feed is FeedAdvice.held
        return False

    async def withdraw_inapplicable(self) -> bool:
        """Supersede, by the system, the open recurrence chores whose kind no longer applies (humidity
        care once the heating season ends, a feed with feeding held, a mist the species does not need)
        and every open humidity care item of a low-need plant, whatever made it (care-rules.md 7.11,
        11 rule 7; QA round 3 choices): none lapses or asks a cadence question. True when any was."""
        chores = frozenset(k.CHORE_INTERVAL_DAYS)
        items = [
            o
            for o in await self.deps.get(Tasks).open_all()
            if (o.origin is TaskOrigin.recurrence and o.kind in chores)
            or o.kind is TaskKind.humidity_care
        ]
        withdrawn = False
        for plant_id in sorted({o.plant_id for o in items}):
            plant = await self._plant(plant_id)
            if plant is None:
                continue
            mine = [o for o in items if o.plant_id == plant_id]
            # only these kinds depend on the profile, the weather or a guard: the state is read for no other
            state = (
                await self.deps.get(Engine).evaluation_state(plant_id)
                if any(o.kind in _STATE_KINDS for o in mine)
                else None
            )
            for occ in mine:
                gone = (
                    state is not None
                    and state.humidity_need is HumidityNeed.low
                    and occ.kind is TaskKind.humidity_care
                    if occ.origin is not TaskOrigin.recurrence
                    else self._known_not_to_apply(occ.kind, plant, state, occ.due_on)
                )
                if gone:
                    await self._supersede(occ)
                    withdrawn = True
                    if occ.origin is TaskOrigin.recurrence:
                        await self._new_chore_key(occ)
        return withdrawn

    async def _new_chore_key(self, occ: Occurrence) -> None:
        """A withdrawn chore keeps its key; the next one made for the same due day needs another, or
        TasksService.create would hand back the superseded row (care-rules.md 10, recurrence)."""
        key = self._chore_key(occ.plant_id, occ.kind)
        saved = await self._get(key)
        await self._set(
            key, {**(saved if isinstance(saved, dict) else {}), "rec": f"withdrawn:{occ.id}"}
        )

    async def reconcile_occurrences(self, local_day: date) -> None:
        """Idempotent: first checks, each plant's decision item and the calibration spread, so that
        planning never depends on the order events were delivered in (engine.md section 4 rule 2)."""
        await self.withdraw_inapplicable()
        await self.spring_wake_up(local_day)
        for plant in await self._active():
            await self.ensure_first_check(plant)
            await self.sync_plant(plant.id, local_day)
        await self.reconcile_calibration(local_day)

    async def run_first_chores(self, now: datetime) -> None:
        """Job engine.first_chores: create the chores, first checks and intake questions still missing."""
        today = local_date(now, await self.deps.zone())
        for plant in await self._active():
            try:
                await self.ensure_first_check(plant)
                await self.ensure_chores(plant, today)
                await self.ensure_intake(plant, today)
            except Exception as exc:  # one plant never blocks the others
                logger.error(
                    "first chores failed",
                    extra={"plant_id": int(plant.id), "error_type": type(exc).__name__},
                )

    async def on_purged(self, event: ev.PlantPurgedEvent) -> None:
        pid = event.plant_id
        keys = [
            self._floor_key(pid),
            self._cleared_key(pid),
            f"{k.STATE_PREFIX}intake:{pid}",
            f"{k.STATE_PREFIX}calib:{pid}",
        ]
        keys += list(await self.state.list(f"{k.STATE_PREFIX}chore:{pid}:"))
        for key in keys:
            await self._del(key)
        await self.cadences.purge(pid)

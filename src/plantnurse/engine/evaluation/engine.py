"""The Engine and the CareGuard in one object, and the per-plant evaluation pipeline."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Hashable
from contextlib import AbstractAsyncContextManager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date
from typing import Any, cast

from sqlalchemy import select

from plantnurse.clock import local_date
from plantnurse.container import Container
from plantnurse.db.models.engine import JobRunRow
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import AdvisorFailure, DecisionAdvisor, DecisionProposal
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import (
    AttentionItem,
    CareWindow,
    CareWindowsPart,
    CycleEstimate,
    Decision,
    EstimatorOutput,
    EvaluationState,
    GuardedAdvice,
    Upcoming,
)
from plantnurse.domain.enums import (
    ChoreCadence,
    DecisionAction,
    DecisionSource,
    GrowingMedium,
    Language,
    ReadingMeaning,
    TaskKind,
    TaskOrigin,
    TaskState,
)
from plantnurse.domain.errors import AIError, NotFound
from plantnurse.domain.events import EvaluationCompletedEvent
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.light_weather import Weather
from plantnurse.domain.services import (
    AdviceChanged,
    AlreadyResolved,
    CompletionCheck,
    Evidence,
    Fine,
    Inventory,
    Reading,
    Tasks,
)
from plantnurse.engine import constants as k
from plantnurse.engine.decisions.store import DecisionStoreImpl
from plantnurse.engine.estimator.model import next_check_days
from plantnurse.engine.estimator.service import EstimatorService
from plantnurse.engine.evaluation.decide import (
    Proposal,
    build_decision,
    failure_default,
    fallback_proposal,
)
from plantnurse.engine.evaluation.reeval import ReevalQueue
from plantnurse.engine.evaluation.state import core_state, make_state, state_hash
from plantnurse.engine.guards.advice import build_advice
from plantnurse.engine.guards.facts import Deps, Facts, load_facts
from plantnurse.engine.guards.rules import WaterVerdict
from plantnurse.events import emit
from plantnurse.services import read_scope
from plantnurse.state import JsonValue

logger = logging.getLogger(__name__)

WATERING_TASKS = (TaskKind.water, TaskKind.refill)
OPEN_STATES = (TaskState.open, TaskState.snoozed)


# Read-only provider calls a snapshot asks twice (the state and the advice both want the technique,
# the estimator and the state both want the heating season): asked once per snapshot.
_ASKED_ONCE: dict[type, frozenset[str]] = {
    CareAdvisor: frozenset({"technique_for"}),
    Weather: frozenset({"heating_season", "dark_months"}),
}

# The plant whose input hash a snapshot already holds the facts for, and how to build it on demand.
_HASH_ON_DEMAND: ContextVar[tuple[PlantId, Callable[[], Awaitable[str]]] | None] = ContextVar(
    "hash_on_demand", default=None
)


class _Once:
    """A provider whose listed read methods answer once per snapshot for the same arguments."""

    def __init__(self, inner: Any, names: frozenset[str], memo: dict[Hashable, Any]) -> None:
        self._inner, self._names, self._memo = inner, names, memo

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._inner, name)
        if name not in self._names:
            return attr

        async def once(*args: Hashable, **kwargs: Hashable) -> Any:
            key = (id(self._inner), name, args, tuple(sorted(kwargs.items())))
            if key not in self._memo:
                self._memo[key] = await attr(*args, **kwargs)
            return self._memo[key]

        return once


class SnapshotDeps(Deps):
    """Deps for the length of one snapshot: the reads in `_ASKED_ONCE` are not repeated within it."""

    def __init__(self, container: Container) -> None:
        super().__init__(container)
        self._memo: dict[Hashable, Any] = {}

    def opt[T](self, protocol: type[T]) -> T | None:
        real = super().opt(protocol)
        if real is None or protocol not in _ASKED_ONCE:
            return real
        return cast(T, _Once(real, _ASKED_ONCE[protocol], self._memo))


@dataclass(frozen=True)
class Snapshot:
    """One consistent read of a plant: facts, estimate and the advice they give. `core` (the
    EvaluationState without its guards) is read only when the caller needs it or a carried decision
    has to be checked against the plant's input hash."""

    facts: Facts
    estimate: EstimatorOutput
    advice: GuardedAdvice
    verdict: WaterVerdict
    core: dict[str, Any] | None


def proposal_of(result: DecisionProposal) -> Proposal:
    return Proposal(
        source=DecisionSource.ai,
        action=result.action,
        due_in_days=result.due_in_days,
        urgency=result.urgency,
        amount_ml=result.amount_ml,
        technique_hint=result.technique_hint,
        reason=result.reason,
        confidence=result.confidence,
        review_in_days=result.review_in_days,
        extra_tasks=result.extra_tasks,
        status_suggestion=result.status_suggestion,
        question=result.question,
        advisor_clamps=result.clamped_fields,
    )


class EngineImpl:
    """Engine (engine.md) and CareGuard: both read live, committed facts and write nothing, except
    `evaluate_plant`, which stores a decision."""

    def __init__(self, container: Container, store: DecisionStoreImpl) -> None:
        self._c = container
        self.deps = Deps(container)
        self.store = store
        self.estimator = EstimatorService(self.deps)
        self.reeval = ReevalQueue(container)
        self.mornings: set[date] = set()  # dates whose morning run is going on in this process
        store.hash_of = self.input_hash

    # -- reading a plant -------------------------------------------------------------------------

    def _reads(self) -> AbstractAsyncContextManager[None]:
        """One read session for the group of reads that make up one snapshot of a plant."""
        return read_scope(self._c.db)

    async def _snapshot(
        self,
        plant_id: PlantId,
        extra: Reading | None = None,
        *,
        need_core: bool = True,
        lang: Language = Language.en,
    ) -> Snapshot:
        """`need_core` False is the advice-only read: the state's other facts (notes, symptoms, risks,
        recent entries) are read only if a carried decision must be matched against the input hash."""
        async with self._reads():
            deps = SnapshotDeps(self._c)
            estimator = EstimatorService(deps)
            facts = await load_facts(deps, plant_id, extra=extra)
            light = await estimator.light_summary(facts)
            estimate = await estimator.estimate(facts, light)
            heating = await estimator.heating()
            core: dict[str, Any] | None = None

            async def build_core() -> str:
                nonlocal core
                core = await core_state(deps, facts, estimate, light, heating)
                return state_hash(core)

            fresh: str | None = None
            token = None
            if extra is not None:
                if need_core:
                    await build_core()  # the hash of committed facts only: the store recomputes it
            elif need_core:
                fresh = await build_core()  # the hash of these very facts
            else:
                token = _HASH_ON_DEMAND.set((plant_id, build_core))
            try:
                decision = await self.store.current(plant_id, facts.today, fresh_hash=fresh)
            finally:
                if token is not None:
                    _HASH_ON_DEMAND.reset(token)
            advice, verdict = await build_advice(deps, facts, estimate, light, decision, lang)
        return Snapshot(facts, estimate, advice, verdict, core)

    async def input_hash(self, plant_id: PlantId) -> str:
        """The plant's input hash now (no guards, so no decision lookup: no recursion)."""
        pending = _HASH_ON_DEMAND.get()
        if pending is not None and pending[0] == plant_id:
            _HASH_ON_DEMAND.set(None)  # once: the facts of the snapshot in progress
            return await pending[1]()
        async with self._reads():
            facts = await load_facts(self.deps, plant_id)
            light = await self.estimator.light_summary(facts)
            estimate = await self.estimator.estimate(facts, light)
            core = await core_state(
                self.deps, facts, estimate, light, await self.estimator.heating()
            )
        return state_hash(core)

    # -- Engine ----------------------------------------------------------------------------------

    async def guarded_advice(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> GuardedAdvice:
        return (await self._snapshot(plant_id, need_core=False, lang=lang)).advice

    async def water_allowed(
        self, plant_id: PlantId, *, with_reading: Reading | None = None
    ) -> bool:
        snap = await self._snapshot(plant_id, with_reading, need_core=False)
        return snap.advice.action is DecisionAction.water

    async def can_complete(
        self,
        occurrence_id: OccurrenceId,
        seen_care_revision: int,
        *,
        lang: Language = Language.en,
    ) -> CompletionCheck:
        occ = await self.deps.get(Tasks).get(occurrence_id)
        if occ.state not in OPEN_STATES:
            assert occ.resolved_at is not None and occ.resolved_via is not None
            return AlreadyResolved(
                by=occ.resolved_by, at=occ.resolved_at, via=occ.resolved_via, state=occ.state
            )
        if occ.kind in WATERING_TASKS:
            plant = await self.deps.get(Inventory).plant(occ.plant_id)
            if plant.care_state_revision != seen_care_revision:
                advice = await self.guarded_advice(occ.plant_id, lang=lang)
                if advice.action is not DecisionAction.water:
                    why = [e for h in advice.holds for e in h.evidence]
                    evidence: dict[str, Evidence] = {}
                    for e in (*why, *advice.evidence, *advice.estimates):
                        evidence.setdefault(e.record_ref or e.summary, e)
                    return AdviceChanged(
                        current_action=advice.action, evidence=tuple(evidence.values())
                    )
        return Fine()

    async def _part(self) -> CareWindowsPart:
        return self._c.get(CareWindowsPart)  # LookupError until T35 provides it

    async def window_for(
        self, kind: TaskKind, origin: TaskOrigin, plant_id: PlantId, due_on: date
    ) -> CareWindow:
        return await (await self._part()).window_for(kind, origin, plant_id, due_on)

    async def snooze_limit(self, occurrence_id: OccurrenceId) -> date | None:
        return await (await self._part()).snooze_limit(occurrence_id)

    async def upcoming(self, from_date: date, days: int = 14) -> Upcoming:
        return await (await self._part()).upcoming(from_date, days)

    async def chore_cadences(self, plant_id: PlantId) -> dict[TaskKind, ChoreCadence]:
        return await (await self._part()).chore_cadences(plant_id)

    async def cadence_answered(self, plant_id: PlantId, kind: TaskKind) -> bool:
        return await (await self._part()).cadence_answered(plant_id, kind)

    async def set_chore_cadence(
        self, actor: Actor, plant_id: PlantId, kind: TaskKind, cadence: ChoreCadence
    ) -> None:
        await (await self._part()).set_chore_cadence(actor, plant_id, kind, cadence)

    async def attention(self) -> tuple[AttentionItem, ...]:
        return await (await self._part()).attention()

    async def estimate(self, plant_id: PlantId) -> EstimatorOutput:
        async with self._reads():
            return await self.estimator.estimate(await load_facts(self.deps, plant_id))

    async def next_check_in_days(self, plant_id: PlantId, meaning: ReadingMeaning) -> int:
        return next_check_days((await self.estimate(plant_id)).interval_days, meaning)

    async def cycle_estimates(
        self, plant_id: PlantId, *, limit: int = 6
    ) -> tuple[CycleEstimate, ...]:
        async with self._reads():
            facts = await load_facts(self.deps, plant_id)
            return await self.estimator.cycle_estimates(facts, limit)

    async def evaluation_state(self, plant_id: PlantId) -> EvaluationState:
        snap = await self._snapshot(plant_id)
        assert snap.core is not None
        return make_state(snap.core, snap.advice)

    async def evaluate_now(self, plant_id: PlantId) -> Decision:
        return await self.evaluate_plant(plant_id)

    # -- the evaluation pipeline -----------------------------------------------------------------

    async def evaluate_plant(self, plant_id: PlantId) -> Decision:
        """One plant, end to end: state, one advisor call, guards on the facts as they are when the
        answer returns, clamps, store. Never raises for a plant that exists: a failure gives the
        guarded default. An archived or unknown plant raises NotFound."""
        now = self.deps.now()
        await self.reeval.mark_started(plant_id, now)
        try:
            return await self._evaluate(plant_id)
        except NotFound:
            raise
        except Exception as exc:
            logger.error(
                "plant evaluation failed",
                extra={"plant_id": int(plant_id), "error_type": type(exc).__name__},
            )
            return await self._store_failure(plant_id, type(exc).__name__)

    async def _store_failure(self, plant_id: PlantId, kind: str) -> Decision:
        medium: GrowingMedium | None = None
        plant_rev = care_rev = 0
        try:
            plant = await self.deps.get(Inventory).plant(plant_id)
            medium, plant_rev, care_rev = plant.medium, plant.revision, plant.care_state_revision
        except Exception as exc:  # the failure may be exactly this lookup
            logger.error(
                "failure default without the plant", extra={"error_type": type(exc).__name__}
            )
        now = self.deps.now()
        decision = failure_default(
            plant_id=plant_id,
            medium=medium,
            kind=kind,
            today=local_date(now, await self.deps.zone()),
            now=now,
            plant_revision=plant_rev,
            care_state_revision=care_rev,
        )
        stored = await self.store.add(decision)
        await self._bookkeep(stored.local_date)
        return stored

    async def _bookkeep(self, on: date, clamps: tuple[str, ...] = ()) -> None:
        """What follows a stored decision. The store is the commit point: a failure here is logged
        and the stored decision stands, so it is never replaced by a failure default."""
        try:
            await self._count_clamps(clamps, on)
            await self.complete_if_covered(on)
        except Exception as exc:
            logger.error(
                "bookkeeping after a stored decision failed",
                extra={"error_type": type(exc).__name__},
            )

    async def _evaluate(self, plant_id: PlantId) -> Decision:
        before = await self._snapshot(plant_id)
        assert before.core is not None
        state = make_state(before.core, before.advice)
        advisor = self.deps.opt(DecisionAdvisor)
        result: DecisionProposal | AdvisorFailure | None = None
        if advisor is not None:
            try:
                result = await advisor.advise(state)
            except AIError:
                result = None  # advise never raises these; a fake or a bug may: use the estimator
        proposal = (
            proposal_of(result)
            if isinstance(result, DecisionProposal)
            else fallback_proposal(state)
        )
        input_hash = state_hash(before.core)
        try:  # re-load the plant now that the answer is back
            plant = await self.deps.get(Inventory).plant(plant_id)
            moved = plant.archived_at is not None or plant.revision != state.plant_revision
        except NotFound:
            moved = True
        if moved:  # the answer is history; the plant goes back in the queue
            decision, _ = build_decision(
                proposal=proposal,
                advice=before.advice,
                verdict=before.verdict,
                status=before.facts.plant.status,
                today=before.facts.today,
                now=self.deps.now(),
                input_hash=input_hash,
            )
            history = await self.store.add(decision, superseded=True)
            await self.reeval.queue(plant_id, self.deps.now())
            return history
        now_snap = await self._snapshot(plant_id)
        decision, clamps = build_decision(
            proposal=proposal,
            advice=now_snap.advice,
            verdict=now_snap.verdict,
            status=now_snap.facts.plant.status,
            today=now_snap.facts.today,
            now=self.deps.now(),
            input_hash=input_hash,
        )
        stored = await self.store.add(decision)
        await self._bookkeep(stored.local_date, clamps)
        return stored

    async def _count_clamps(self, clamps: tuple[str, ...], on: date) -> None:
        if not clamps:
            return
        handle = self._c.state_for(k.PACKAGE)
        key = f"{k.CLAMP_KEY_PREFIX}{on:%Y-%m}"
        async with self._c.db.transaction() as session:
            stored = await handle.get(session, key)
            counts: dict[str, JsonValue] = dict(stored) if isinstance(stored, dict) else {}
            for name in clamps:
                n = counts.get(name, 0)
                counts[name] = (n if isinstance(n, int) else 0) + 1
            await handle.set(session, key, counts)

    async def mark_morning_started(self, on: date) -> None:
        async with self._c.db.transaction() as session:
            await self._c.state_for(k.PACKAGE).set_if_absent(
                session, f"{k.STARTED_KEY_PREFIX}{on.isoformat()}", True
            )

    async def _may_complete(self, on: date) -> bool:
        """The cheap checks: not written yet, and the engine.evaluate run for `on` has begun (its
        marker or its job run exists)."""
        handle = self._c.state_for(k.PACKAGE)
        stmt = select(JobRunRow.id).where(JobRunRow.run_key == f"{k.JOB_EVALUATE}:{on.isoformat()}")
        async with self._c.db.session() as session:
            if await handle.get(session, f"{k.COMPLETED_KEY_PREFIX}{on.isoformat()}") is not None:
                return False
            if await handle.get(session, f"{k.STARTED_KEY_PREFIX}{on.isoformat()}"):
                return True
            return (await session.execute(stmt)).first() is not None

    async def complete_if_covered(self, on: date) -> bool:
        """Write evaluation_completed once for `on`: the morning run for that date has started and
        every active plant is covered. Re-evaluations and on-demand runs before that never write it,
        so the nudge planner never plans before the light and risk jobs have run.

        While the morning run for `on` is going on here, the run checks once at its end instead of
        after every plant: coverage costs a pass over all plants, so checking each time is quadratic."""
        if on in self.mornings or not await self._may_complete(on):
            return False
        if not await self.store.all_covered(on):
            return False
        plants, failed = await self.store.covered_counts(on)
        handle = self._c.state_for(k.PACKAGE)
        async with self._c.db.transaction() as session:
            if not await handle.set_if_absent(
                session,
                f"{k.COMPLETED_KEY_PREFIX}{on.isoformat()}",
                {"plants": plants, "failed": failed},
            ):
                return False
            await emit(
                session,
                EvaluationCompletedEvent(
                    occurred_at=self.deps.now(), local_date=on, plants=plants, failed=failed
                ),
            )
        return True

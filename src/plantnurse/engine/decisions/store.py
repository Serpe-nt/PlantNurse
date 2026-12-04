"""DecisionStore: where decisions live. Writes happen only inside the engine."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import date

from sqlalchemy import select, update

from plantnurse.container import Container
from plantnurse.db.models.engine import DecisionRow
from plantnurse.domain.engine import Decision, ExtraTask, GuardOverride
from plantnurse.domain.enums import DecisionSource
from plantnurse.domain.errors import NotFound
from plantnurse.domain.events import DecisionStoredEvent
from plantnurse.domain.ids import DecisionId, PlantId
from plantnurse.engine.guards.facts import Deps
from plantnurse.events import emit
from plantnurse.services import read_session

type HashOf = Callable[[PlantId], Awaitable[str]]


def decision_of(row: DecisionRow) -> Decision:
    return Decision(
        id=DecisionId(row.id),
        plant_id=PlantId(row.plant_id),
        local_date=row.local_date,
        made_at=row.made_at,
        source=row.source,
        action=row.action,
        proposed_action=row.proposed_action,
        due_on=row.due_on,
        urgency=row.urgency,
        amount_ml=row.amount_ml,
        technique_hint=row.technique_hint,
        reason=row.reason,
        confidence=row.confidence,
        review_on=row.review_on,
        extra_tasks=tuple(ExtraTask.model_validate(t) for t in row.extra_tasks or ()),
        status_suggestion=row.status_suggestion,
        question=row.question,
        input_hash=row.input_hash,
        plant_revision=row.plant_revision,
        care_state_revision=row.care_state_revision,
        guard_overrides=tuple(GuardOverride.model_validate(g) for g in row.guard_overrides or ()),
        clamped_fields=tuple(row.clamped_fields or ()),
        failure_kind=row.failure_kind,
        superseded_at=row.superseded_at,
    )


class DecisionStoreImpl:
    def __init__(self, container: Container) -> None:
        self._c = container
        self._deps = Deps(container)
        self.hash_of: HashOf | None = None  # set by the engine: the plant's input hash now

    async def current(
        self, plant_id: PlantId, on: date, *, fresh_hash: str | None = None
    ) -> Decision | None:
        """The current decision. `fresh_hash` is the plant's input hash when the caller already
        has it, which spares recomputing it for a carried decision."""
        stmt = (
            select(DecisionRow)
            .where(
                DecisionRow.plant_id == plant_id,
                DecisionRow.superseded_at.is_(None),
                DecisionRow.local_date <= on,
            )
            .order_by(DecisionRow.local_date.desc(), DecisionRow.id.desc())
        )
        async with read_session(self._c.db) as session:
            candidates = [decision_of(r) for r in (await session.execute(stmt)).scalars()]
        fresh = fresh_hash
        for decision in candidates:
            if decision.local_date == on:
                return decision
            if decision.review_on > on:  # carried: only while the plant's inputs have not changed
                if fresh is None:
                    fresh = await self._fresh_hash(plant_id)
                if decision.input_hash == fresh:
                    return decision
        return None

    async def _fresh_hash(self, plant_id: PlantId) -> str:
        if self.hash_of is None:
            return ""
        try:
            return await self.hash_of(plant_id)
        except NotFound:
            return ""

    async def history(self, plant_id: PlantId, *, limit: int = 20) -> tuple[Decision, ...]:
        stmt = (
            select(DecisionRow)
            .where(DecisionRow.plant_id == plant_id)
            .order_by(DecisionRow.made_at.desc(), DecisionRow.id.desc())
            .limit(limit)
        )
        async with read_session(self._c.db) as session:
            return tuple(decision_of(r) for r in (await session.execute(stmt)).scalars())

    async def for_date(self, on: date) -> tuple[Decision, ...]:
        stmt = (
            select(DecisionRow)
            .where(DecisionRow.local_date == on, DecisionRow.superseded_at.is_(None))
            .order_by(DecisionRow.id)
        )
        async with read_session(self._c.db) as session:
            return tuple(decision_of(r) for r in (await session.execute(stmt)).scalars())

    async def _coverage(self, on: date) -> tuple[list[PlantId], dict[PlantId, list[Decision]]]:
        """One query for all active plants: those with nothing to show for `on` (no hashing
        needed to know), and those that only have decisions carried from an earlier date."""
        active = await self._deps.active_plant_ids()
        stmt = (
            select(DecisionRow)
            .where(
                DecisionRow.plant_id.in_([int(p) for p in active]),
                DecisionRow.superseded_at.is_(None),
                DecisionRow.local_date <= on,
                (DecisionRow.local_date == on) | (DecisionRow.review_on > on),
            )
            .order_by(DecisionRow.local_date.desc(), DecisionRow.id.desc())
        )
        async with read_session(self._c.db) as session:
            rows = [decision_of(r) for r in (await session.execute(stmt)).scalars()]
        today = {d.plant_id for d in rows if d.local_date == on}  # made on `on`: covered as is
        carried: dict[PlantId, list[Decision]] = {}
        for decision in rows:
            if decision.plant_id not in today:
                carried.setdefault(decision.plant_id, []).append(decision)
        nothing = [p for p in active if p not in today and p not in carried]
        return nothing, carried

    async def _still_carried(self, plant_id: PlantId, decisions: list[Decision]) -> bool:
        fresh = await self._fresh_hash(plant_id)
        return any(d.input_hash == fresh for d in decisions)

    async def all_covered(self, on: date) -> bool:
        """Every active plant has a current decision (or a failure default) for `on`. Plants with
        nothing at all answer without hashing, and the first stale carried decision ends the check."""
        nothing, carried = await self._coverage(on)
        if nothing:
            return False
        for plant_id, decisions in carried.items():
            if not await self._still_carried(plant_id, decisions):
                return False
        return True

    async def uncovered(self, on: date) -> tuple[PlantId, ...]:
        """Active plants with neither a current decision nor a failure default for `on`."""
        nothing, carried = await self._coverage(on)
        stale = [p for p, ds in carried.items() if not await self._still_carried(p, ds)]
        return tuple(sorted((*nothing, *stale)))

    async def covered_counts(self, on: date) -> tuple[int, int]:
        """(active plants, plants with a failure default for `on`): the evaluation-completed payload."""
        plants = await self._deps.active_plant_ids()
        failed = {
            d.plant_id
            for d in await self.for_date(on)
            if d.source is DecisionSource.failure_default
        }
        return len(plants), sum(1 for p in plants if p in failed)

    async def add(self, decision: Decision, *, superseded: bool = False) -> Decision:
        """Store a decision (its ID is ignored): older ones of the plant and date are superseded,
        and one decision_stored event is written in the same transaction (none for history)."""
        now = self._deps.now()
        async with self._c.db.transaction() as session:
            if not superseded:
                await session.execute(
                    update(DecisionRow)
                    .where(
                        DecisionRow.plant_id == decision.plant_id,
                        DecisionRow.local_date == decision.local_date,
                        DecisionRow.superseded_at.is_(None),
                    )
                    .values(superseded_at=now)
                )
            row = DecisionRow(
                plant_id=decision.plant_id,
                local_date=decision.local_date,
                made_at=decision.made_at,
                source=decision.source,
                action=decision.action,
                proposed_action=decision.proposed_action,
                due_on=decision.due_on,
                urgency=decision.urgency,
                amount_ml=decision.amount_ml,
                technique_hint=decision.technique_hint,
                reason=decision.reason,
                confidence=decision.confidence,
                review_on=decision.review_on,
                extra_tasks=[t.model_dump(mode="json") for t in decision.extra_tasks],
                status_suggestion=decision.status_suggestion,
                question=decision.question,
                input_hash=decision.input_hash,
                plant_revision=decision.plant_revision,
                care_state_revision=decision.care_state_revision,
                guard_overrides=[g.model_dump(mode="json") for g in decision.guard_overrides],
                clamped_fields=list(decision.clamped_fields),
                failure_kind=decision.failure_kind,
                superseded_at=now if superseded else None,
            )
            session.add(row)
            await session.flush()
            if not superseded:
                await emit(
                    session,
                    DecisionStoredEvent(
                        occurred_at=now,
                        decision_id=DecisionId(row.id),
                        plant_id=decision.plant_id,
                        local_date=decision.local_date,
                        action=decision.action,
                        source=decision.source,
                        due_on=decision.due_on,
                    ),
                )
            stored = decision_of(row)
        return stored

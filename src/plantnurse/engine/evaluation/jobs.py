"""The morning evaluation job, the re-evaluation job and the subscribers that feed them."""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime

from plantnurse.clock import local_date
from plantnurse.config import DEFAULTS
from plantnurse.container import Container
from plantnurse.db.models.engine import EvaluationProgressRow
from plantnurse.domain.enums import DecisionSource, EvalState
from plantnurse.domain.errors import NotFound
from plantnurse.domain.events import (
    PlantCreatedEvent,
    PlantPurgedEvent,
    SpeciesProfileChangedEvent,
)
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import Inventory
from plantnurse.engine.evaluation.engine import EngineImpl

logger = logging.getLogger(__name__)


def profile_serves(plant_key: str | None, profile_key: str) -> bool:
    """A profile is stored under its species key, or under the genus alone when care does not
    differ by species: a genus profile also serves the genus's species (ai-routes.md SpeciesKnowledge)."""
    if plant_key is None:
        return False
    return plant_key == profile_key or plant_key.split(" ")[0] == profile_key


class EvaluationJobs:
    def __init__(self, container: Container, engine: EngineImpl) -> None:
        self._c = container
        self._e = engine

    # -- morning ---------------------------------------------------------------------------------

    async def _progress(
        self, on: object, plant_id: PlantId, state: EvalState, *, attempt: bool
    ) -> None:
        async with self._c.db.transaction() as session:
            row = await session.get(EvaluationProgressRow, (on, int(plant_id)))
            now = self._c.clock.now()
            if row is None:
                session.add(
                    EvaluationProgressRow(
                        local_date=on,
                        plant_id=int(plant_id),
                        state=state,
                        attempts=1 if attempt else 0,
                        updated_at=now,
                    )
                )
            else:
                row.state = state
                row.attempts += 1 if attempt else 0
                row.updated_at = now

    async def run_morning(self, now: datetime) -> None:
        """Evaluate every active plant that has no current decision for today; one advisor call
        first, then the rest four at a time; one failing plant never blocks the others."""
        today = local_date(self._c.clock.now(), await self._e.deps.zone())
        await self._e.mark_morning_started(today)
        self._e.mornings.add(today)  # plants evaluated below do not check coverage one by one
        try:
            await self._morning(today)
        finally:
            self._e.mornings.discard(today)
        await self._e.complete_if_covered(today)

    async def _morning(self, today: date) -> None:
        deps, store = self._e.deps, self._e.store
        plants = await deps.active_plant_ids()
        todo: list[PlantId] = []
        for plant_id in plants:
            if await store.current(plant_id, today) is None:
                todo.append(plant_id)
            else:
                await self._progress(today, plant_id, EvalState.done, attempt=False)
        for plant_id in todo:
            await self._progress(today, plant_id, EvalState.pending, attempt=False)

        async def one(plant_id: PlantId) -> None:
            # a care-triggered re-evaluation may have decided this plant since the list was made
            existing = await store.current(plant_id, today)
            if existing is not None:
                failed = existing.source is DecisionSource.failure_default
                await self._progress(
                    today, plant_id, EvalState.failed if failed else EvalState.done, attempt=False
                )
                return
            await self._progress(today, plant_id, EvalState.pending, attempt=True)
            try:
                decision = await self._e.evaluate_plant(plant_id)
            except NotFound:
                return  # archived meanwhile
            except Exception as exc:  # the pipeline already turns failures into defaults
                logger.error(
                    "evaluation crashed",
                    extra={"plant_id": int(plant_id), "error_type": type(exc).__name__},
                )
                await self._progress(today, plant_id, EvalState.failed, attempt=False)
                return
            failed = decision.source is DecisionSource.failure_default
            await self._progress(
                today, plant_id, EvalState.failed if failed else EvalState.done, attempt=False
            )

        if todo:
            await one(todo[0])  # the first call completes before any other starts
            gate = asyncio.Semaphore(DEFAULTS.ai_decision_concurrency)

            async def gated(plant_id: PlantId) -> None:
                async with gate:
                    await one(plant_id)

            await asyncio.gather(*(gated(p) for p in todo[1:]))

    # -- re-evaluation ---------------------------------------------------------------------------

    async def request(self, plant_id: PlantId) -> None:
        """An input of the plant changed: queue one re-evaluation, and run it now when it is due."""
        queue, now = self._e.reeval, self._c.clock.now()
        await queue.queue(plant_id, now)
        await self._run_if_due(plant_id, now)

    async def request_unless_unchanged(self, plant_id: PlantId) -> None:
        """A photo was added: it is not an input of the decision, so when the plant's inputs are
        what its current decision was made from, nothing is queued and no advisor call is spent
        (engine.md section 3 rule 2). Every other trigger, a profile change included, asks again."""
        if not await self._unchanged(plant_id):
            await self.request(plant_id)

    async def _run_if_due(self, plant_id: PlantId, now: datetime) -> None:
        if await self._e.reeval.claim(plant_id, now):
            try:
                await self._e.evaluate_plant(plant_id)
            except NotFound:
                return  # archived: nothing to evaluate

    async def _unchanged(self, plant_id: PlantId) -> bool:
        """The plant's current decision is an AI one, its review is not due and its input hash is
        what it is now: asking the advisor again would only spend a call."""
        today = local_date(self._c.clock.now(), await self._e.deps.zone())
        current = await self._e.store.current(plant_id, today)
        if current is None or current.source is not DecisionSource.ai or current.review_on <= today:
            return False
        return current.input_hash == await self._e.input_hash(plant_id)

    async def reevaluate(self, now: datetime) -> None:
        """Job `engine.reevaluate` (every tick): run the queued re-evaluations that are due."""
        for plant_id, run_at in sorted((await self._e.reeval.queued()).items()):
            if run_at <= self._c.clock.now():
                await self._run_if_due(plant_id, self._c.clock.now())

    async def wake(self, now: datetime) -> datetime | None:
        queued = await self._e.reeval.queued()
        later = [at for at in queued.values() if at > now]
        return min(later) if later else None

    # -- subscribers -----------------------------------------------------------------------------

    async def on_plant_created(self, event: PlantCreatedEvent) -> None:
        deps = self._e.deps
        today = local_date(self._c.clock.now(), await deps.zone())
        if await self._e.store.current(event.plant_id, today) is None:
            try:
                await self._e.evaluate_plant(event.plant_id)
            except NotFound:
                return

    async def on_plant_purged(self, event: PlantPurgedEvent) -> None:
        await self._e.reeval.forget(event.plant_id)

    async def on_species_profile_changed(self, event: SpeciesProfileChangedEvent) -> None:
        for plant in await self._e.deps.get(Inventory).plants():
            if profile_serves(plant.species_key, event.species_key):
                await self.request(plant.id)

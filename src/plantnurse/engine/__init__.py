"""The engine (T30): job runner, estimator, guards, evaluation and the decision store.

`register(container)` provides Engine, CareGuard, DecisionStore and JobRunner, registers the morning
evaluation and re-evaluation jobs and their subscribers, then the optional sub-packages
`engine.care_windows` (T35) and `engine.nudge_planning` (T37), discovered as app.md section 2 rule 4 says.
"""

from __future__ import annotations

import importlib
import importlib.util
from typing import TYPE_CHECKING, Any

from plantnurse.container import Daily, EveryTick, JobRunner, SettingRef
from plantnurse.domain import events as ev
from plantnurse.domain.engine import CareGuard, DecisionStore, Engine
from plantnurse.domain.services import Household
from plantnurse.engine import constants as k
from plantnurse.engine.decisions.store import DecisionStoreImpl
from plantnurse.engine.evaluation.engine import EngineImpl
from plantnurse.engine.evaluation.jobs import EvaluationJobs
from plantnurse.engine.job_runner.runner import JobRunnerImpl

if TYPE_CHECKING:
    from plantnurse.container import Container

SUBPACKAGES = ("plantnurse.engine.care_windows", "plantnurse.engine.nudge_planning")

# Events that change an input of one plant (engine.md section 3 rule 8). Snoozes, claims, light and
# heating changes are not here: the next morning's input hash sees them.
_PLANT_EVENTS: tuple[type[Any], ...] = (
    ev.CareLoggedEvent,
    ev.ReadingRecordedEvent,
    ev.EnvironmentRecordedEvent,
    ev.StatusChangedEvent,
    ev.SymptomRecordedEvent,
    ev.SymptomClosedEvent,
    ev.DiagnosisRecordedEvent,
    ev.DiagnosisClosedEvent,
    ev.PlantFactsChangedEvent,
    ev.SpeciesSetEvent,
    ev.PlacementChangedEvent,
    ev.WeatherAlertEvent,
    ev.PhotoLinkedEvent,
)


def _plants_of(event: Any) -> tuple[Any, ...]:
    if isinstance(event, ev.VoidedEvent):
        return tuple(event.plant_ids)
    if isinstance(event, ev.PhotoLinkedEvent | ev.PhotoAddedEvent) and event.plant_id is None:
        return ()
    return (event.plant_id,)


def register(container: Container) -> None:
    store = DecisionStoreImpl(container)
    engine = EngineImpl(container, store)
    jobs = EvaluationJobs(container, engine)

    async def zone() -> Any:
        return await engine.deps.zone()

    async def settings() -> Any:
        household = engine.deps.opt(Household)
        return await household.settings() if household is not None else None

    runner = JobRunnerImpl(
        db=container.db,
        clock=container.clock,
        registry=container.jobs,
        zone=zone,
        settings=settings,
    )
    container.provide(Engine, engine)
    container.provide(CareGuard, engine)  # services look it up per call
    container.provide(DecisionStore, store)
    container.provide(JobRunner, runner)
    container.on_shutdown(runner.close)

    container.jobs.add(
        k.JOB_EVALUATE,
        Daily(SettingRef("evaluation_time")),
        ("light.yesterday", "care.risks"),
        jobs.run_morning,
    )
    container.jobs.add(k.JOB_REEVALUATE, EveryTick(), (), jobs.reevaluate, wake=jobs.wake)

    bus = container.events

    def queue_handler(plant_id_of: Any) -> Any:
        async def handler(event: Any) -> None:
            for plant_id in plant_id_of(event):
                await jobs.request(plant_id)

        return handler

    for event_type in _PLANT_EVENTS:
        bus.subscribe(
            event_type, f"engine.reevaluate.{event_type.event_type}", queue_handler(_plants_of)
        )
    bus.subscribe(ev.VoidedEvent, "engine.reevaluate.voided", queue_handler(_plants_of))

    async def resolved_with_reading(event: ev.OccurrenceResolvedEvent) -> None:
        # a check done with a reading, a watering or other care done through a task: neither emits its
        # own event (events.md section 2), and the morning decision is stale (engine.md section 3 rule 8)
        if event.record_ref and event.record_ref.startswith(("reading:", "care:")):
            await jobs.request(event.plant_id)

    bus.subscribe(
        ev.OccurrenceResolvedEvent, "engine.reevaluate.resolved_reading", resolved_with_reading
    )

    async def photo_added(event: ev.PhotoAddedEvent) -> None:
        for plant_id in _plants_of(event):
            await jobs.request_unless_unchanged(plant_id)

    bus.subscribe(ev.PhotoAddedEvent, "engine.reevaluate.photo_added", photo_added)
    bus.subscribe(ev.PlantCreatedEvent, "engine.evaluate_new_plant", jobs.on_plant_created)
    bus.subscribe(ev.PlantPurgedEvent, "engine.purge_plant", jobs.on_plant_purged)
    bus.subscribe(
        ev.SpeciesProfileChangedEvent,
        "engine.reevaluate.species_profile",
        jobs.on_species_profile_changed,
    )

    for name in SUBPACKAGES:
        if importlib.util.find_spec(name) is not None:
            importlib.import_module(name).register(container)

"""Care windows and occurrences (T35): windows, occurrences from decisions and readings, calibration,
chore recurrence, snooze limits, care days, Upcoming and Attention.

`register(container)` provides `CareWindowsPart` (the Engine delegates to it at call time), subscribes
to the events that change what is due and registers the job `engine.first_chores`.

For the nudge planner (T37): `care_days` is the pure care-day rule, and `reconcile_occurrences` brings
every plant's occurrences in line with its current decision (call it first, engine.md section 4).
"""

from __future__ import annotations

from datetime import date
from typing import Any, cast

from plantnurse.container import Container, Daily
from plantnurse.domain import events as ev
from plantnurse.domain.engine import CareWindowsPart
from plantnurse.engine.care_windows import constants as k
from plantnurse.engine.care_windows.care_days import care_days
from plantnurse.engine.care_windows.part import CareWindowsImpl
from plantnurse.engine.care_windows.planner import Planner

__all__ = ["care_days", "reconcile_occurrences", "register"]


async def reconcile_occurrences(container: Container, local_date: date) -> None:
    """Idempotent: bring every plant's occurrences in line with its current decision for that date."""
    await Planner(container, CareWindowsImpl(container)).reconcile_occurrences(local_date)


def register(container: Container) -> None:
    part = CareWindowsImpl(container)
    planner = Planner(container, part)
    container.provide(CareWindowsPart, part)

    async def plant_created(event: ev.PlantCreatedEvent) -> None:
        await planner.plant_pass(event.plant_id)

    async def plant_restored(event: ev.PlantRestoredEvent) -> None:
        await planner.plant_pass(event.plant_id)
        await planner.reconcile_calibration(await planner.deps.today())

    async def medium_changed(event: ev.PlantFactsChangedEvent) -> None:
        if "medium" in event.fields:  # open checks that no longer fit the medium are withdrawn
            await planner.sync_plant(event.plant_id)

    async def species_set(event: ev.SpeciesSetEvent) -> None:
        plant = await planner._plant(event.plant_id)
        if plant is not None:
            await planner.ensure_chores(plant, await planner.deps.today())

    async def decision_stored(event: ev.DecisionStoredEvent) -> None:
        await planner.sync_plant(event.plant_id)

    async def evaluation_completed(event: ev.EvaluationCompletedEvent) -> None:
        await planner.spring_wake_up(event.local_date)

    bus = container.events
    bus.subscribe(
        ev.EvaluationCompletedEvent,
        "engine.care_windows.evaluation_completed",
        evaluation_completed,
    )
    bus.subscribe(ev.DecisionStoredEvent, "engine.care_windows.decision_stored", decision_stored)
    bus.subscribe(
        ev.ReadingRecordedEvent, "engine.care_windows.reading_recorded", planner.on_reading
    )
    bus.subscribe(ev.VoidedEvent, "engine.care_windows.voided", planner.on_voided)
    bus.subscribe(ev.OccurrenceResolvedEvent, "engine.care_windows.resolved", planner.on_resolved)
    bus.subscribe(ev.DiagnosisRecordedEvent, "engine.care_windows.diagnosis", planner.on_diagnosis)
    bus.subscribe(ev.CareLoggedEvent, "engine.care_windows.care_logged", planner.on_care_logged)
    bus.subscribe(ev.PlantCreatedEvent, "engine.care_windows.plant_created", plant_created)
    for answered in (ev.FactStateChangedEvent, ev.PlantFactsChangedEvent, ev.PlacementChangedEvent):
        bus.subscribe(
            answered,
            f"engine.care_windows.intake.{answered.event_type}",
            cast(Any, planner.on_intake_answered),  # one handler for three event types
        )
    bus.subscribe(ev.PlantFactsChangedEvent, "engine.care_windows.medium_changed", medium_changed)
    bus.subscribe(ev.PlantRestoredEvent, "engine.care_windows.plant_restored", plant_restored)
    bus.subscribe(ev.SpeciesSetEvent, "engine.care_windows.species_set", species_set)
    bus.subscribe(ev.PlantPurgedEvent, "engine.care_windows.plant_purged", planner.on_purged)

    container.jobs.add(
        k.JOB_FIRST_CHORES, Daily(k.JOB_FIRST_CHORES_AT), (), planner.run_first_chores
    )

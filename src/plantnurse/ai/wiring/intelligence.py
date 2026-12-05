"""Registers T25: PlantIntelligence (identify, diagnose, rescue plan, second opinion, dossier), the dossier
rebuild subscribers and the deletion subscribers.

Other packages' protocols (services, engine, light, weather, care) are resolved when a call is made, not
here: they register after ai does (wiring modules load in sorted name order, `intelligence` before `species`),
so T21's identifier is looked up lazily too.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from plantnurse.ai.analyses import Analyses
from plantnurse.ai.deletion import Deletion
from plantnurse.ai.diagnose import Diagnoser
from plantnurse.ai.dossier import Dossiers
from plantnurse.ai.errors import DateGuardViolation
from plantnurse.ai.gateway import Gateway
from plantnurse.ai.guard_context import Ports
from plantnurse.ai.identify import Identifier
from plantnurse.ai.intelligence import SECOND_OPINION_DAYS, SqlPlantIntelligence
from plantnurse.ai.late import Late
from plantnurse.ai.rescue import RescuePlanner
from plantnurse.container import Container
from plantnurse.domain import events as ev
from plantnurse.domain.ai import PlantIntelligence
from plantnurse.domain.errors import NotAvailable, NotFound
from plantnurse.domain.ids import PlantId
from plantnurse.events import Event

logger = logging.getLogger(__name__)

# The events that change a fact in the dossier (ai-routes.md 12, subscriber `ai.dossier`).
DOSSIER_EVENTS: tuple[type[Event], ...] = (
    ev.PlantCreatedEvent,
    ev.PlantFactsChangedEvent,
    ev.SpeciesSetEvent,
    ev.PlacementChangedEvent,
    ev.StatusChangedEvent,
    ev.DiagnosisRecordedEvent,
    ev.PlanRecordedEvent,
    ev.NoteAddedEvent,
    ev.CareLoggedEvent,
)


def register(container: Container) -> None:
    ports = Ports(container.get, container.has)
    analyses = Analyses(container.db, container.clock)
    late = Late(analyses)
    dossiers = Dossiers(db=container.db, clock=container.clock, ports=ports)
    gateway = container.get(Gateway)
    diagnoser = Diagnoser(
        gateway=gateway,
        analyses=analyses,
        late=late,
        dossiers=dossiers,
        ports=ports,
        clock=container.clock,
    )
    rescuer = RescuePlanner(
        gateway=gateway,
        analyses=analyses,
        late=late,
        dossiers=dossiers,
        ports=ports,
        clock=container.clock,
        second_opinion_days=SECOND_OPINION_DAYS,
    )
    intelligence = SqlPlantIntelligence(
        identifier=lambda: container.get(Identifier),
        diagnoser=diagnoser,
        rescuer=rescuer,
        dossiers=dossiers,
    )
    container.provide(PlantIntelligence, intelligence)
    container.provide(Dossiers, dossiers)
    container.provide(Late, late)

    async def rebuild(plant_id: PlantId) -> None:
        try:
            await dossiers.ensure(plant_id)
        except NotFound:  # purged or never existed: nothing to build
            return
        except NotAvailable:  # a service is down; the next read rebuilds
            logger.warning("dossier rebuild skipped: a service is not available")
        except DateGuardViolation:  # a volatile value in the dossier: keep the stored one
            logger.error(
                "dossier rebuild refused by the date guard", extra={"plant_id": int(plant_id)}
            )

    def handler[E: Event](plant_of: Callable[[E], PlantId]) -> Callable[[E], Awaitable[None]]:
        async def run(event: E) -> None:
            await rebuild(plant_of(event))

        return run

    for event_type in DOSSIER_EVENTS:
        container.events.subscribe(
            event_type,
            f"ai.dossier.{event_type.event_type}",
            handler(lambda e: e.plant_id),  # type: ignore[attr-defined]
        )

    async def profile_changed(event: ev.SpeciesProfileChangedEvent) -> None:
        """Every plant of that species key (a genus profile also serves the genus's species)."""
        for plant in await ports.inventory.plants():
            key = plant.species_key
            if key is not None and (
                key == event.species_key or key.split(" ")[0] == event.species_key
            ):
                await rebuild(plant.id)

    container.events.subscribe(
        ev.SpeciesProfileChangedEvent, "ai.dossier.species_profile_changed", profile_changed
    )
    deletion = Deletion(analyses=analyses, dossiers=dossiers)
    container.events.subscribe(ev.PhotoDeletedEvent, "ai.discard_photo", deletion.photo_deleted)
    container.events.subscribe(ev.PlantPurgedEvent, "ai.purge_plant", deletion.plant_purged)

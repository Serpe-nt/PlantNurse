"""Render (T32): the four code-drawn images, their cache and Telegram file IDs. Provides `Render`.

Fonts: `render/fonts/` (DejaVu Sans, with its licence). Constants: `render.constants`, theme: `render.theme`.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from plantnurse.domain.ai import SpeciesKnowledge
from plantnurse.domain.art import ArtLibrary
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import Engine
from plantnurse.domain.events import PhotoDeletedEvent, PlantPurgedEvent
from plantnurse.domain.light_weather import Light
from plantnurse.domain.render import Render
from plantnurse.domain.services import Care, Health, Household, Inventory, Photos, Users
from plantnurse.render.constants import PRUNE_AT, PRUNE_JOB
from plantnurse.render.resolve import Ports
from plantnurse.render.service import RenderService

if TYPE_CHECKING:
    from plantnurse.container import Container

__all__ = ["RenderService", "register"]


def register(container: Container) -> None:
    """Bind Render, subscribe to photo_deleted and plant_purged, add the daily render.prune job."""
    from plantnurse.container import Daily

    def art() -> ArtLibrary | None:
        return container.get(ArtLibrary) if container.has(ArtLibrary) else None

    ports = Ports(
        household=lambda: container.get(Household),
        users=lambda: container.get(Users),
        inventory=lambda: container.get(Inventory),
        photos=lambda: container.get(Photos),
        care=lambda: container.get(Care),
        health=lambda: container.get(Health),
        engine=lambda: container.get(Engine),
        light=lambda: container.get(Light),
        species=lambda: container.get(SpeciesKnowledge),
        advisor=lambda: container.get(CareAdvisor),
        art=art,
    )
    service = RenderService(
        db=container.db,
        clock=container.clock,
        data_dir=container.settings.data_dir,
        ports=ports,
    )
    container.provide(Render, service)
    container.events.subscribe(PhotoDeletedEvent, "render.photo_deleted", service.on_photo_deleted)
    container.events.subscribe(PlantPurgedEvent, "render.plant_purged", service.on_plant_purged)

    async def prune_job(now: datetime) -> None:
        await service.prune(now)

    container.jobs.add(PRUNE_JOB, Daily(PRUNE_AT), (), prune_job)

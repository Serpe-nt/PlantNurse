"""Derived data goes when its source goes (ai-routes.md 5.2 rule 5, 12).

`photo_deleted`: every analysis built on one of the event's blob hashes is discarded. `plant_purged`: the
plant's dossier and analyses are deleted (the foreign keys cascade; this does it explicitly too, so the
handler does not depend on the cascade), and the analyses with no plant that used one of its blobs.
Species profiles are shared knowledge and stay. Both handlers are idempotent: a repeat finds nothing.
"""

from __future__ import annotations

import logging

from plantnurse.ai.analyses import Analyses
from plantnurse.ai.dossier import Dossiers
from plantnurse.domain.events import PhotoDeletedEvent, PlantPurgedEvent

logger = logging.getLogger(__name__)


class Deletion:
    def __init__(self, *, analyses: Analyses, dossiers: Dossiers) -> None:
        self._analyses = analyses
        self._dossiers = dossiers

    async def photo_deleted(self, event: PhotoDeletedEvent) -> None:
        gone = await self._analyses.discard_with_images(event.blob_hashes)
        logger.info("analyses discarded for a deleted photo", extra={"count": gone})

    async def plant_purged(self, event: PlantPurgedEvent) -> None:
        await self._dossiers.delete(event.plant_id)
        await self._analyses.discard_for_plant(event.plant_id)
        await self._analyses.discard_with_images(event.blob_hashes, unplanted=True)

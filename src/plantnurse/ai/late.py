"""Late results (ai-routes.md 5.3): a result is applied once, and only to the plant state it was built for.

Every request about a plant is stamped when it is built: its revision (diagnose, photo_compare,
weekly_review) or its episode (rescue_plan, both inputs). When the result returns, `revision_open` or
`episode_open` says whether it may still be applied. A result that may not is kept as dated history
(an `analyses` row with `superseded = True`) and changes nothing else. T36 reuses this module.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from sqlalchemy.exc import IntegrityError

from plantnurse.ai.analyses import Analyses, AnalysisKey
from plantnurse.domain.enums import PlantStatus
from plantnurse.domain.errors import NotFound
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import Inventory

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Stored:
    """What `Late.store` did with a result."""

    analysis_id: int | None  # None: nothing was stored (fallback-served)
    applicable: bool  # the result may be applied (and, when stored, was marked applied)


class Late:
    def __init__(self, analyses: Analyses) -> None:
        self._analyses = analyses
        self._locks: dict[str, asyncio.Lock] = {}

    def lock(self, key: AnalysisKey) -> asyncio.Lock:
        """One lock per cache key: two identical requests in flight make one API call and one record."""
        return self._locks.setdefault(key.digest, asyncio.Lock())

    @staticmethod
    async def revision_open(inventory: Inventory, plant_id: PlantId, revision: int) -> bool:
        """Revision stamp: the plant still has the revision the request was built from and is not archived."""
        try:
            plant = await inventory.plant(plant_id)
        except NotFound:
            return False
        return plant.archived_at is None and plant.revision == revision

    @staticmethod
    async def episode_open(inventory: Inventory, plant_id: PlantId) -> bool:
        """Episode stamp: the plant is not archived and its status is not healthy."""
        try:
            plant = await inventory.plant(plant_id)
        except NotFound:
            return False
        return plant.archived_at is None and plant.status is not PlantStatus.healthy

    async def store(
        self,
        key: AnalysisKey,
        result: Any,
        *,
        served_model: str | None,
        fallback_served: bool,
        plant_id: PlantId,
        plant_revision: int | None,
        applicable: bool,
        defer_apply: bool = False,
    ) -> Stored:
        """Write the analyses row (insert-or-ignore, so a result delivered twice is stored once).

        Fallback-served results are used but never stored; a late one is dropped and logged. A stored result
        is marked applied when it may be applied and superseded when it may not. With `defer_apply` it is
        stored not applied; the caller sets `applied` (`Analyses.mark_applied`) once the effects happened,
        so a stored row with `applied = False` and no `superseded` is a result still to apply."""
        if fallback_served or served_model != key.model:
            if not applicable:
                logger.info(
                    "late fallback-served result dropped", extra={"plant_id": int(plant_id)}
                )
            return Stored(None, applicable)
        try:
            await self._analyses.put(
                key,
                result,
                served_model,
                plant_id=plant_id,
                plant_revision=plant_revision,
                applied=applicable and not defer_apply,
                superseded=not applicable,
            )
        except IntegrityError:
            # the plant was purged while the call ran (the one foreign key of analyses): no row may name
            # it, the paid call must not raise, and there is nothing left to apply the result to
            logger.info("late result dropped: its plant is gone", extra={"plant_id": int(plant_id)})
            return Stored(None, False)
        stored = await self._analyses.get(key)
        if not applicable:
            logger.info("late result kept as superseded history", extra={"plant_id": int(plant_id)})
        return Stored(None if stored is None else stored.id, applicable)

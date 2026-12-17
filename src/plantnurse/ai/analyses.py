"""The analyses cache every photo route reuses (ai-routes.md 5).

A result is stored under a key built from the ordered image hashes, the route, the model, the effort, both
prompt versions, the schema hash, the caption (hashed) and the caller's extra key parts. Only an `ok`
result served by the requested model is written (the caller checks); writes are insert-or-ignore.
The discard methods are for T25's `photo_deleted` and `plant_purged` subscribers.
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.sqlite import insert

from plantnurse.clock import Clock
from plantnurse.db.models.ai import AnalysisRow
from plantnurse.domain.canonical import content_hash
from plantnurse.domain.enums import Effort, Route
from plantnurse.domain.ids import PlantId
from plantnurse.events import TxSource
from plantnurse.state import cast_rowcount


@dataclass(frozen=True)
class AnalysisKey:
    route: Route
    model: str  # the requested model
    effort: Effort
    prompt_shared: str  # e.g. "shared_v1"
    prompt_route: str  # e.g. "identify_v1"
    schema_hash: str
    image_hashes: tuple[str, ...]  # of the images sent, in the order sent
    caption: str | None = None
    extra: Mapping[str, Any] | None = None  # per route, ai-routes.md 5.1

    @property
    def caption_hash(self) -> str | None:
        return (
            None
            if self.caption is None
            else hashlib.sha256(self.caption.encode("utf-8")).hexdigest()
        )

    @property
    def digest(self) -> str:
        return content_hash(
            {
                "route": self.route.value,
                "model": self.model,
                "effort": self.effort.value,
                "prompt_shared": self.prompt_shared,
                "prompt_route": self.prompt_route,
                "schema_hash": self.schema_hash,
                "image_hashes": list(self.image_hashes),
                "caption_hash": self.caption_hash,
                "extra": None if self.extra is None else dict(self.extra),
            }
        )


@dataclass(frozen=True)
class StoredAnalysis:
    id: int
    result: Any  # the stored JSON of the route's output model
    served_model: str
    plant_id: PlantId | None
    plant_revision: int | None
    applied: bool
    superseded: bool
    created_at: datetime | None = None


class Analyses:
    def __init__(self, db: TxSource, clock: Clock) -> None:
        self._db = db
        self._clock = clock

    async def get(self, key: AnalysisKey) -> StoredAnalysis | None:
        async with self._db.session() as session:
            row = (
                await session.execute(
                    select(AnalysisRow).where(AnalysisRow.cache_key == key.digest)
                )
            ).scalar_one_or_none()
            if row is None:
                return None
            return StoredAnalysis(
                row.id,
                row.result,
                row.served_model,
                None if row.plant_id is None else PlantId(row.plant_id),
                row.plant_revision,
                row.applied,
                row.superseded,
                row.created_at,
            )

    async def put(
        self,
        key: AnalysisKey,
        result: Any,
        served_model: str,
        *,
        plant_id: PlantId | None = None,
        plant_revision: int | None = None,
        applied: bool = False,
        superseded: bool = False,
    ) -> None:
        """Insert-or-ignore on the cache key, so a result delivered twice is stored once."""
        statement = (
            insert(AnalysisRow)
            .values(
                cache_key=key.digest,
                route=key.route,
                model=key.model,
                served_model=served_model,
                effort=key.effort,
                prompt_version_shared=key.prompt_shared,
                prompt_version_route=key.prompt_route,
                schema_hash=key.schema_hash,
                image_hashes=list(key.image_hashes),
                caption_hash=key.caption_hash,
                extra_key=None if key.extra is None else dict(key.extra),
                plant_id=plant_id,
                plant_revision=plant_revision,
                result=result,
                applied=applied,
                superseded=superseded,
                created_at=self._clock.now(),
            )
            .on_conflict_do_nothing(index_elements=["cache_key"])
        )
        async with self._db.transaction() as session:
            await session.execute(statement)

    async def mark_applied(self, key: AnalysisKey) -> None:
        """Set `applied` on a stored row once its effects have happened (a row stored with `applied = False`)."""
        async with self._db.transaction() as session:
            await session.execute(
                update(AnalysisRow).where(AnalysisRow.cache_key == key.digest).values(applied=True)
            )

    async def discard_with_images(
        self, blob_hashes: Collection[str], *, unplanted: bool = False
    ) -> int:
        """Delete every analysis that used one of these image hashes (photo_deleted); with `unplanted`
        only rows with no plant (plant_purged: the others go with their plant by cascade). Idempotent."""
        wanted = set(blob_hashes)
        if not wanted:
            return 0
        # shortcut: filters in Python; a household's analyses are few, upgrade to json_each if not
        async with self._db.transaction() as session:
            rows = (
                await session.execute(
                    select(AnalysisRow.id, AnalysisRow.image_hashes, AnalysisRow.plant_id)
                )
            ).all()
            ids = [
                r.id
                for r in rows
                if wanted.intersection(r.image_hashes or ())
                and (not unplanted or r.plant_id is None)
            ]
            if ids:
                await session.execute(delete(AnalysisRow).where(AnalysisRow.id.in_(ids)))
            return len(ids)

    async def discard_for_plant(self, plant_id: PlantId) -> int:
        async with self._db.transaction() as session:
            result = await session.execute(
                delete(AnalysisRow).where(AnalysisRow.plant_id == plant_id)
            )
            return cast_rowcount(result)

"""RenderService: the Render protocol over the cache (render.md rules 1, 3, 4, 5, 11, 12).

Flow of every image method: resolve the input DTO, compute the key, look up render_cache; a hit with its file
returns without drawing; a row whose file is gone is drawn again at the same path; no row draws, writes the
file (temporary name, then rename) and inserts the row. Drawing runs in a worker thread, at most
RENDER_CONCURRENCY at a time.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from pydantic import BaseModel

from plantnurse.clock import Clock
from plantnurse.container import Database
from plantnurse.domain.canonical import content_hash
from plantnurse.domain.enums import Language, RenderKind
from plantnurse.domain.events import PhotoDeletedEvent, PlantPurgedEvent
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.render import (
    RENDER_SIZES,
    HealthTimelineInput,
    PlantCardInput,
    RenderResult,
    RoomMapInput,
    SunChartInput,
)
from plantnurse.render.card import build_plant_card
from plantnurse.render.chart import build_sun_chart
from plantnurse.render.constants import (
    LIBRARY_VERSIONS,
    RENDER_CACHE_MAX_AGE_DAYS,
    RENDER_CONCURRENCY,
    RENDER_DIR_MODE,
    RENDER_FILE_MODE,
    RENDERER_VERSIONS,
    THEME_VERSION,
)
from plantnurse.render.layout import Spec
from plantnurse.render.raster import Sources, rasterise
from plantnurse.render.resolve import Ports, Resolved, Resolver
from plantnurse.render.roommap import build_room_map
from plantnurse.render.store import Entry, RenderStore
from plantnurse.render.timeline import build_health_timeline

logger = logging.getLogger(__name__)

type Rasterise = Callable[[Spec, Sources], bytes]


def cache_key(kind: RenderKind, data: BaseModel, lang: Language = Language.en) -> str:
    """SHA-256 of the canonical JSON of kind, renderer version, theme version, libraries and input.

    The language is part of the input, but left out for English, so every English key is what it was
    before there were languages (i18n.md section 4)."""
    if lang is not Language.en:
        return content_hash(
            {
                "kind": kind,
                "renderer_version": RENDERER_VERSIONS[kind],
                "theme_version": THEME_VERSION,
                "libraries": dict(LIBRARY_VERSIONS),
                "input": {**data.model_dump(mode="python"), "language": lang},
            }
        )
    return content_hash(
        {
            "kind": kind,
            "renderer_version": RENDERER_VERSIONS[kind],
            "theme_version": THEME_VERSION,
            "libraries": dict(LIBRARY_VERSIONS),
            "input": data,
        }
    )


def build_spec(kind: RenderKind, data: BaseModel, lang: Language = Language.en) -> Spec:
    """The layout of an input DTO; the one place that maps a kind to its renderer."""
    if isinstance(data, PlantCardInput):
        return build_plant_card(data, lang)
    if isinstance(data, RoomMapInput):
        return build_room_map(data, lang)
    if isinstance(data, SunChartInput):
        return build_sun_chart(data, lang)
    if isinstance(data, HealthTimelineInput):
        return build_health_timeline(data, lang)
    raise TypeError(f"no renderer for {type(data).__name__} ({kind.value})")


@dataclass(eq=False)
class _Job:
    """A draw in progress; a delete or purge handled meanwhile marks it dead (rule 12)."""

    kind: RenderKind
    plant_id: int | None = None
    attachments: frozenset[int] = frozenset()
    dead: bool = False
    # events handled before the resolver answered: bind() applies them (rule 12)
    gone: set[int] = field(default_factory=set)
    purged: set[int] = field(default_factory=set)

    def bind(self, resolved: Resolved) -> None:
        self.plant_id = None if resolved.plant_id is None else int(resolved.plant_id)
        self.attachments = frozenset(int(a) for a in resolved.attachments)
        self.dead = self.dead or bool(self.attachments & self.gone) or self.plant_id in self.purged


class RenderService:
    def __init__(
        self,
        *,
        db: Database,
        clock: Clock,
        data_dir: Path,
        ports: Ports,
        concurrency: int = RENDER_CONCURRENCY,
    ) -> None:
        self._clock = clock
        self._data_dir = data_dir
        self._store = RenderStore(db, clock)
        self._resolver = Resolver(clock, ports)
        self._slots = asyncio.Semaphore(concurrency)
        self._jobs: list[_Job] = []
        self.rasterise: Rasterise = rasterise  # the one drawing call; tests wrap it to count draws

    # -- the protocol ------------------------------------------------------------------------

    async def plant_card(self, plant_id: PlantId, *, lang: Language = Language.en) -> RenderResult:
        return await self._serve_fresh(
            RenderKind.plant_card, lambda: self._resolver.plant_card(plant_id), lang
        )

    async def room_map(self, room_id: RoomId, *, lang: Language = Language.en) -> RenderResult:
        return await self._serve_fresh(
            RenderKind.room_map, lambda: self._resolver.room_map(room_id), lang
        )

    async def sun_chart(self, plant_id: PlantId, *, lang: Language = Language.en) -> RenderResult:
        return await self._serve_fresh(
            RenderKind.sun_chart, lambda: self._resolver.sun_chart(plant_id), lang
        )

    async def health_timeline(
        self, plant_id: PlantId, days: int = 90, *, lang: Language = Language.en
    ) -> RenderResult:
        return await self._serve_fresh(
            RenderKind.health_timeline, lambda: self._resolver.health_timeline(plant_id, days), lang
        )

    async def set_file_id(self, key: str, file_id: str) -> None:
        await self._store.set_file_id(key, file_id)

    async def forget_file_id(self, key: str) -> None:
        await self._store.set_file_id(key, None)

    # -- the cache ---------------------------------------------------------------------------

    def _result(self, kind: RenderKind, key: str, path: Path, file_id: str | None) -> RenderResult:
        width, height = RENDER_SIZES[kind]
        return RenderResult(
            key=key,
            kind=kind,
            path=path,
            width=width,
            height=height,
            telegram_file_id=file_id,
        )

    async def _serve_fresh(
        self, kind: RenderKind, resolve: Callable[[], Awaitable[Resolved]], lang: Language
    ) -> RenderResult:
        """Resolve and serve; when a photo was deleted during the draw its image is gone, so resolve
        again (the input no longer holds the photo) and draw once more."""
        result = await self._serve(kind, None, lang, resolve)
        if not result.path.exists():
            result = await self._serve(kind, None, lang, resolve)
        return result

    async def _serve(
        self,
        kind: RenderKind,
        resolved: Resolved | None,
        lang: Language = Language.en,
        resolve: Callable[[], Awaitable[Resolved]] | None = None,
    ) -> RenderResult:
        # the job exists before the resolver reads anything, so a delete during the read is seen
        job = _Job(kind)
        self._jobs.append(job)
        try:
            if resolved is None:
                assert resolve is not None
                resolved = await resolve()
            job.bind(resolved)
            return await self._serve_job(kind, resolved, lang, job)
        finally:
            self._jobs.remove(job)

    async def _serve_job(
        self, kind: RenderKind, resolved: Resolved, lang: Language, job: _Job
    ) -> RenderResult:
        key = cache_key(kind, resolved.data, lang)
        entry = await self._store.get(key)
        if entry is not None and self._path(entry).exists():
            await self._store.touch(key)
            return self._result(kind, key, self._path(entry), entry.telegram_file_id)
        async with self._slots:
            entry = await self._store.get(key)  # another caller may have drawn it while we waited
            if entry is not None and self._path(entry).exists():
                return self._result(kind, key, self._path(entry), entry.telegram_file_id)
            relative = f"render/{key[:2]}/{key}.png" if entry is None else entry.path
            path = (self._data_dir / relative).resolve()
            png = await asyncio.to_thread(self._draw, kind, resolved, lang)
            await asyncio.to_thread(_write_atomic, path, png)
        if entry is None:
            await self._store.add(
                Entry(
                    key=key,
                    kind=kind,
                    path=relative,
                    plant_id=resolved.plant_id,
                    attachment_ids=tuple(int(a) for a in resolved.attachments),
                    telegram_file_id=None,
                )
            )
        else:
            await self._store.touch(key)
        if job.dead:  # a delete or purge was handled while this drew: nothing of it may stay
            path.unlink(missing_ok=True)
            await self._store.remove([key])
        return self._result(kind, key, path, entry.telegram_file_id if entry else None)

    def _path(self, entry: Entry) -> Path:
        return (self._data_dir / entry.path).resolve()

    def _draw(self, kind: RenderKind, resolved: Resolved, lang: Language = Language.en) -> bytes:
        return self.rasterise(build_spec(kind, resolved.data, lang), resolved.sources)

    # -- clean-up (rule 12); every handler tolerates a repeat -------------------------------

    async def _drop(self, entries: list[Entry]) -> None:
        for e in entries:
            self._path(e).unlink(missing_ok=True)
        await self._store.remove([e.key for e in entries])

    async def on_photo_deleted(self, event: PhotoDeletedEvent) -> None:
        gone = int(event.attachment_id)
        for job in self._jobs:
            job.gone.add(gone)
            job.dead = job.dead or gone in job.attachments
        await self._drop([e for e in await self._store.all() if gone in e.attachment_ids])

    async def on_plant_purged(self, event: PlantPurgedEvent) -> None:
        purged = int(event.plant_id)
        for job in self._jobs:
            job.purged.add(purged)
            job.dead = job.dead or job.plant_id == purged or job.kind is RenderKind.room_map
        await self._drop(
            [
                e
                for e in await self._store.all()
                if e.plant_id == purged or e.kind is RenderKind.room_map
            ]
        )

    async def prune(self, now: datetime | None = None) -> int:
        """Delete entries unused for RENDER_CACHE_MAX_AGE_DAYS, row and file; returns how many."""
        cutoff = (now or self._clock.now()) - timedelta(days=RENDER_CACHE_MAX_AGE_DAYS)
        old = list(await self._store.older_than(cutoff))
        await self._drop(old)
        return len(old)


def _write_atomic(path: Path, data: bytes) -> None:
    """Temporary name, then rename; file mode 600 and folders 700 (app.md section 11)."""
    for folder in (path.parent.parent, path.parent):
        folder.mkdir(exist_ok=True, mode=RENDER_DIR_MODE)
        os.chmod(folder, RENDER_DIR_MODE)  # the umask only removes bits; this states the mode
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, RENDER_FILE_MODE)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    os.chmod(tmp, RENDER_FILE_MODE)
    tmp.replace(path)

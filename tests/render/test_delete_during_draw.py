"""Render rule 12 and rule 1: a photo deleted or a plant purged while its image is being drawn leaves
no row and no file behind."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

from pydantic import BaseModel

from plantnurse.domain.enums import Language, RenderKind
from plantnurse.domain.events import PhotoDeletedEvent, PlantPurgedEvent
from plantnurse.domain.ids import AttachmentId, PlantId
from plantnurse.render.resolve import Resolved
from tests.render.conftest import World


class _Probe(BaseModel):
    x: int = 1


async def _serve_while(world: World, handler: Any, resolved: Resolved) -> tuple[Any, list[Any]]:
    svc = world.render
    gate = threading.Event()

    def slow_draw(kind: RenderKind, res: Resolved, lang: Language = Language.en) -> bytes:
        gate.wait(10)
        return b"\x89PNG-probe"

    svc._draw = slow_draw  # type: ignore[method-assign,assignment]
    task = asyncio.create_task(svc._serve(RenderKind.plant_card, resolved))
    await asyncio.sleep(0.2)
    await handler(svc)
    gate.set()
    result = await task
    return result, list(await svc._store.all())


async def test_photo_deleted_during_the_draw_leaves_no_row_and_no_file(world: World) -> None:
    resolved = Resolved(data=_Probe(), plant_id=PlantId(1), attachments=(AttachmentId(7),))

    async def handler(svc: Any) -> None:
        await svc.on_photo_deleted(
            PhotoDeletedEvent(
                attachment_id=AttachmentId(7),
                plant_id=PlantId(1),
                blob_hashes=(),
                blob_deleted=True,
                occurred_at=world.clock.now(),
            )
        )

    result, entries = await _serve_while(world, handler, resolved)
    assert entries == []
    assert not result.path.exists()


async def test_plant_purged_during_the_draw_leaves_no_row_and_no_file(world: World) -> None:
    resolved = Resolved(data=_Probe(), plant_id=PlantId(1))

    async def handler(svc: Any) -> None:
        await svc.on_plant_purged(
            PlantPurgedEvent(plant_id=PlantId(1), blob_hashes=(), occurred_at=world.clock.now())
        )

    result, entries = await _serve_while(world, handler, resolved)
    assert entries == []
    assert not result.path.exists()


async def test_an_unrelated_delete_during_the_draw_keeps_the_entry(world: World) -> None:
    resolved = Resolved(data=_Probe(), plant_id=PlantId(1), attachments=(AttachmentId(7),))

    async def handler(svc: Any) -> None:
        await svc.on_photo_deleted(
            PhotoDeletedEvent(
                attachment_id=AttachmentId(8),
                plant_id=PlantId(1),
                blob_hashes=(),
                blob_deleted=True,
                occurred_at=world.clock.now(),
            )
        )

    result, entries = await _serve_while(world, handler, resolved)
    assert [e.key for e in entries] == [result.key]
    assert result.path.exists()

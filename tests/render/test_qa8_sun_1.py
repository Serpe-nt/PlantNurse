"""QA8: a photo deleted while the resolver reads it leaves no row and no file; a long estimate keeps its label."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from plantnurse.domain.enums import Language
from plantnurse.domain.events import PhotoDeletedEvent
from plantnurse.domain.ids import AttachmentId, PlantId
from plantnurse.domain.render import SpeciesLabel
from plantnurse.render import card
from plantnurse.render.resolve import Resolved
from tests.render import factories as f
from tests.render.conftest import World, world  # noqa: F401


class _Probe(BaseModel):
    x: int = 1


async def test_photo_deleted_during_resolve_leaves_no_row_and_no_file(world: World) -> None:  # noqa: F811
    svc: Any = world.render

    async def resolving(plant_id: PlantId) -> Resolved:
        await svc.on_photo_deleted(
            PhotoDeletedEvent(
                attachment_id=AttachmentId(7),
                plant_id=PlantId(1),
                blob_hashes=(),
                blob_deleted=True,
                occurred_at=world.clock.now(),
            )
        )
        return Resolved(data=_Probe(), plant_id=PlantId(1), attachments=(AttachmentId(7),))

    def draw(kind: Any, res: Any, lang: Language = Language.en) -> bytes:
        return b"\x89PNG-probe"

    svc._resolver.plant_card = resolving
    svc._draw = draw
    result = await svc.plant_card(PlantId(1))
    assert not any(7 in e.attachment_ids for e in await svc._store.all())
    assert not result.path.exists()


def test_long_estimated_species_keeps_its_label() -> None:
    name = "Sansevieria trifasciata 'Laurentii' variegated cultivar"
    spec = card.build_plant_card(
        f.card(species=SpeciesLabel(name=name, state="estimate")), Language.en
    )
    shown = [t.text for t in spec.texts if t.role == "species"]
    assert shown and shown[0].endswith("(estimate)") and "…" in shown[0], shown

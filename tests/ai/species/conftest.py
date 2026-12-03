"""Fixtures of the T21 tests: species knowledge and the identifier on a migrated SQLite database, the
shared fake Claude client behind the real gateway, and real (Pillow) photos from the services fake."""

from __future__ import annotations

import io
from collections.abc import Callable
from typing import Any

import pytest
from PIL import Image

from plantnurse.ai.analyses import Analyses
from plantnurse.ai.gateway import Gateway
from plantnurse.ai.identify import Identifier
from plantnurse.ai.species import SqlSpeciesKnowledge
from plantnurse.clock import ManualClock
from plantnurse.container import Database
from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import PhotoSize, PhotoSource
from plantnurse.domain.ids import AttachmentId
from plantnurse.domain.services import StoredImage
from plantnurse.events import Event
from plantnurse.events import emit as emit_event
from tests.fakes.plugin_core import FakeWorld
from tests.fakes.services import FakePhotos


def jpeg(color: tuple[int, int, int], size: tuple[int, int] = (2000, 1200)) -> bytes:
    """A solid picture, larger than 1568 px so the stored 1568 copy differs from the original."""
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format="JPEG", quality=90)
    return out.getvalue()


class Album:
    """Intake photos (not linked to a plant) in the services fake, and their stored copies."""

    def __init__(self, photos: FakePhotos, uploader: Actor) -> None:
        self.photos = photos
        self.uploader = uploader
        self._n = 0

    async def add(self, color: tuple[int, int, int] = (20, 120, 40)) -> AttachmentId:
        self._n += 1
        attachment = await self.photos.add(
            self.uploader,
            None,
            jpeg(color),
            source=PhotoSource.identification,
            operation_id=f"op-{self._n}",
        )
        return attachment.id

    async def stored(self, attachment_id: AttachmentId) -> StoredImage:
        return await self.photos.stored(attachment_id, PhotoSize.px1568)


@pytest.fixture
async def album(fake_services: FakeWorld) -> Album:
    return Album(fake_services.services.photos, await fake_services.admin())


class Emitted:
    """Every event the species code wrote, as (type, payload) (the real outbox write still happens)."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def of(self, event_type: str) -> list[dict[str, Any]]:
        return [p for t, p in self.events if t == event_type]


@pytest.fixture
def emitted() -> Emitted:
    return Emitted()


@pytest.fixture
def species(
    db: Database, gateway: Gateway, manual_clock: ManualClock, emitted: Emitted
) -> SqlSpeciesKnowledge:
    async def record(session: Any, event: Event) -> int:
        payload = event.model_dump(mode="json", exclude={"event_id", "occurred_at"})
        emitted.events.append((event.event_type, payload))
        return await emit_event(session, event)

    return SqlSpeciesKnowledge(db=db, gateway=gateway, clock=manual_clock, emit=record)


@pytest.fixture
def analyses(db: Database, manual_clock: ManualClock) -> Analyses:
    return Analyses(db, manual_clock)


@pytest.fixture
def make_identifier(
    gateway: Gateway, analyses: Analyses, species: SqlSpeciesKnowledge, album: Album
) -> Callable[..., Identifier]:
    def build(**changes: Any) -> Identifier:
        options: dict[str, Any] = {
            "gateway": gateway,
            "analyses": analyses,
            "species": species,
            "photos": lambda: album.photos,
        }
        return Identifier(**{**options, **changes})

    return build


@pytest.fixture
def identifier(make_identifier: Callable[..., Identifier]) -> Identifier:
    return make_identifier()

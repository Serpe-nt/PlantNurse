"""Stored photo copies for a route (ai-routes.md 3.7): the exact bytes of `Photos.stored`, never re-encoded.

T21, T25, T31 and T36 fetch their images here. The size is the route's `image_cap`; `hashes` are the
`StoredImage.sha256` of the copies sent, in order, which is what the analyses cache keys on.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from plantnurse.ai.errors import LayoutError
from plantnurse.ai.layout import Image
from plantnurse.ai.routes import ROUTES
from plantnurse.domain.ai import RouteSpec
from plantnurse.domain.enums import Route
from plantnurse.domain.ids import AttachmentId
from plantnurse.domain.services import Photos, StoredImage


@dataclass(frozen=True)
class RouteImages:
    stored: tuple[StoredImage, ...]

    @property
    def images(self) -> tuple[Image, ...]:
        return tuple(Image(s.media_type, s.data) for s in self.stored)

    @property
    def hashes(self) -> tuple[str, ...]:
        return tuple(s.sha256 for s in self.stored)


async def fetch(
    photos: Photos,
    attachment_ids: Sequence[AttachmentId],
    route: Route,
    routes: Mapping[Route, RouteSpec] = ROUTES,
) -> RouteImages:
    """The stored copies of `attachment_ids` at the route's size, in the order given. NotFound comes from Photos."""
    size = routes[route].image_cap
    if size is None:
        raise LayoutError(f"route {route.value} takes no images")
    return RouteImages(tuple([await photos.stored(a, size) for a in attachment_ids]))

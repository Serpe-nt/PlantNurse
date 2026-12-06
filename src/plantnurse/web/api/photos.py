"""GET /api/photos/{id}/thumbnail and /1568 (web-api.md section 10.4).

Served with the Authorization header like every other route; the response never carries a URL."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from plantnurse.domain.enums import PhotoSize
from plantnurse.domain.ids import AttachmentId
from plantnurse.domain.services import Photos
from plantnurse.web.deps import current_actor, provide
from plantnurse.web.models import BoundedId

router = APIRouter(dependencies=[Depends(current_actor)])


async def _image(photos: Photos, attachment_id: int, size: PhotoSize) -> Response:
    image = await photos.stored(AttachmentId(attachment_id), size)
    return Response(
        content=image.data, media_type=image.media_type
    )  # no-store comes from the middleware


@router.get("/api/photos/{attachment_id}/thumbnail")
async def thumbnail(
    attachment_id: BoundedId, photos: Annotated[Photos, Depends(provide(Photos))]
) -> Response:
    return await _image(photos, attachment_id, PhotoSize.thumbnail)


@router.get("/api/photos/{attachment_id}/1568")
async def full(
    attachment_id: BoundedId, photos: Annotated[Photos, Depends(provide(Photos))]
) -> Response:
    return await _image(photos, attachment_id, PhotoSize.px1568)

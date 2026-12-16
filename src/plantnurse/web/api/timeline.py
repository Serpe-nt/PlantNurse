"""GET /api/plants/{plant_id}/timeline (web-api.md section 10.15)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from plantnurse.domain.enums import PhotoSource, PlantStatus, StatusSource, ViewType
from plantnurse.domain.ids import AttachmentId, PlantId
from plantnurse.domain.services import Care, Health, Photos
from plantnurse.web.constants import TIMELINE_LIMIT
from plantnurse.web.deps import provide
from plantnurse.web.models import BoundedId, MemberRef
from plantnurse.web.screen_models import CareEntryOut, Composer, composer

router = APIRouter()

# Ties on the same instant: a status change, then the care it led to, then the photo.
TYPE_ORDER = {"status": 0, "care": 1, "photo": 2}


class TimelinePhoto(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["photo"]
    happened_at: datetime  # attached_at
    attachment_id: AttachmentId
    source: PhotoSource
    view_type: ViewType
    uploader: MemberRef


class TimelineStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["status"]
    happened_at: datetime
    old_status: PlantStatus | None
    new_status: PlantStatus
    source: StatusSource | None
    reason: str | None
    member: MemberRef | None  # null for the system


class TimelineCare(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["care"]
    happened_at: datetime
    entry: CareEntryOut


class TimelineOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    items: tuple[TimelinePhoto | TimelineStatus | TimelineCare, ...]  # oldest first
    truncated: bool


@router.get("/api/plants/{plant_id}/timeline")
async def timeline(
    plant_id: BoundedId,
    c: Annotated[Composer, Depends(composer)],
    photos: Annotated[Photos, Depends(provide(Photos))],
    health: Annotated[Health, Depends(provide(Health))],
    care: Annotated[Care, Depends(provide(Care))],
) -> TimelineOut:
    pid = PlantId(plant_id)
    await c.plant(pid)  # an unknown plant is 404
    # One more than the limit from each source: enough to know whether anything was cut.
    keyed: list[tuple[datetime, int, int, TimelinePhoto | TimelineStatus | TimelineCare]] = []
    for photo in await photos.attachments(pid, limit=TIMELINE_LIMIT + 1):
        keyed.append(
            (
                photo.attached_at,
                TYPE_ORDER["photo"],
                photo.id,
                TimelinePhoto(
                    type="photo",
                    happened_at=photo.attached_at,
                    attachment_id=photo.id,
                    source=photo.source,
                    view_type=photo.view_type,
                    uploader=await c.member(photo.uploader_id),
                ),
            )
        )
    changes = [x for x in await health.status_history(pid) if x.new_status is not None]
    # Stands in for "not machine-written English": an admin's reason is typed text and stays as typed.
    machine = [x for x in changes if x.source is not StatusSource.admin and x.reason]
    worded = dict(
        zip((x.id for x in machine), await c.show([x.reason or "" for x in machine]), strict=True)
    )
    for change in changes:
        assert change.new_status is not None
        keyed.append(
            (
                change.happened_at,
                TYPE_ORDER["status"],
                change.id,
                TimelineStatus(
                    type="status",
                    happened_at=change.happened_at,
                    old_status=change.old_status,
                    new_status=change.new_status,
                    source=change.source,
                    reason=worded.get(change.id, change.reason),
                    member=await c.member(change.member_id) if change.member_id else None,
                ),
            )
        )
    for entry in await care.entries(pid, limit=TIMELINE_LIMIT + 1):
        keyed.append(
            (
                entry.happened_at,
                TYPE_ORDER["care"],
                entry.id,
                TimelineCare(
                    type="care", happened_at=entry.happened_at, entry=await c.care_entry(entry)
                ),
            )
        )
    keyed.sort(key=lambda row: row[:3])
    kept = keyed[-TIMELINE_LIMIT:]
    return TimelineOut(
        plant_id=pid, items=tuple(row[3] for row in kept), truncated=len(keyed) > TIMELINE_LIMIT
    )

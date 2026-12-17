"""Photos: intake, one stored original per hash, regenerable copies, attachments, deletion."""

from __future__ import annotations

import asyncio
import hashlib
import os
import secrets
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.config import DEFAULTS
from plantnurse.db.models.services import PhotoAttachmentRow, PhotoBlobRow, PlantRow
from plantnurse.domain import events as ev
from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import PhotoSize, PhotoSource, ViewType
from plantnurse.domain.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from plantnurse.domain.ids import AttachmentId, MemberId, OperationId, PlantId
from plantnurse.domain.services import Attachment, StoredImage, StoreReport
from plantnurse.services.common.blobs import (
    copy_hashes,
    derived_path,
    original_path,
    release_if_unused,
)
from plantnurse.services.common.constants import DERIVED_EDGE_PX, PHOTO_FILE_MODE
from plantnurse.services.common.permissions import (
    may_delete_photo,
    may_link_photo,
    require_member,
    require_system,
)
from plantnurse.services.common.uow import Tx, UnitOfWork
from plantnurse.services.photos import images

_DERIVED_COLUMN = {
    PhotoSize.px2576: "hash_2576",
    PhotoSize.px1568: "hash_1568",
    PhotoSize.thumbnail: "hash_thumbnail",
}


def _write_atomic(path: Path, data: bytes) -> None:
    """Write through a temporary name and rename, so a reader never sees half a file."""
    if path.exists() and path.stat().st_size == len(data):
        return  # content-addressed: the same name holds the same bytes
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, PHOTO_FILE_MODE)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _attachment_of(row: PhotoAttachmentRow, blob_hash: str) -> Attachment:
    return Attachment(
        id=AttachmentId(row.id),
        plant_id=None if row.plant_id is None else PlantId(row.plant_id),
        blob_hash=blob_hash,
        attached_at=row.attached_at,
        source=row.source,
        album_id=row.album_id,
        view_type=row.view_type,
        uploader_id=MemberId(row.uploader_id),
    )


class PhotosService:
    def __init__(self, uow: UnitOfWork, photos_dir: Path) -> None:
        self._uow = uow
        self._dir = photos_dir

    # -- reads -----------------------------------------------------------------------------------

    @staticmethod
    async def _get(
        session: AsyncSession, attachment_id: int
    ) -> tuple[PhotoAttachmentRow, PhotoBlobRow]:
        row = await session.get(PhotoAttachmentRow, attachment_id)
        blob = None if row is None else await session.get(PhotoBlobRow, row.blob_id)
        if row is None or blob is None:
            raise NotFound("attachment", attachment_id)
        return row, blob

    async def attachment(self, attachment_id: AttachmentId) -> Attachment:
        async with self._uow.session() as session:
            row, blob = await self._get(session, attachment_id)
        return _attachment_of(row, blob.hash)

    async def attachments(
        self, plant_id: PlantId, *, limit: int = 50, before: datetime | None = None
    ) -> tuple[Attachment, ...]:
        """The plant's linked attachments, newest first."""
        stmt = (
            select(PhotoAttachmentRow, PhotoBlobRow.hash)
            .join(PhotoBlobRow, PhotoBlobRow.id == PhotoAttachmentRow.blob_id)
            .where(PhotoAttachmentRow.plant_id == plant_id)
            .order_by(PhotoAttachmentRow.attached_at.desc(), PhotoAttachmentRow.id.desc())
            .limit(max(limit, 0))
        )
        if before is not None:
            stmt = stmt.where(PhotoAttachmentRow.attached_at < before)
        async with self._uow.session() as session:
            rows = (await session.execute(stmt)).all()
        return tuple(_attachment_of(r, h) for r, h in rows)

    async def can_delete(self, actor: Actor, attachment_id: AttachmentId) -> bool:
        async with self._uow.session() as session:
            row, _ = await self._get(session, attachment_id)
        return may_delete_photo(
            actor, MemberId(row.uploader_id), row.attached_at, self._uow.clock.now()
        )

    # -- add and link ----------------------------------------------------------------------------

    async def add(
        self,
        actor: Actor,
        plant_id: PlantId | None,
        data: bytes,
        *,
        source: PhotoSource,
        operation_id: OperationId,
        album_id: str | None = None,
        view_type: ViewType = ViewType.unknown,
    ) -> Attachment:
        require_member(actor, "add_photo")
        assert actor.member_id is not None
        replay = await self._by_operation(operation_id)
        if replay is not None:
            return replay
        if plant_id is not None:
            async with self._uow.session() as session:
                if await session.get(PlantRow, plant_id) is None:
                    raise NotFound("plant", plant_id)
        try:
            original = await asyncio.to_thread(images.clean_original, data)
        except images.NotAnImage:
            raise ValidationFailed("data", "not_an_image") from None
        digest = hashlib.sha256(original.data).hexdigest()
        # The file is written before the row commits: a crash leaves an unreferenced file, never a
        # row without its file.
        path = original_path(self._dir, digest, original.media_type)
        await asyncio.to_thread(_write_atomic, path, original.data)
        async with self._uow.transaction() as tx:
            again = await self._by_operation_in(tx, operation_id)
            if again is not None:
                tx.no_event()
                return again
            if plant_id is not None and await tx.session.get(PlantRow, plant_id) is None:
                raise NotFound("plant", plant_id)
            blob = (
                await tx.session.execute(select(PhotoBlobRow).where(PhotoBlobRow.hash == digest))
            ).scalar_one_or_none()
            if blob is None:
                blob = PhotoBlobRow(
                    hash=digest,
                    media_type=original.media_type,
                    width=original.width,
                    height=original.height,
                    byte_size=len(original.data),
                    created_at=tx.now,
                )
                tx.session.add(blob)
                await tx.session.flush()
            # A delete of the same bytes may have removed the file since the write above.
            _write_atomic(path, original.data)
            row = PhotoAttachmentRow(
                plant_id=plant_id,
                blob_id=blob.id,
                attached_at=tx.now,
                source=source,
                album_id=album_id,
                view_type=view_type,
                operation_id=operation_id,
                uploader_id=actor.member_id,
            )
            tx.session.add(row)
            await tx.session.flush()
            await tx.emit(
                ev.PhotoAddedEvent,
                attachment_id=row.id,
                plant_id=plant_id,
                source=source,
                uploader_id=actor.member_id,
            )
            return _attachment_of(row, digest)

    async def _by_operation(self, operation_id: str) -> Attachment | None:
        async with self._uow.session() as session:
            return await self._lookup_operation(session, operation_id)

    async def _by_operation_in(self, tx: Tx, operation_id: str) -> Attachment | None:
        return await self._lookup_operation(tx.session, operation_id)

    @staticmethod
    async def _lookup_operation(session: AsyncSession, operation_id: str) -> Attachment | None:
        stmt = (
            select(PhotoAttachmentRow, PhotoBlobRow.hash)
            .join(PhotoBlobRow, PhotoBlobRow.id == PhotoAttachmentRow.blob_id)
            .where(PhotoAttachmentRow.operation_id == operation_id)
        )
        found = (await session.execute(stmt)).first()
        return None if found is None else _attachment_of(found[0], found[1])

    async def link(
        self, actor: Actor, attachment_ids: tuple[AttachmentId, ...], plant_id: PlantId
    ) -> tuple[Attachment, ...]:
        require_member(actor, "link_photo")
        async with self._uow.transaction() as tx:
            if await tx.session.get(PlantRow, plant_id) is None:
                raise NotFound("plant", plant_id)
            pairs = [await self._get(tx.session, a) for a in attachment_ids]
            for row, _ in pairs:
                if not may_link_photo(actor, MemberId(row.uploader_id)):
                    raise PermissionDenied("link_photo", actor.kind)
            for row, blob in pairs:
                if row.plant_id is not None and row.plant_id != plant_id:
                    raise Conflict("linked", current=_attachment_of(row, blob.hash))
            linked = []
            for row, _ in pairs:
                if row.plant_id is None:
                    row.plant_id = plant_id
                    linked.append(AttachmentId(row.id))
            await tx.session.flush()
            if linked:
                await tx.emit(ev.PhotoLinkedEvent, attachment_ids=tuple(linked), plant_id=plant_id)
            else:
                tx.no_event()
            return tuple(_attachment_of(r, b.hash) for r, b in pairs)

    async def set_view_type(
        self, actor: Actor, attachment_id: AttachmentId, view_type: ViewType
    ) -> Attachment:
        require_system(actor, "set_view_type")
        async with self._uow.transaction() as tx:
            tx.no_event()  # exempt: services.md rule 2
            row, blob = await self._get(tx.session, attachment_id)
            row.view_type = view_type
            await tx.session.flush()
            return _attachment_of(row, blob.hash)

    # -- stored copies ---------------------------------------------------------------------------

    async def stored(self, attachment_id: AttachmentId, size: PhotoSize) -> StoredImage:
        """The exact stored bytes of one copy. A missing derived copy is regenerated from the
        original and saved first; a missing original is NotFound, never invented."""
        async with self._uow.session() as session:
            _, blob = await self._get(session, attachment_id)
        media_type = blob.media_type
        if size is PhotoSize.original:
            data = await asyncio.to_thread(_read, original_path(self._dir, blob.hash, media_type))
            if data is None:
                raise NotFound("photo_file", blob.hash)
            width, height = blob.width, blob.height
        else:
            data, width, height = await self._derived(blob, size)
        return StoredImage(
            attachment_id=attachment_id,
            size=size,
            data=data,
            media_type=media_type,
            sha256=hashlib.sha256(data).hexdigest(),
            width=width,
            height=height,
        )

    async def _derived(self, blob: PhotoBlobRow, size: PhotoSize) -> tuple[bytes, int, int]:
        column = _DERIVED_COLUMN[size]
        known: str | None = getattr(blob, column)
        if known is not None:
            data = await asyncio.to_thread(_read, derived_path(self._dir, known, blob.media_type))
            if data is not None:
                width, height = await asyncio.to_thread(images.dimensions, data)
                return data, width, height
        original = await asyncio.to_thread(
            _read, original_path(self._dir, blob.hash, blob.media_type)
        )
        if original is None:
            raise NotFound("photo_file", blob.hash)
        made = await asyncio.to_thread(
            images.derive, original, blob.media_type, DERIVED_EDGE_PX[size]
        )
        digest = hashlib.sha256(made.data).hexdigest()
        copy = derived_path(self._dir, digest, blob.media_type)
        await asyncio.to_thread(_write_atomic, copy, made.data)
        async with self._uow.transaction() as tx:
            tx.no_event()  # exempt: regenerating a copy writes no event
            row = await tx.session.get(PhotoBlobRow, blob.id)
            if row is None:  # deleted meanwhile: its delete did not know this file
                copy.unlink(missing_ok=True)
                raise NotFound("photo_file", blob.hash)
            if known != digest:
                setattr(row, column, digest)
        return made.data, made.width, made.height

    async def verify_store(self) -> StoreReport:
        """Check every referenced original against its hash."""
        stmt = (
            select(PhotoBlobRow)
            .join(PhotoAttachmentRow, PhotoAttachmentRow.blob_id == PhotoBlobRow.id)
            .distinct()
            .order_by(PhotoBlobRow.id)
        )
        async with self._uow.session() as session:
            blobs = (await session.execute(stmt)).scalars().all()
        missing: list[str] = []
        mismatched: list[str] = []
        for blob in blobs:
            data = await asyncio.to_thread(
                _read, original_path(self._dir, blob.hash, blob.media_type)
            )
            if data is None:
                missing.append(blob.hash)
            elif hashlib.sha256(data).hexdigest() != blob.hash:
                mismatched.append(blob.hash)
        return StoreReport(
            referenced=len(blobs),
            missing=tuple(sorted(missing)),
            mismatched=tuple(sorted(mismatched)),
        )

    # -- delete and clean-up ---------------------------------------------------------------------

    async def delete(self, actor: Actor, attachment_id: AttachmentId) -> None:
        async with self._uow.transaction() as tx:
            row, blob = await self._get(tx.session, attachment_id)
            if not may_delete_photo(actor, MemberId(row.uploader_id), row.attached_at, tx.now):
                raise PermissionDenied("delete_photo", actor.kind)
            await self._remove(tx, row, blob)

    async def _remove(self, tx: Tx, row: PhotoAttachmentRow, blob: PhotoBlobRow) -> None:
        """Remove one attachment; the blob and its copies go when nothing else uses them."""
        hashes = copy_hashes(blob)
        attachment_id, plant_id = row.id, row.plant_id
        await tx.session.delete(row)
        await tx.session.flush()
        released = await release_if_unused(tx, self._dir, blob.id)
        await tx.emit(
            ev.PhotoDeletedEvent,
            attachment_id=attachment_id,
            plant_id=plant_id,
            blob_hashes=hashes,
            blob_deleted=released is not None,
        )

    async def cleanup_unlinked(self) -> tuple[AttachmentId, ...]:
        """The services.photo_cleanup job: remove every unlinked attachment older than the TTL
        exactly as delete does, one transaction and one event each. Safe to run twice."""
        cutoff = self._uow.clock.now() - DEFAULTS.unlinked_photo_ttl
        stmt = (
            select(PhotoAttachmentRow.id)
            .where(PhotoAttachmentRow.plant_id.is_(None), PhotoAttachmentRow.attached_at < cutoff)
            .order_by(PhotoAttachmentRow.id)
        )
        async with self._uow.session() as session:
            ids: Sequence[int] = (await session.execute(stmt)).scalars().all()
        removed: list[AttachmentId] = []
        for attachment_id in ids:
            async with self._uow.transaction() as tx:
                row = await tx.session.get(PhotoAttachmentRow, attachment_id)
                blob = None if row is None else await tx.session.get(PhotoBlobRow, row.blob_id)
                if row is None or blob is None or row.plant_id is not None:
                    tx.no_event()  # linked or removed meanwhile
                    continue
                await self._remove(tx, row, blob)
                removed.append(AttachmentId(attachment_id))
        return tuple(removed)

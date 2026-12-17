"""Photo files and the release of a blob nobody uses any more (shared by Photos and plant purge).

Originals live at DATA_DIR/photos/<first two hex>/<hash>.<ext>, derived copies at
DATA_DIR/photos/derived/<first two hex>/<hash>.<ext>, each named by its own hash (services.md Photos
rule 5). Files are deleted only after the transaction that dropped the row has committed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import func, select

from plantnurse.db.models.services import PhotoAttachmentRow, PhotoBlobRow
from plantnurse.services.common.constants import PHOTO_DERIVED_DIR
from plantnurse.services.common.uow import Tx

logger = logging.getLogger(__name__)

EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png"}


def original_path(photos_dir: Path, digest: str, media_type: str) -> Path:
    return photos_dir / digest[:2] / f"{digest}.{EXTENSIONS[media_type]}"


def derived_path(photos_dir: Path, digest: str, media_type: str) -> Path:
    return photos_dir / PHOTO_DERIVED_DIR / digest[:2] / f"{digest}.{EXTENSIONS[media_type]}"


def copy_hashes(blob: PhotoBlobRow) -> tuple[str, ...]:
    """The original's hash and the hash of every derived copy made so far; sorted, no repeats."""
    hashes = {blob.hash}
    hashes.update(h for h in (blob.hash_2576, blob.hash_1568, blob.hash_thumbnail) if h)
    return tuple(sorted(hashes))


def blob_files(photos_dir: Path, blob: PhotoBlobRow) -> tuple[Path, ...]:
    paths = [original_path(photos_dir, blob.hash, blob.media_type)]
    paths.extend(
        derived_path(photos_dir, h, blob.media_type)
        for h in (blob.hash_2576, blob.hash_1568, blob.hash_thumbnail)
        if h
    )
    return tuple(dict.fromkeys(paths))


@dataclass(frozen=True)
class ReleasedBlob:
    hashes: tuple[str, ...]  # every copy hash of the deleted blob


def _unlink_all(paths: tuple[Path, ...]) -> None:
    first: OSError | None = None
    for path in paths:  # one stuck file must not keep the other copies on disk
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("photo file not removed", extra={"error_type": type(exc).__name__})
            first = first or exc
    if first is not None:
        raise first


async def release_if_unused(tx: Tx, photos_dir: Path, blob_id: int) -> ReleasedBlob | None:
    """Delete the blob row (and, after commit, its files) when no attachment uses it any more."""
    used = await tx.session.scalar(
        select(func.count())
        .select_from(PhotoAttachmentRow)
        .where(PhotoAttachmentRow.blob_id == blob_id)
    )
    if used:
        return None
    blob = await tx.session.get(PhotoBlobRow, blob_id)
    if blob is None:
        return None
    released = ReleasedBlob(hashes=copy_hashes(blob))
    paths = blob_files(photos_dir, blob)
    await tx.session.delete(blob)
    await tx.session.flush()
    tx.run_after_commit(lambda: _unlink_all(paths))
    return released

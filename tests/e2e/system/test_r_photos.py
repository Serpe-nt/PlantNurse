"""Scenario R (T9, T20): photos, through the real services, the AI gateway and the bot.

One photograph (3200 x 2400, EXIF GPS) goes to two plants and is stored once; a retry with the same operation
ID adds nothing; a photo sent as a file comes out of the bot without its GPS; the diagnose request carries the
2576 px copy and the identify request the 1568 px copy, each byte for byte. The uploader can delete for 24
hours; deleting the last attachment of an image removes the image and the analyses built on it; an admin purge
removes a plant and everything attached.
"""

from __future__ import annotations

import hashlib
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from plantnurse.db.models.ai import AnalysisRow
from plantnurse.db.models.services import (
    CareEventRow,
    DiagnosisRow,
    PhotoAttachmentRow,
    PhotoBlobRow,
    PlantRow,
)
from plantnurse.domain.ai import DiagnosisRequest, DiagnosisResult, PlantIntelligence
from plantnurse.domain.enums import CareKind, PhotoSize, PhotoSource
from plantnurse.domain.errors import PermissionDenied
from plantnurse.domain.ids import OperationId, PlantId
from plantnurse.domain.services import CareInput
from tests.e2e.harness import Harness
from tests.e2e.system.helpers_2 import (
    HarnessFactory,
    big_jpeg,
    has_gps,
    long_edge,
    request_images,
    script_species,
    traffic_hash,
)
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import diagnose_output, identify_output


def files_of(h: Harness, blob_hash: str) -> list[Path]:
    """Every file of the photo store named by a hash (the original and the derived copies)."""
    return sorted((h.data_dir / "photos").rglob(f"{blob_hash}.*"))


async def blob_count(h: Harness) -> int:
    return len(await h.query(select(PhotoBlobRow)))


async def test_photos(e2e_factory: HarnessFactory) -> None:
    async with e2e_factory(load=False) as h:
        script_species(h)
        h.ai.script("identify", ok(identify_output(0.9)), repeat=True)
        h.ai.script("diagnose", ok(diagnose_output()), repeat=True)
        ids = await h.load_household(only=["monstera", "fern"])
        monstera, fern = PlantId(ids["monstera"]), PlantId(ids["fern"])
        photos, intelligence = h.services.photos, h.container.get(PlantIntelligence)
        alex, anna = await h.actor_of(h.alex), await h.actor_of(h.anna)
        original = big_jpeg()
        assert has_gps(original) and long_edge(original) == 3200

        # 1. One image on two plants: two attachments, one stored image
        one = await photos.add(
            alex, monstera, original, source=PhotoSource.timeline, operation_id=OperationId("r:one")
        )
        two = await photos.add(
            alex, fern, original, source=PhotoSource.timeline, operation_id=OperationId("r:two")
        )
        assert one.id != two.id and one.blob_hash == two.blob_hash
        assert [a.id for a in await photos.attachments(monstera)] == [one.id]
        assert [a.id for a in await photos.attachments(fern)] == [two.id]  # on both timelines
        assert await blob_count(h) == 1
        stored_hash = one.blob_hash
        assert (
            len([p for p in files_of(h, stored_hash) if "derived" not in p.parts]) == 1
        )  # one file

        # 2. The same upload retried with its operation ID adds nothing
        again = await photos.add(
            alex, monstera, original, source=PhotoSource.timeline, operation_id=OperationId("r:one")
        )
        assert again == one
        assert len(await h.query(select(PhotoAttachmentRow))) == 2 and await blob_count(h) == 1

        # 3. Metadata is stripped; the original and the 1568 and 2576 px copies exist
        sizes = {s: await photos.stored(one.id, s) for s in PhotoSize}
        for size, image in sizes.items():
            assert not has_gps(image.data), size  # no GPS anywhere
            assert hashlib.sha256(image.data).hexdigest() == image.sha256
        assert sizes[PhotoSize.original].sha256 == stored_hash
        assert long_edge(sizes[PhotoSize.original].data) == 3200
        assert long_edge(sizes[PhotoSize.px2576].data) == 2576
        assert long_edge(sizes[PhotoSize.px1568].data) == 1568
        assert long_edge(sizes[PhotoSize.thumbnail].data) <= 320
        (blob,) = await h.query(select(PhotoBlobRow))
        for derived in (blob.hash_2576, blob.hash_1568, blob.hash_thumbnail):
            assert derived is not None and files_of(h, derived), (
                derived
            )  # on disk, named by their own hash
        assert files_of(h, stored_hash)

        # 4. identify carries the 1568 px copy and diagnose the 2576 px copy, byte for byte
        await intelligence.identify((one.id,), alex)
        (identify,) = [r for r in h.claude.requests if r.route == "identify"]
        assert request_images(identify.body) == [sizes[PhotoSize.px1568].data]
        result = await intelligence.diagnose(
            DiagnosisRequest(plant_id=monstera, attachment_ids=(one.id,)), alex
        )
        assert isinstance(result, DiagnosisResult)
        (diagnose,) = [r for r in h.claude.requests if r.route == "diagnose"]
        assert request_images(diagnose.body) == [sizes[PhotoSize.px2576].data]
        assert sizes[PhotoSize.px2576].data != sizes[PhotoSize.px1568].data

        # 5. A photo sent as a file: the bot stores it without its GPS
        before = {a.id for a in await h.query(select(PhotoAttachmentRow))}
        update = h.session.document_photo(h.alex.telegram_id, caption=None)
        assert update.message is not None and update.message.document is not None
        await h.settle()
        sent = [a for a in await h.query(select(PhotoAttachmentRow)) if a.id not in before]
        assert (
            len(sent) == 1 and sent[0].plant_id is None
        )  # an intake upload, linked to nothing yet
        file_copy = await photos.stored(sent[0].id, PhotoSize.original)
        assert not has_gps(file_copy.data)
        file_id = update.message.document.file_id
        raw = h.session.file_bytes(file_id)
        assert raw is not None and has_gps(raw) and raw != file_copy.data

        # 6. The uploader deletes within 24 hours, and is refused after
        extra = big_jpeg(1800, 1200, gps=False, seed=1)
        mine = await photos.add(
            anna, fern, extra, source=PhotoSource.diagnosis, operation_id=OperationId("r:anna")
        )
        diag = await intelligence.diagnose(
            DiagnosisRequest(plant_id=fern, attachment_ids=(mine.id,)), anna
        )
        assert isinstance(diag, DiagnosisResult)
        extra_hash = mine.blob_hash
        built = [a for a in await h.query(select(AnalysisRow)) if extra_hash in str(a.image_hashes)]
        assert len(built) == 1  # an analysis is built on this photograph
        assert await blob_count(h) == 3  # the shared image, the file from the bot and this one
        h.clock.advance(timedelta(hours=1))
        assert await photos.can_delete(anna, mine.id)
        assert not await photos.can_delete(await h.actor_of(h.anna), one.id)  # not hers
        await photos.delete(anna, mine.id)
        await h.settle()  # the photo_deleted event reaches its subscribers
        assert [a.id for a in await photos.attachments(fern)] == [two.id]
        assert await blob_count(h) == 2  # her image went with its last attachment
        assert files_of(h, extra_hash) == []
        assert [
            a for a in await h.query(select(AnalysisRow)) if extra_hash in str(a.image_hashes)
        ] == []
        late = await photos.add(
            anna,
            fern,
            big_jpeg(900, 600, gps=False, seed=2),
            source=PhotoSource.timeline,
            operation_id=OperationId("r:late"),
        )
        h.clock.advance(timedelta(hours=25))
        assert not await photos.can_delete(anna, late.id)
        with pytest.raises(PermissionDenied):
            await photos.delete(anna, late.id)
        assert late.id in {a.id for a in await photos.attachments(fern)}  # still there
        await photos.delete(alex, late.id)  # the admin can, at any time
        assert late.id not in {a.id for a in await photos.attachments(fern)}

        # 7. Deleting one of two attachments keeps the shared image; the admin's purge removes the rest
        await photos.delete(alex, one.id)
        assert await blob_count(h) == 2 and files_of(
            h, stored_hash
        )  # the fern's attachment still uses it
        await h.services.care.log_care(alex, fern, CareInput(kind=CareKind.water))
        shared = await intelligence.diagnose(
            DiagnosisRequest(plant_id=fern, attachment_ids=(two.id,)), alex
        )
        assert isinstance(shared, DiagnosisResult)
        assert await h.query(
            select(AnalysisRow).where(AnalysisRow.plant_id == fern)
        )  # built on the shared image
        await h.services.inventory.purge(alex, fern)
        await h.settle()
        assert await h.query(select(PlantRow).where(PlantRow.id == fern)) == []
        assert (
            await h.query(select(PhotoAttachmentRow).where(PhotoAttachmentRow.plant_id == fern))
            == []
        )
        assert await h.query(select(CareEventRow).where(CareEventRow.plant_id == fern)) == []
        assert await h.query(select(DiagnosisRow).where(DiagnosisRow.plant_id == fern)) == []
        assert await h.query(select(AnalysisRow).where(AnalysisRow.plant_id == fern)) == []
        assert files_of(h, stored_hash) == []  # no attachment uses it any more
        assert await blob_count(h) == 1  # only the file the bot received is left (an intake upload)
        assert [p.id for p in await h.query(select(PlantRow))] == [
            monstera
        ]  # the monstera is untouched
        h.assert_logs_clean_of_members()
        print("TRAFFIC R", traffic_hash(h))

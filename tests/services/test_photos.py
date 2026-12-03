"""Photos: intake, stored copies, attachments, deletion, clean-up (services.md Photos)."""

from __future__ import annotations

import hashlib
import io
import os
import stat
from datetime import timedelta

import pytest
from PIL import Image
from sqlalchemy import func, select

from plantnurse.db.models.services import PhotoBlobRow
from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import PhotoSize, PhotoSource
from plantnurse.domain.errors import NotFound, PermissionDenied
from plantnurse.domain.ids import AttachmentId, PlantId
from plantnurse.domain.services import Attachment
from plantnurse.services.common.blobs import derived_path, original_path
from tests.contracts.services import png
from tests.services.conftest import World
from tests.services.helpers import jpeg, second_helper

HOUR = timedelta(hours=1)
MIN = timedelta(minutes=1)
SOURCE = PhotoSource.timeline


def with_metadata() -> bytes:
    """A 60x40 JPEG with GPS and a camera name in its EXIF, orientation 6 (rotate 90 clockwise),
    a comment, and a red block at the bottom left."""
    img = Image.new("RGB", (60, 40), (255, 255, 255))
    img.paste((255, 0, 0), (0, 30, 10, 40))
    exif = Image.Exif()
    exif[0x0112] = 6
    exif[0x010F] = "SecretCam"
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2], gps[3], gps[4] = "N", (52.0, 31.0, 12.0), "E", (13.0, 24.0, 18.0)
    out = io.BytesIO()
    img.save(out, "JPEG", exif=exif, comment=b"secret note", quality=95)
    return out.getvalue()


async def add(
    world: World, who: Actor, plant: str | None, data: bytes, op: str, **kw: object
) -> Attachment:
    plant_id = None if plant is None else PlantId(world.ids[plant])
    return await world.photos.add(who, plant_id, data, source=SOURCE, operation_id=op, **kw)  # type: ignore[arg-type]


async def blob_count(world: World) -> int:
    async with world.uow.session() as session:
        return int(await session.scalar(select(func.count()).select_from(PhotoBlobRow)) or 0)


async def test_intake_strips_all_metadata_and_applies_the_orientation(world: World) -> None:
    source = with_metadata()
    before = Image.open(io.BytesIO(source))
    assert before.getexif().get_ifd(0x8825) and before.info.get("comment")  # the input has them
    att = await add(world, world.admin, "monstera", source, "meta")
    stored = await world.photos.stored(att.id, PhotoSize.original)
    img = Image.open(io.BytesIO(stored.data))
    assert len(img.getexif()) == 0 and not img.getexif().get_ifd(0x8825)
    assert not {"exif", "comment", "xmp", "icc_profile"} & set(img.info)
    for needle in (b"Exif", b"SecretCam", b"secret note", b"adobe.com/xap"):
        assert needle not in stored.data
    assert img.size == (40, 60) == (stored.width, stored.height)  # upright pixels
    pixel = img.convert("RGB").getpixel((2, 2))
    assert isinstance(pixel, tuple)
    r, g, b = pixel
    assert r > 200 and g < 80 and b < 80  # the bottom-left block is now the top-left
    assert att.blob_hash == hashlib.sha256(stored.data).hexdigest() == stored.sha256


async def test_the_same_pixels_always_give_the_same_bytes(world: World) -> None:
    one = await add(world, world.admin, "monstera", jpeg((80, 60), (10, 120, 30)), "a")
    two = await add(world, world.admin, "aloe", jpeg((80, 60), (10, 120, 30)), "b")
    assert one.blob_hash == two.blob_hash and one.id != two.id
    assert await blob_count(world) == 1  # stored once per hash


async def test_one_image_on_two_plants_is_one_blob_and_two_attachments(world: World) -> None:
    first = await add(world, world.admin, "monstera", png(), "p1")
    second = await add(world, world.admin, "aloe", png(), "p2")
    assert first.blob_hash == second.blob_hash and first.id != second.id
    assert (first.plant_id, second.plant_id) == (world.ids["monstera"], world.ids["aloe"])
    assert await blob_count(world) == 1
    assert [a.id for a in await world.photos.attachments(PlantId(world.ids["aloe"]))] == [second.id]


async def test_the_same_operation_id_twice_is_one_attachment(world: World) -> None:
    first = await add(world, world.helper, "monstera", png(), "same")
    before = await world.outbox_count()
    again = await add(world, world.helper, "monstera", png(), "same")
    assert again == first and await world.outbox_count() == before
    assert len(await world.photos.attachments(PlantId(world.ids["monstera"]))) == 1
    assert len(await world.events("photo_added")) == 1


async def test_derived_copies_have_the_right_long_edges_and_are_never_upscaled(
    world: World,
) -> None:
    big = await add(world, world.admin, "monstera", jpeg((3000, 2000), (20, 90, 160)), "big")
    edges = {PhotoSize.px2576: 2576, PhotoSize.px1568: 1568, PhotoSize.thumbnail: 320}
    for size, edge in edges.items():
        copy = await world.photos.stored(big.id, size)
        assert max(copy.width, copy.height) == edge
        assert Image.open(io.BytesIO(copy.data)).size == (copy.width, copy.height)
    original = await world.photos.stored(big.id, PhotoSize.original)
    assert (original.width, original.height) == (3000, 2000)
    small = await add(world, world.admin, "aloe", png(), "small")
    for size in edges:
        copy = await world.photos.stored(small.id, size)
        assert (copy.width, copy.height) == (64, 48)  # never upscaled


async def test_a_deleted_derived_copy_is_regenerated_byte_for_byte(world: World) -> None:
    att = await add(world, world.admin, "monstera", jpeg((3000, 2000), (200, 30, 60)), "regen")
    first = await world.photos.stored(att.id, PhotoSize.px1568)
    path = derived_path(world.settings.photos_dir, first.sha256, "image/jpeg")
    assert path.read_bytes() == first.data  # each copy is named by its own hash
    path.unlink()
    again = await world.photos.stored(att.id, PhotoSize.px1568)
    assert again.data == first.data and again.sha256 == first.sha256
    assert path.read_bytes() == first.data  # saved again


async def test_the_stored_copy_is_the_exact_file_never_re_encoded(world: World) -> None:
    att = await add(world, world.admin, "monstera", with_metadata(), "exact")
    stored = await world.photos.stored(att.id, PhotoSize.original)
    path = original_path(world.settings.photos_dir, att.blob_hash, "image/jpeg")
    assert path.read_bytes() == stored.data
    assert (await world.photos.stored(att.id, PhotoSize.original)).data == stored.data
    assert stored.media_type == "image/jpeg"


async def test_a_missing_original_is_reported_never_invented(world: World) -> None:
    att = await add(world, world.admin, "monstera", png(), "gone")
    original_path(world.settings.photos_dir, att.blob_hash, "image/png").unlink()
    with pytest.raises(NotFound) as err:
        await world.photos.stored(att.id, PhotoSize.original)
    assert (err.value.entity, err.value.id) == ("photo_file", att.blob_hash)
    with pytest.raises(NotFound):
        await world.photos.stored(att.id, PhotoSize.thumbnail)
    report = await world.photos.verify_store()
    assert report.missing == (att.blob_hash,) and report.mismatched == ()


async def test_a_damaged_original_is_reported(world: World) -> None:
    att = await add(world, world.admin, "monstera", png(), "damaged")
    original_path(world.settings.photos_dir, att.blob_hash, "image/png").write_bytes(b"damaged")
    report = await world.photos.verify_store()
    assert report.mismatched == (att.blob_hash,) and report.referenced == 1


async def test_deleting_one_of_two_attachments_keeps_the_blob_and_the_last_removes_it(
    world: World,
) -> None:
    one = await add(world, world.admin, "monstera", jpeg((3000, 2000), (9, 9, 9)), "one")
    two = await add(world, world.admin, "aloe", jpeg((3000, 2000), (9, 9, 9)), "two")
    copy = await world.photos.stored(one.id, PhotoSize.px1568)
    thumb = await world.photos.stored(one.id, PhotoSize.thumbnail)
    photos = world.settings.photos_dir
    files = [
        original_path(photos, one.blob_hash, "image/jpeg"),
        derived_path(photos, copy.sha256, "image/jpeg"),
        derived_path(photos, thumb.sha256, "image/jpeg"),
    ]
    await world.photos.delete(world.admin, one.id)
    assert await blob_count(world) == 1 and all(f.exists() for f in files)
    (first_event,) = await world.events("photo_deleted")
    assert (first_event.attachment_id, first_event.blob_deleted) == (one.id, False)
    await world.photos.delete(world.admin, two.id)
    assert await blob_count(world) == 0 and not any(f.exists() for f in files)
    last = (await world.events("photo_deleted"))[-1]
    assert last.blob_deleted is True and last.plant_id == world.ids["aloe"]
    assert {one.blob_hash, copy.sha256, thumb.sha256} <= set(last.blob_hashes)
    with pytest.raises(NotFound):
        await world.photos.stored(two.id, PhotoSize.original)


async def test_a_helper_deletes_their_own_upload_for_a_day_and_nobody_elses(world: World) -> None:
    other = await second_helper(world)
    mine = await add(world, world.helper, "monstera", jpeg((50, 50), (1, 2, 3)), "mine")
    older = await add(world, world.helper, "monstera", jpeg((50, 50), (3, 2, 1)), "older")
    theirs = await add(world, other, "monstera", jpeg((50, 50), (7, 7, 7)), "theirs")
    world.clock.advance(23 * HOUR)
    assert await world.photos.can_delete(world.helper, mine.id)
    await world.photos.delete(world.helper, mine.id)
    with pytest.raises(PermissionDenied):
        await world.photos.delete(world.helper, theirs.id)
    world.clock.advance(2 * HOUR)  # 25 h after upload
    assert not await world.photos.can_delete(world.helper, older.id)
    with pytest.raises(PermissionDenied):
        await world.photos.delete(world.helper, older.id)
    await world.photos.delete(world.admin, older.id)  # the admin at any age
    await world.photos.delete(world.admin, theirs.id)


async def test_link_writes_one_event_for_what_it_linked(world: World) -> None:
    intake = await add(world, world.helper, None, png(), "intake")
    assert intake.plant_id is None
    plant = PlantId(world.ids["monstera"])
    (linked,) = await world.photos.link(world.helper, (AttachmentId(intake.id),), plant)
    assert linked.plant_id == plant
    (event,) = await world.events("photo_linked")
    assert event.attachment_ids == (intake.id,) and event.plant_id == plant
    before = await world.outbox_count()
    await world.photos.link(world.helper, (AttachmentId(intake.id),), plant)  # already linked
    assert await world.outbox_count() == before


async def test_cleanup_removes_old_unlinked_uploads_once(world: World) -> None:
    old = await add(world, world.helper, None, jpeg((50, 50), (1, 1, 1)), "old")
    linked = await add(world, world.helper, None, jpeg((50, 50), (3, 3, 3)), "linked")
    await world.photos.link(world.helper, (AttachmentId(linked.id),), PlantId(world.ids["aloe"]))
    world.clock.advance(timedelta(hours=47))
    kept = await add(world, world.helper, None, jpeg((50, 50), (4, 4, 4)), "fresh")
    world.clock.advance(timedelta(hours=2))  # old: 49 h, fresh: 2 h
    assert await world.photos.cleanup_unlinked() == (old.id,)
    assert await world.photos.cleanup_unlinked() == ()  # a second run changes nothing
    deleted = await world.events("photo_deleted")
    assert [(e.attachment_id, e.plant_id) for e in deleted] == [(old.id, None)]
    assert await world.photos.attachment(kept.id) == kept
    assert (await world.photos.attachment(linked.id)).plant_id == world.ids["aloe"]
    with pytest.raises(NotFound):
        await world.photos.attachment(old.id)


async def test_stored_files_are_mode_600_even_when_regenerated(world: World) -> None:
    old_umask = os.umask(0)  # a permissive umask: the mode must come from the open, not the shell
    try:
        att = await add(world, world.admin, "monstera", jpeg((3000, 2000), (40, 80, 120)), "mode")
        copy = await world.photos.stored(att.id, PhotoSize.px1568)
        photos = world.settings.photos_dir
        original = original_path(photos, att.blob_hash, "image/jpeg")
        derived = derived_path(photos, copy.sha256, "image/jpeg")
        derived.unlink()
        await world.photos.stored(att.id, PhotoSize.px1568)  # regenerated on read
    finally:
        os.umask(old_umask)
    for path in (original, derived):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600

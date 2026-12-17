"""QA8 regressions: blob clean-up, eligibility of removed members, intake pixel cap, photo races."""

from __future__ import annotations

import asyncio
import io
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from plantnurse.db.models.services import UserRow
from plantnurse.domain.enums import NudgeSwitch, PhotoSize, PhotoSource
from plantnurse.domain.errors import NotFound, ValidationFailed
from plantnurse.domain.ids import MemberId, PlantId
from plantnurse.services.common import blobs
from plantnurse.services.common.constants import MAX_IMAGE_PIXELS
from plantnurse.services.photos import images
from plantnurse.services.photos import service as photo_service
from tests.services.conftest import World
from tests.services.helpers import jpeg


def test_a_failed_unlink_does_not_stop_the_other_copies(tmp_path: Path) -> None:
    stuck = tmp_path / "aa" / "stuck.jpg"
    stuck.mkdir(parents=True)
    (stuck / "inside").write_bytes(b"x")
    copy = tmp_path / "derived" / "bb" / "copy.jpg"
    copy.parent.mkdir(parents=True)
    copy.write_bytes(b"private")
    with pytest.raises(OSError):
        blobs._unlink_all((stuck, copy))
    assert not copy.exists()


async def test_is_eligible_is_false_for_a_removed_member_with_the_switch_on(world: World) -> None:
    anna = MemberId(world.ids["anna"])
    assert await world.users.is_eligible(anna, NudgeSwitch.care_messages)
    async with world.uow.transaction() as tx:
        tx.no_event()
        row = await tx.session.get(UserRow, anna)
        assert row is not None
        row.removed_at = tx.now  # switches stay on
    for switch in NudgeSwitch:
        assert not await world.users.is_eligible(anna, switch)
    assert anna not in [m.id for m in await world.users.recipients(NudgeSwitch.care_messages)]


def test_clean_original_refuses_a_picture_over_the_pixel_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (300, 200), (1, 2, 3)).save(buf, format="PNG")
    assert images.clean_original(buf.getvalue()).width == 300
    monkeypatch.setattr(images, "MAX_IMAGE_PIXELS", 300 * 200 - 1)
    decoded: list[bool] = []
    monkeypatch.setattr(Image.Image, "load", lambda self, *a: decoded.append(True))
    with pytest.raises(images.NotAnImage):
        images.clean_original(buf.getvalue())
    assert decoded == []  # refused from the header, nothing decoded
    assert MAX_IMAGE_PIXELS == 40_000_000


async def test_add_refuses_an_oversized_picture(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(images, "MAX_IMAGE_PIXELS", 10)
    with pytest.raises(ValidationFailed):
        await world.photos.add(
            world.admin,
            PlantId(world.ids["monstera"]),
            jpeg((80, 60), (1, 2, 3)),
            source=PhotoSource.timeline,
            operation_id="big",
        )


async def test_a_copy_made_while_its_photo_is_deleted_is_removed(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (1200, 900), (10, 200, 30)).save(buf, format="PNG")
    one = await world.photos.add(
        world.admin,
        PlantId(world.ids["monstera"]),
        buf.getvalue(),
        source=PhotoSource.timeline,
        operation_id="d",
    )
    reached = threading.Event()
    real = images.derive

    def slow_derive(original: bytes, media_type: str, edge_px: int) -> images.Encoded:
        made = real(original, media_type, edge_px)
        reached.set()
        time.sleep(0.3)  # the photo is deleted meanwhile
        return made

    monkeypatch.setattr(images, "derive", slow_derive)
    task = asyncio.create_task(world.photos.stored(one.id, PhotoSize.px1568))
    await asyncio.to_thread(reached.wait, 5)
    await world.photos.delete(world.admin, one.id)
    with pytest.raises(NotFound):
        await task
    files = [p for p in world.settings.photos_dir.rglob("*") if p.is_file()]
    assert files == []


async def test_an_add_racing_a_delete_of_the_same_bytes_keeps_the_file(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = jpeg((80, 60), (9, 99, 9))
    first = await world.photos.add(
        world.admin, None, data, source=PhotoSource.timeline, operation_id="r1"
    )
    done = {"x": False}

    class Shim:
        @staticmethod
        async def to_thread(fn: Any, *args: Any, **kw: Any) -> Any:
            result = fn(*args, **kw)
            if fn is photo_service._write_atomic and not done["x"]:
                done["x"] = True  # the same photo is deleted right after the file was found
                await world.photos.delete(world.admin, first.id)
            return result

    monkeypatch.setattr(photo_service, "asyncio", Shim)
    second = await world.photos.add(
        world.admin, None, data, source=PhotoSource.timeline, operation_id="r2"
    )
    monkeypatch.undo()
    report = await world.photos.verify_store()
    assert report.missing == () and report.referenced == 1
    await world.photos.stored(second.id, PhotoSize.original)

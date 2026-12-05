"""A restore is usable, not just intact (PLAN.md section 16 item 4): the real photo service in a
throwaway DATA_DIR, the real backup and restore scripts, a backup taken while photos are being added,
then every referenced photo opens and matches its hash, the derived copies are absent, a timeline
renders and the derived copies come back. No network, no Docker."""

from __future__ import annotations

import asyncio
import hashlib
import io
import random
from datetime import timedelta
from pathlib import Path

import pytest
from PIL import Image
from scripts import backup as backup_script
from scripts import restore as restore_script

from plantnurse.app import build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.domain import services as S
from plantnurse.domain.actor import member_actor
from plantnurse.domain.enums import PhotoSize, PhotoSource
from plantnurse.domain.ids import PlantId
from plantnurse.domain.render import Render
from tests.fakes.household import CANONICAL_HOUSEHOLD, load_household

BEFORE_THE_BACKUPS = 3


def jpeg(seed: int) -> bytes:
    """A small, distinct, deterministic photo."""
    pixels = random.Random(seed).randbytes(320 * 240 * 3)
    buffer = io.BytesIO()
    Image.frombytes("RGB", (320, 240), pixels).save(buffer, "JPEG", quality=80)
    return buffer.getvalue()


def derived_files(data_dir: Path) -> list[Path]:
    return [p for p in (data_dir / "photos" / "derived").rglob("*") if p.is_file()]


async def test_a_restore_after_a_busy_backup_renders_a_timeline_and_regrows_derived_images(
    clock: ManualClock, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def settings_for(data_dir: Path) -> Settings:
        return Settings(
            _env_file=None,
            env="test",
            telegram_bot_token="123456:dummy",
            telegram_bot_username="test_plant_bot",
            admin_user_id=100001,
            anthropic_api_key="dummy",
            data_dir=data_dir,
            telegram_offline=True,
            default_time_zone="Europe/Berlin",
        )

    live = settings_for(tmp_path / "live")
    app = build_app(live, clock, None, None)
    await app.prepare()
    container = app.container
    users = container.get(S.Users)
    admin = await users.admin()
    actor = member_actor(admin.id, admin.role)
    bundle = S.ServicesBundle(
        users=users,
        household=container.get(S.Household),
        inventory=container.get(S.Inventory),
        care=container.get(S.Care),
        health=container.get(S.Health),
        notes=container.get(S.Notes),
        tasks=container.get(S.Tasks),
        photos=container.get(S.Photos),
        message_map=container.get(S.MessageMap),
    )
    key = CANONICAL_HOUSEHOLD.plants[0].key
    plant = PlantId((await load_household(bundle, actor, only=[key]))[key])
    photos = container.get(S.Photos)

    seeds = iter(range(10_000))
    for _ in range(BEFORE_THE_BACKUPS):
        n = next(seeds)
        await photos.add(
            actor, plant, jpeg(n), source=PhotoSource.timeline, operation_id=f"pre:{n}"
        )
    live_thumbnails: dict[str, str] = {}
    for att in await photos.attachments(plant):
        live_thumbnails[att.blob_hash] = (await photos.stored(att.id, PhotoSize.thumbnail)).sha256
        await photos.stored(att.id, PhotoSize.px1568)
    assert derived_files(live.data_dir)

    stop = asyncio.Event()
    added_during = 0

    async def adder() -> None:
        nonlocal added_during
        while not stop.is_set():
            n = next(seeds)
            await photos.add(
                actor, plant, jpeg(n), source=PhotoSource.timeline, operation_id=f"busy:{n}"
            )
            added_during += 1

    task = asyncio.create_task(adder())
    backups: list[Path] = []
    for _ in range(3):
        clock.advance(timedelta(minutes=1))  # backup names are per second
        before = set(live.backups_dir.glob("*")) if live.backups_dir.exists() else set()
        code = await asyncio.to_thread(backup_script.main, [], settings=live, clock=clock)
        assert code == 0
        (new,) = set(live.backups_dir.glob("*")) - before
        backups.append(new)
    stop.set()
    await task
    await container.bot.session.close()
    await container.db.close()
    assert added_during > 0, "the backups did not overlap with photos being added"

    for n, backup in enumerate(backups):
        target = tmp_path / f"restored-{n}"
        capsys.readouterr()
        assert (
            await asyncio.to_thread(restore_script.main, [str(backup), str(target)], settings=live)
            == 0
        )
        out = capsys.readouterr().out
        referenced = int(out.split("photos: ", 1)[1].split(" referenced", 1)[0])
        assert referenced >= BEFORE_THE_BACKUPS  # the reference check saw real attachments
        assert not derived_files(target)  # derived copies are never backed up

        restored = build_app(settings_for(target), clock, None, None)
        rc = restored.container
        try:
            rp = rc.get(S.Photos)
            attachments = await rp.attachments(plant, limit=10_000)
            assert len(attachments) >= BEFORE_THE_BACKUPS
            for att in attachments:
                stored = await rp.stored(att.id, PhotoSize.original)
                assert stored.sha256 == att.blob_hash == hashlib.sha256(stored.data).hexdigest()
                with Image.open(io.BytesIO(stored.data)) as image:
                    image.verify()
            assert not derived_files(target)  # opening originals makes none
            timeline = await rc.get(Render).health_timeline(plant)
            with Image.open(timeline.path) as image:
                image.verify()
            assert derived_files(target)  # the timeline regrew them
            for att in attachments:
                if att.blob_hash in live_thumbnails:
                    again = await rp.stored(att.id, PhotoSize.thumbnail)
                    assert again.sha256 == live_thumbnails[att.blob_hash]
        finally:
            await rc.bot.session.close()
            await rc.db.close()

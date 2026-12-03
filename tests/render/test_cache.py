"""Acceptance 1, 2, 3 and 10: determinism, cache hits, regeneration of a missing file, file IDs; and the
clean-up subscribers, the prune job, registration and the font."""

from __future__ import annotations

import stat
import threading
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select

from plantnurse.container import Daily, JobRegistry
from plantnurse.db.models.render import RenderCacheRow
from plantnurse.domain.enums import RenderKind
from plantnurse.domain.events import PhotoDeletedEvent, PlantPurgedEvent
from plantnurse.domain.render import Render
from plantnurse.domain.services import PlantFactsUpdate
from plantnurse.events import EventBus
from plantnurse.render import RenderService, constants, register, service
from plantnurse.render.card import build_plant_card
from plantnurse.render.constants import FONT_BOLD, FONT_DIR, FONT_REGULAR, RENDERER_VERSIONS
from plantnurse.render.layout import _font
from plantnurse.render.raster import rasterise
from tests.render import factories as f
from tests.render.conftest import World


async def rows(world: World) -> list[SimpleNamespace]:
    """The render_cache rows as plain data (read inside the session)."""
    async with world.render._store._db.session() as session:
        found = (await session.scalars(select(RenderCacheRow).order_by(RenderCacheRow.key))).all()
        return [
            SimpleNamespace(
                key=r.key,
                renderer=r.renderer,
                path=r.path,
                plant_id=r.plant_id,
                attachment_ids=list(r.attachment_ids),
                telegram_file_id=r.telegram_file_id,
                created_at=r.created_at,
                last_used_at=r.last_used_at,
            )
            for r in found
        ]


# -- acceptance 1: determinism and keys ------------------------------------------------------------


def test_the_same_input_draws_the_same_bytes() -> None:
    first = rasterise(build_plant_card(f.card()), {})
    again = rasterise(build_plant_card(f.card()), {})
    assert first == again
    assert first.startswith(b"\x89PNG\r\n\x1a\n")
    assert b"tIME" not in first and b"tEXt" not in first and b"iTXt" not in first


def test_a_changed_value_changes_the_bytes() -> None:
    assert rasterise(build_plant_card(f.card(nickname="Fern")), {}) != rasterise(
        build_plant_card(f.card(nickname="Fernando")), {}
    )


async def test_any_changed_value_theme_or_renderer_version_changes_the_key_and_file(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid = world.ids["monstera"]
    base = await world.render.plant_card(pid)
    again = await world.render.plant_card(pid)
    assert again == base and again.path.read_bytes() == base.path.read_bytes()

    await world.services.inventory.update_facts(
        world.admin, pid, PlantFactsUpdate(nickname="Monty")
    )
    renamed = await world.render.plant_card(pid)
    assert renamed.key != base.key and renamed.path != base.path
    assert renamed.path.read_bytes() != base.path.read_bytes()

    monkeypatch.setattr(service, "THEME_VERSION", "theme-next")
    themed = await world.render.plant_card(pid)
    assert themed.key not in (base.key, renamed.key) and themed.path.exists()
    monkeypatch.undo()

    bumped = {**RENDERER_VERSIONS, RenderKind.plant_card: "card-next"}
    monkeypatch.setattr(service, "RENDERER_VERSIONS", bumped)
    versioned = await world.render.plant_card(pid)
    assert versioned.key not in (base.key, renamed.key, themed.key)
    monkeypatch.undo()

    monkeypatch.setattr(service, "LIBRARY_VERSIONS", {"pillow": "0.0.0-test"})
    libs = await world.render.plant_card(pid)
    assert libs.key not in (base.key, renamed.key, themed.key, versioned.key)
    assert len({r.key for r in await rows(world)}) == 5


async def test_the_key_is_the_hash_of_kind_versions_libraries_and_input(world: World) -> None:
    from plantnurse.domain.canonical import content_hash

    pid = world.ids["monstera"]
    result = await world.render.plant_card(pid)
    data = (await world.render._resolver.plant_card(pid)).data
    expected = content_hash(
        {
            "kind": "plant_card",
            "renderer_version": constants.RENDERER_VERSIONS[RenderKind.plant_card],
            "theme_version": constants.THEME_VERSION,
            "libraries": dict(constants.LIBRARY_VERSIONS),
            "input": data,
        }
    )
    assert result.key == expected
    assert (
        result.path
        == (world.render._data_dir / "render" / expected[:2] / f"{expected}.png").resolve()
    )


# -- acceptance 2 and 3: hits, regeneration, file ids -----------------------------------------------


async def test_a_cache_hit_draws_nothing_and_returns_the_stored_file_id(world: World) -> None:
    pid = world.ids["monstera"]
    first = await world.render.plant_card(pid)
    assert world.draws == [1]
    await world.render.set_file_id(first.key, "TG-1")
    hit = await world.render.plant_card(pid)
    assert world.draws == [1]  # the spy saw no second drawing
    assert (hit.path, hit.telegram_file_id, hit.key) == (first.path, "TG-1", first.key)
    for call in (
        world.render.room_map(world.ids["living_room"]),
        world.render.sun_chart(pid),
        world.render.health_timeline(pid),
    ):
        await call
    assert len(world.draws) == 4
    await world.render.room_map(world.ids["living_room"])
    await world.render.sun_chart(pid)
    await world.render.health_timeline(pid)
    assert len(world.draws) == 4


async def test_a_hit_updates_last_used_at(world: World) -> None:
    pid = world.ids["monstera"]
    await world.render.plant_card(pid)
    (before,) = await rows(world)
    world.clock.advance(timedelta(days=2))
    await world.render.plant_card(pid)
    (after,) = await rows(world)
    assert after.last_used_at == before.last_used_at + timedelta(days=2)
    assert after.created_at == before.created_at


async def test_a_deleted_file_is_drawn_once_at_the_same_path_and_the_row_is_kept(
    world: World,
) -> None:
    pid = world.ids["monstera"]
    first = await world.render.plant_card(pid)
    original = first.path.read_bytes()
    await world.render.set_file_id(first.key, "TG-2")
    first.path.unlink()
    again = await world.render.plant_card(pid)
    assert len(world.draws) == 2
    assert (again.key, again.path, again.telegram_file_id) == (first.key, first.path, "TG-2")
    assert again.path.read_bytes() == original
    (row,) = await rows(world)
    assert (row.key, row.telegram_file_id) == (first.key, "TG-2")
    await world.render.plant_card(pid)
    assert len(world.draws) == 2


def _mode(path: Any) -> int:
    return stat.S_IMODE(path.stat().st_mode)


async def test_files_are_mode_600_and_folders_700_even_under_a_loose_umask(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    root = world.render._data_dir / "render"
    root.mkdir(parents=True, exist_ok=True)
    root.chmod(0o755)  # a folder that already exists with loose bits is tightened
    old_umask = os.umask(0o000)
    try:
        first = await world.render.plant_card(world.ids["monstera"])
        first.path.unlink()
        again = await world.render.plant_card(world.ids["monstera"])  # regenerated on read
    finally:
        os.umask(old_umask)
    for path in (first.path, again.path):
        assert _mode(path) == 0o600
    assert _mode(again.path.parent) == 0o700
    assert _mode(root) == 0o700
    assert not list(root.rglob("*.tmp"))


async def test_forget_file_id_clears_only_the_file_id(world: World) -> None:
    pid = world.ids["monstera"]
    first = await world.render.plant_card(pid)
    await world.render.set_file_id(first.key, "TG-3")
    await world.render.forget_file_id(first.key)
    await world.render.forget_file_id(first.key)  # idempotent
    (row,) = await rows(world)
    assert row.telegram_file_id is None and row.path == f"render/{first.key[:2]}/{first.key}.png"
    assert first.path.exists()
    again = await world.render.plant_card(pid)
    assert (again.key, again.path, again.telegram_file_id) == (first.key, first.path, None)
    assert len(world.draws) == 1
    await world.render.set_file_id("f" * 64, "X")  # an unknown key does nothing
    await world.render.forget_file_id("f" * 64)
    assert len(await rows(world)) == 1


async def test_the_row_holds_the_kind_relative_path_plant_and_attachments(world: World) -> None:
    pid = world.ids["monstera"]
    att = await world.add_photo(pid, 1)
    card = await world.render.plant_card(pid)
    chart = await world.render.sun_chart(pid)
    room = await world.render.room_map(world.ids["living_room"])
    by_key = {r.key: r for r in await rows(world)}
    assert by_key[card.key].renderer is RenderKind.plant_card
    assert by_key[card.key].plant_id == pid and by_key[card.key].attachment_ids == [att]
    assert by_key[chart.key].attachment_ids == [] and by_key[chart.key].plant_id == pid
    assert by_key[room.key].plant_id is None and by_key[room.key].renderer is RenderKind.room_map
    assert by_key[card.key].path == f"render/{card.key[:2]}/{card.key}.png"
    assert by_key[card.key].created_at == world.clock.now()


async def test_drawing_runs_in_a_worker_thread(world: World) -> None:
    seen: list[str] = []
    real = world.render.rasterise

    def spy(spec: Any, sources: Any) -> bytes:
        seen.append(threading.current_thread().name)
        return real(spec, sources)

    world.render.rasterise = spy
    await world.render.plant_card(world.ids["monstera"])
    assert seen and seen[0] != threading.main_thread().name


# -- acceptance 10: no banners ----------------------------------------------------------------------


def test_the_implementation_has_exactly_four_image_methods_and_no_banner_or_nudge() -> None:
    names = {n for n in dir(RenderService) if not n.startswith("_")}
    images = {n for n in names if n in ("plant_card", "room_map", "sun_chart", "health_timeline")}
    assert images == {"plant_card", "room_map", "sun_chart", "health_timeline"}
    assert not [
        n
        for n in names
        if any(w in n for w in ("banner", "nudge", "care_message", "alert", "reminder"))
    ]
    protocol = {n for n in vars(Render) if not n.startswith("_")}
    assert protocol <= names
    assert {n for n in names if n.startswith(("draw", "render", "build"))} == set()


def test_no_module_of_the_package_exports_a_banner_renderer() -> None:
    import plantnurse.render as pkg
    from plantnurse.render import card, chart, roommap, timeline

    for module in (pkg, card, chart, roommap, timeline):
        public = [n for n in dir(module) if not n.startswith("_")]
        assert not [
            n for n in public if any(w in n.lower() for w in ("banner", "nudge", "care_message"))
        ]


# -- clean-up (render.md rule 12) -------------------------------------------------------------------


async def test_photo_deleted_removes_only_the_entries_that_used_the_photo(world: World) -> None:
    pid = world.ids["monstera"]
    gone = await world.add_photo(pid, 1)
    card = await world.render.plant_card(pid)
    timeline = await world.render.health_timeline(pid)
    chart = await world.render.sun_chart(pid)
    other = await world.render.plant_card(world.ids["orchid"])
    event = PhotoDeletedEvent(
        attachment_id=gone,
        plant_id=pid,
        blob_hashes=(),
        blob_deleted=True,
        occurred_at=world.clock.now(),
    )
    await world.render.on_photo_deleted(event)
    await world.render.on_photo_deleted(event)  # a repeat changes nothing
    assert not card.path.exists() and not timeline.path.exists()
    assert chart.path.exists() and other.path.exists()
    assert {r.key for r in await rows(world)} == {chart.key, other.key}


async def test_plant_purged_removes_its_entries_and_every_room_map(world: World) -> None:
    pid = world.ids["monstera"]
    card = await world.render.plant_card(pid)
    chart = await world.render.sun_chart(pid)
    room = await world.render.room_map(world.ids["living_room"])
    other = await world.render.plant_card(world.ids["orchid"])
    event = PlantPurgedEvent(plant_id=pid, blob_hashes=(), occurred_at=world.clock.now())
    await world.render.on_plant_purged(event)
    await world.render.on_plant_purged(event)
    assert not any(p.path.exists() for p in (card, chart, room))
    assert other.path.exists()
    assert [r.key for r in await rows(world)] == [other.key]


async def test_prune_deletes_entries_unused_for_thirty_days(world: World) -> None:
    old = await world.render.plant_card(world.ids["monstera"])
    world.clock.advance(timedelta(days=20))
    kept = await world.render.plant_card(world.ids["orchid"])
    world.clock.advance(timedelta(days=11))  # the first is 31 days unused, the second 11
    assert await world.render.prune() == 1
    assert not old.path.exists() and kept.path.exists()
    assert [r.key for r in await rows(world)] == [kept.key]
    assert await world.render.prune() == 0
    redrawn = await world.render.plant_card(world.ids["monstera"])
    assert redrawn.key == old.key and redrawn.path.exists()


# -- registration and the font ----------------------------------------------------------------------


async def test_register_binds_render_subscribes_and_adds_the_daily_job(world: World) -> None:
    db = world.render._store._db
    provided: dict[Any, Any] = {}

    container = SimpleNamespace(
        db=db,
        clock=world.clock,
        settings=SimpleNamespace(data_dir=world.render._data_dir),
        events=EventBus(db, world.clock),
        jobs=JobRegistry(),
        provide=lambda protocol, impl: provided.__setitem__(protocol, impl),
        has=lambda protocol: False,
        get=lambda protocol: (_ for _ in ()).throw(LookupError(protocol)),
    )
    register(container)  # type: ignore[arg-type]
    assert isinstance(provided[Render], RenderService)
    assert set(container.events.subscribers()) == {"render.photo_deleted", "render.plant_purged"}
    (job,) = container.jobs.list()
    assert job.name == "render.prune" and isinstance(job.schedule, Daily)
    assert (job.schedule.at.hour, job.schedule.at.minute) == (3, 45)  # type: ignore[union-attr]


def test_the_bundled_font_and_its_licence_are_present_and_loaded_by_path() -> None:
    assert FONT_REGULAR.parent == FONT_DIR and FONT_BOLD.parent == FONT_DIR
    assert FONT_REGULAR.stat().st_size > 100_000 and FONT_BOLD.stat().st_size > 100_000
    licence = (FONT_DIR / "LICENSE_DEJAVU").read_text(encoding="utf-8")
    assert "Bitstream Vera" in licence and "DejaVu" in licence
    assert _font(20, False).path == str(FONT_REGULAR)
    assert _font(20, True).path == str(FONT_BOLD)

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
from collections.abc import Callable
from pathlib import Path

import pytest

from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.db import backup as backup_module
from plantnurse.db.backup import create_backup, restore_backup


def make_nested(settings: Settings) -> None:
    data = settings.data_dir
    (data / "photos" / "ab").mkdir(parents=True)
    (data / "art" / "cd" / "ef").mkdir(parents=True)
    (data / "photos" / "ab" / "one.jpg").write_bytes(b"1")
    (data / "photos" / "two.jpg").write_bytes(b"2")
    (data / "art" / "cd" / "ef" / "three.png").write_bytes(b"3")
    sqlite3.connect(settings.db_path).close()


def test_every_directory_in_a_backup_is_700(settings: Settings, clock: ManualClock) -> None:
    settings.data_dir.mkdir(parents=True)
    make_nested(settings)
    old = os.umask(0o022)
    try:
        root = create_backup(settings, clock, "manual").path
    finally:
        os.umask(old)
    dirs = [root, *(p for p in root.rglob("*") if p.is_dir())]
    assert {p.relative_to(root).as_posix() for p in dirs} >= {
        ".",
        "photos",
        "photos/ab",
        "art",
        "art/cd",
        "art/cd/ef",
    }
    assert all(stat.S_IMODE(p.stat().st_mode) == 0o700 for p in dirs)


def test_every_directory_restore_creates_is_700(
    settings: Settings, clock: ManualClock, tmp_path: Path
) -> None:
    settings.data_dir.mkdir(parents=True)
    make_nested(settings)
    backup = create_backup(settings, clock, "manual").path
    target = tmp_path / "new_parent" / "restored"  # new_parent does not exist either
    old = os.umask(0o022)
    try:
        restore_backup(backup, target)
    finally:
        os.umask(old)
    dirs = [target.parent, target, *(p for p in target.rglob("*") if p.is_dir())]
    assert {p.relative_to(target).as_posix() for p in dirs[2:]} >= {
        "photos",
        "photos/ab",
        "art",
        "art/cd",
        "art/cd/ef",
    }
    assert all(stat.S_IMODE(p.stat().st_mode) == 0o700 for p in dirs)
    files = [p for p in target.rglob("*") if p.is_file()]
    assert len(files) == 4 and all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in files)


def test_a_file_deleted_before_linking_is_skipped_and_not_counted(
    settings: Settings, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.data_dir.mkdir(parents=True)
    make_nested(settings)
    gone = settings.data_dir / "photos" / "two.jpg"
    real_link = os.link

    def link(src: str | Path, dst: str | Path, **kwargs: object) -> None:
        if Path(src) == gone:
            gone.unlink()
        real_link(src, dst, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "link", link)
    result = create_backup(settings, clock, "manual")
    assert result.files_linked == 2 and result.files_copied == 0
    assert not (result.path / "photos" / "two.jpg").exists()
    assert json.loads((result.path / "manifest.json").read_text())["file_count"] == 2


def test_a_file_removed_after_the_snapshot_makes_the_backup_start_again(
    settings: Settings, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.data_dir.mkdir(parents=True)
    make_nested(settings)
    gone = settings.data_dir / "photos" / "two.jpg"
    real = backup_module.backup_database
    snapshots: list[Path] = []

    def snapshot_then_release(db_path: Path, dest_path: Path) -> None:
        real(db_path, dest_path)
        snapshots.append(dest_path)
        if gone.exists():  # a photo released between the snapshot and the file listing
            gone.unlink()

    monkeypatch.setattr(backup_module, "backup_database", snapshot_then_release)
    result = create_backup(settings, clock, "manual")
    assert len(snapshots) == 2  # the first snapshot may still name the released photo
    assert result.files_linked == 2 and not (result.path / "photos" / "two.jpg").exists()


def test_the_backup_starts_again_only_once(
    settings: Settings, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.data_dir.mkdir(parents=True)
    make_nested(settings)
    real = backup_module.backup_database
    data = settings.data_dir
    victims = [data / "photos" / "two.jpg", data / "photos" / "ab" / "one.jpg"]
    snapshots: list[Path] = []

    def snapshot_then_release(db_path: Path, dest_path: Path) -> None:
        real(db_path, dest_path)
        snapshots.append(dest_path)
        victims.pop(0).unlink()

    monkeypatch.setattr(backup_module, "backup_database", snapshot_then_release)
    result = create_backup(settings, clock, "manual")
    assert len(snapshots) == 2 and result.files_linked == 1  # kept after the second try


def _store_photo(settings: Settings, content: bytes) -> Path:
    digest = hashlib.sha256(content).hexdigest()
    shelf = settings.data_dir / "photos" / digest[:2]
    shelf.mkdir(parents=True, exist_ok=True)
    path = shelf / f"{digest}.png"
    path.write_bytes(content)
    return path


def test_a_leftover_temp_file_is_left_out_of_the_backup(
    settings: Settings, clock: ManualClock, tmp_path: Path
) -> None:
    settings.data_dir.mkdir(parents=True)
    make_nested(settings)
    photo = _store_photo(settings, b"photo bytes")
    photo.with_name(photo.name + ".1a2b3c4d.tmp").write_bytes(b"pho")  # a crash mid-write
    backup = create_backup(settings, clock, "manual").path
    assert not list(backup.rglob("*.tmp"))
    result = restore_backup(backup, tmp_path / "restored")
    assert result.database_ok
    assert result.files_mismatched == ()


def test_restore_skips_a_temp_file_an_older_backup_holds(
    settings: Settings, clock: ManualClock, tmp_path: Path
) -> None:
    settings.data_dir.mkdir(parents=True)
    make_nested(settings)
    photo = _store_photo(settings, b"photo bytes")
    backup = create_backup(settings, clock, "manual").path
    stray = backup / photo.relative_to(settings.data_dir)
    stray.with_name(stray.name + ".1a2b3c4d.tmp").write_bytes(b"pho")
    result = restore_backup(backup, tmp_path / "restored")
    assert result.files_mismatched == ()
    assert not list((tmp_path / "restored").rglob("*.tmp"))


@pytest.mark.parametrize("name", ["plant#1", "plant?1", "a%41b"])
def test_a_data_dir_with_uri_characters_is_backed_up(
    make_settings: Callable[..., Settings], clock: ManualClock, tmp_path: Path, name: str
) -> None:
    settings = make_settings(data_dir=tmp_path / name)
    settings.data_dir.mkdir(parents=True)
    conn = sqlite3.connect(settings.db_path)
    conn.execute("CREATE TABLE t (x)")
    conn.execute("INSERT INTO t VALUES (1)")
    conn.commit()
    conn.close()
    backup = create_backup(settings, clock, "manual").path
    copy = sqlite3.connect(backup / backup_module.DB_NAME)
    try:
        assert copy.execute("SELECT x FROM t").fetchall() == [(1,)]
    finally:
        copy.close()
    assert [p.name for p in tmp_path.iterdir()] == [name]  # no stray database beside it


@pytest.mark.parametrize("text", ["[]", "7", "{"])
def test_a_manifest_that_is_not_an_object_fails_the_database_check(
    settings: Settings, clock: ManualClock, tmp_path: Path, text: str
) -> None:
    settings.data_dir.mkdir(parents=True)
    make_nested(settings)
    backup = create_backup(settings, clock, "manual").path
    (backup / backup_module.MANIFEST_NAME).write_text(text)
    assert restore_backup(backup, tmp_path / "restored").database_ok is False

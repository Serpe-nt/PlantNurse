"""scripts/backup.py (a wrapper) and the function behind it: consistency while photos are added,
hard links, modes, retention."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import stat
import threading
from datetime import timedelta
from pathlib import Path

import pytest
from PIL import Image
from scripts import backup as backup_script
from scripts import restore as restore_script

import plantnurse.db.backup as backup_module
from plantnurse.clock import ManualClock
from plantnurse.config import Settings

from .conftest import add_derived, add_photo, write_blob


def run_backup(settings: Settings, clock: ManualClock) -> Path:
    before = set(settings.backups_dir.glob("*")) if settings.backups_dir.exists() else set()
    assert backup_script.main([], settings=settings, clock=clock) == 0
    (new,) = set(settings.backups_dir.glob("*")) - before
    return new


def restore_into(settings: Settings, backup: Path, target: Path) -> None:
    assert restore_script.main([str(backup), str(target)], settings=settings) == 0


def photo_rows(data_dir: Path) -> list[str]:
    conn = sqlite3.connect(data_dir / "plantnurse.sqlite3")
    try:
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        return [row[0] for row in conn.execute("SELECT hash FROM photo_blobs")]
    finally:
        conn.close()


def assert_photos_whole(data_dir: Path) -> list[str]:
    """Every row's file exists, opens as an image and matches the hash in its row."""
    rows = photo_rows(data_dir)
    for digest in rows:
        path = data_dir / "photos" / digest[:2] / f"{digest}.png"
        assert path.is_file(), f"row {digest[:12]} has no file"
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
        with Image.open(path) as image:
            image.verify()
    return rows


def test_backup_while_a_photo_is_being_added(
    live: Settings, clock: ManualClock, tmp_path: Path
) -> None:
    for seed in range(3):
        add_photo(live, seed)
    derived = add_derived(live, 1)
    stop = threading.Event()
    errors: list[BaseException] = []

    def writer() -> None:
        seed = 1000
        try:
            while not stop.is_set():
                add_photo(live, seed)  # the file is written first, the row commits after
                seed += 1
        except BaseException as exc:  # reported on the main thread
            errors.append(exc)

    thread = threading.Thread(target=writer)
    thread.start()
    try:
        for n in range(8):
            clock.advance(timedelta(minutes=1))
            backup = run_backup(live, clock)
            target = tmp_path / f"restored-{n}"
            restore_into(live, backup, target)
            assert len(assert_photos_whole(target)) >= 3
            assert not (target / "photos" / "derived").exists()
            assert not (backup / "photos" / "derived").exists()
    finally:
        stop.set()
        thread.join()
    assert not errors
    assert derived.is_file()  # the live derived image is untouched


def test_photo_committed_after_the_snapshot_is_absent_with_no_row(
    live: Settings, clock: ManualClock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept = add_photo(live, 1)
    real = backup_module.backup_database
    late: dict[str, str] = {}
    half_written: dict[str, str] = {}

    def snapshot_then_write(db_path: Path, dest_path: Path) -> None:
        real(db_path, dest_path)
        late["hash"] = add_photo(live, 2)  # file and row, both after the snapshot
        digest, _ = write_blob(live, 3)  # file written, row not committed yet
        half_written["hash"] = digest

    monkeypatch.setattr(backup_module, "backup_database", snapshot_then_write)
    backup = run_backup(live, clock)
    target = tmp_path / "restored"
    restore_into(live, backup, target)
    assert assert_photos_whole(target) == [kept]
    assert late["hash"] not in photo_rows(target)  # absent with no row


@pytest.mark.xfail(
    strict=True,
    reason="gap in plantnurse.db.backup.create_backup: a file that is renamed away between the "
    "listing of photos/ and its hard link (a temporary file the photo store moves into place) "
    "raises FileNotFoundError and fails the whole backup. Reported to the Chief as a request.",
)
def test_a_file_that_vanishes_while_the_backup_runs_does_not_fail_it(
    live: Settings, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_photo(live, 1)
    real = backup_module._tree_files

    def listing_with_a_vanished_file(settings: Settings, name: str) -> list[Path]:
        files = real(settings, name)
        return (
            [*files, settings.data_dir / name / "ab" / "temporary.part"]
            if name == "photos"
            else files
        )

    monkeypatch.setattr(backup_module, "_tree_files", listing_with_a_vanished_file)
    assert backup_script.main([], settings=live, clock=clock) == 0


def test_unchanged_files_are_hard_links_and_modes_are_private(
    live: Settings, clock: ManualClock
) -> None:
    digest = add_photo(live, 1)
    add_derived(live, 1)
    first = run_backup(live, clock)
    clock.advance(timedelta(minutes=5))
    second = run_backup(live, clock)
    relative = Path("photos") / digest[:2] / f"{digest}.png"
    inodes = {p.joinpath(relative).stat().st_ino for p in (first, second)}
    assert inodes == {(live.data_dir / relative).stat().st_ino}
    for backup in (first, second):
        assert stat.S_IMODE(backup.stat().st_mode) == 0o700
        for path in backup.rglob("*"):
            if path.is_file():
                assert stat.S_IMODE(path.stat().st_mode) == 0o600, path
    assert not (first / "photos" / "derived").exists()


@pytest.mark.xfail(
    strict=True,
    reason="gap in plantnurse.db.backup.create_backup: mkdir(parents=True, mode=0o700) applies the "
    "mode to the leaf only, so photos/ and art/ are 755. The backup directory itself is 700, so "
    "nothing inside is reachable by other users; reported to the Chief as a request.",
)
def test_every_directory_in_a_backup_is_mode_700(live: Settings, clock: ManualClock) -> None:
    add_photo(live, 1)
    previous = os.umask(0o022)  # the usual default; a stricter umask would hide a gap
    try:
        backup = run_backup(live, clock)
    finally:
        os.umask(previous)
    for path in [backup, *[p for p in backup.rglob("*") if p.is_dir()]]:
        assert stat.S_IMODE(path.stat().st_mode) == 0o700, path


def test_the_backups_directory_and_each_backup_are_closed_to_other_users(
    live: Settings, clock: ManualClock
) -> None:
    add_photo(live, 1)
    backup = run_backup(live, clock)
    assert stat.S_IMODE(live.backups_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(backup.stat().st_mode) == 0o700


def test_backups_older_than_14_days_are_removed_after_a_new_one_succeeds(
    live: Settings, clock: ManualClock
) -> None:
    old = run_backup(live, clock)
    clock.advance(timedelta(days=13))
    middle = run_backup(live, clock)
    assert old.is_dir()  # 13 days old: kept
    clock.advance(timedelta(days=2))
    newest = run_backup(live, clock)
    assert not old.exists()  # 15 days old: removed
    assert middle.is_dir() and newest.is_dir()


def test_a_failed_backup_removes_nothing_and_says_why(
    live: Settings, clock: ManualClock, capsys: pytest.CaptureFixture[str]
) -> None:
    old = run_backup(live, clock)
    clock.advance(timedelta(days=30))
    live.db_path.unlink()
    for suffix in ("-wal", "-shm"):
        Path(f"{live.db_path}{suffix}").unlink(missing_ok=True)
    capsys.readouterr()
    assert backup_script.main([], settings=live, clock=clock) == 1
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and err[0].startswith("backup failed: ")
    assert old.is_dir()  # pruning runs only after a success
    assert [p for p in live.backups_dir.iterdir()] == [old]  # and the failed attempt left nothing


def test_backup_prints_one_line_with_the_path(
    live: Settings, clock: ManualClock, capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    assert backup_script.main(["--note", "before upgrade"], settings=live, clock=clock) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1 and lines[0].startswith("backup ok: ")
    assert str(live.backups_dir) in lines[0]

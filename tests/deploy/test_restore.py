"""scripts/restore.py: refuses a non-empty target, checks hashes and references."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from scripts import backup as backup_script
from scripts import restore as restore_script

from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.domain.services import Photos, StoreReport

from .conftest import add_photo


def make_backup(settings: Settings, clock: ManualClock) -> Path:
    assert backup_script.main([], settings=settings, clock=clock) == 0
    (backup,) = settings.backups_dir.iterdir()
    return backup


class StubPhotos:
    def __init__(self, report: StoreReport) -> None:
        self.report = report

    async def verify_store(self) -> StoreReport:
        return self.report


def test_restore_into_an_empty_directory(
    live: Settings, clock: ManualClock, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    digest = add_photo(live, 1)
    backup = make_backup(live, clock)
    target = tmp_path / "new-data"
    capsys.readouterr()
    assert restore_script.main([str(backup), str(target)], settings=live) == 0
    out = capsys.readouterr().out
    assert "1 photo and art files" in out and "restore ok" in out
    assert (target / "photos" / digest[:2] / f"{digest}.png").is_file()
    restored = target / "photos" / digest[:2] / f"{digest}.png"  # a real copy, not a link
    assert restored.stat().st_ino != (live.photos_dir / digest[:2] / restored.name).stat().st_ino


def test_restore_refuses_a_non_empty_target(
    live: Settings, clock: ManualClock, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    backup = make_backup(live, clock)
    target = tmp_path / "busy"
    target.mkdir()
    (target / "keep.txt").write_text("precious")
    capsys.readouterr()
    assert restore_script.main([str(backup), str(target)], settings=live) == 1
    assert "not empty" in capsys.readouterr().err
    assert [p.name for p in target.iterdir()] == ["keep.txt"]
    assert (target / "keep.txt").read_text() == "precious"


def test_restore_fails_on_a_blob_whose_hash_does_not_match(
    live: Settings, clock: ManualClock, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    digest = add_photo(live, 1)
    backup = make_backup(live, clock)
    blob = backup / "photos" / digest[:2] / f"{digest}.png"
    blob.unlink()  # the backup file is a hard link: replace it, never write through it
    blob.write_bytes(b"corrupted on disk")
    capsys.readouterr()
    assert restore_script.main([str(backup), str(tmp_path / "t")], settings=live) == 1
    assert digest in capsys.readouterr().err


def test_restore_fails_on_a_damaged_database(
    live: Settings, clock: ManualClock, tmp_path: Path
) -> None:
    backup = make_backup(live, clock)
    database = backup / "plantnurse.sqlite3"
    data = bytearray(database.read_bytes())
    data[len(data) // 2 : len(data) // 2 + 64] = b"\xff" * 64
    database.write_bytes(bytes(data))
    assert restore_script.main([str(backup), str(tmp_path / "t")], settings=live) == 1


def test_restore_of_a_missing_backup_fails(live: Settings, tmp_path: Path) -> None:
    assert restore_script.main([str(tmp_path / "nope"), str(tmp_path / "t")], settings=live) == 1


def test_restore_fails_when_a_store_reports_a_missing_reference(
    live: Settings, clock: ManualClock, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    backup = make_backup(live, clock)
    missing = "ab" * 32
    stub = StubPhotos(StoreReport(referenced=1, missing=(missing,), mismatched=()))
    overrides: dict[type[object], object] = {Photos: stub}
    capsys.readouterr()
    code = restore_script.main(
        [str(backup), str(tmp_path / "t")], settings=live, overrides=overrides
    )
    assert code == 1
    assert missing[:12] in capsys.readouterr().err


def test_restore_passes_when_the_stores_report_nothing_wrong(
    live: Settings, clock: ManualClock, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    backup = make_backup(live, clock)
    stub = StubPhotos(StoreReport(referenced=4, missing=(), mismatched=()))
    overrides: dict[type[object], object] = {Photos: stub}
    capsys.readouterr()
    code = restore_script.main(
        [str(backup), str(tmp_path / "t")], settings=live, overrides=overrides
    )
    assert code == 0
    assert "photos: 4 referenced, 0 problems" in capsys.readouterr().out


def test_restored_database_opens(live: Settings, clock: ManualClock, tmp_path: Path) -> None:
    backup = make_backup(live, clock)
    target = tmp_path / "t"
    assert restore_script.main([str(backup), str(target)], settings=live) == 0
    conn = sqlite3.connect(target / "plantnurse.sqlite3")
    try:
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    finally:
        conn.close()

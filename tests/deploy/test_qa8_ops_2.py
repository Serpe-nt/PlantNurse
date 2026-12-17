"""QA8 ops batch 2: doctor store check, the SDK probe and ADMIN_USER_ID reading; restore and
set_bot_profile failures that must end in a report, not a traceback."""

from __future__ import annotations

import asyncio
import hashlib
import sqlite3
import sys
from pathlib import Path

import aiogram
import httpx
import httpx2
import pytest
from scripts import doctor, restore, set_bot_profile

from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.db.backup import create_backup

from .conftest import add_photo
from .test_doctor import World, bridge


def attach(settings: Settings, digest: str) -> None:
    """Give the photo a reference, so the store has to find its file."""
    conn = sqlite3.connect(settings.db_path)
    try:
        conn.execute(
            "INSERT INTO photo_attachments (blob_id, attached_at, source, uploader_id) "
            "SELECT id, '2026-12-02 12:00:00', 'chat', 1 FROM photo_blobs WHERE hash = ?",
            (digest,),
        )
        conn.commit()
    finally:
        conn.close()


def stores_of(settings: Settings) -> doctor.Check:
    d = doctor.Doctor(httpx.Client(), {})
    d.settings = settings
    return d.stores()


# -- doctor: photo and art stores ---------------------------------------------------------------


def test_the_doctor_passes_a_store_whose_files_match(live: Settings) -> None:
    attach(live, add_photo(live, 1))
    check = stores_of(live)
    assert (check.status, check.detail) == (doctor.PASS, "1 photos, 0 art files match their rows")


def test_the_doctor_fails_a_missing_photo_file(live: Settings) -> None:
    digest = add_photo(live, 1)
    attach(live, digest)
    next(live.photos_dir.rglob(f"{digest}.png")).unlink()
    check = stores_of(live)
    assert check.status == doctor.FAIL and f"photo {digest[:12]} is missing" in check.detail


def test_the_doctor_fails_a_corrupt_photo_file(live: Settings) -> None:
    digest = add_photo(live, 1)
    attach(live, digest)
    path = next(live.photos_dir.rglob(f"{digest}.png"))
    path.unlink()
    path.write_bytes(b"corrupt")
    check = stores_of(live)
    assert check.status == doctor.FAIL and "does not match its hash" in check.detail


def test_the_doctor_store_check_writes_nothing(live: Settings) -> None:
    attach(live, add_photo(live, 1))
    files = [p for p in live.data_dir.rglob("*") if p.is_file()]
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    stores_of(live)
    after = {
        p: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in live.data_dir.rglob("*")
        if p.is_file()
    }
    assert before.keys() == after.keys() and before == after


def test_the_doctor_skips_the_store_check_without_a_database(make_settings) -> None:  # type: ignore[no-untyped-def]
    assert stores_of(make_settings()).status == doctor.SKIP


# -- doctor: the ai package's probe -------------------------------------------------------------


def probe_check(world: World, settings: Settings) -> doctor.Check:
    d = doctor.Doctor(
        httpx.Client(),
        {},
        anthropic_transport=httpx2.MockTransport(bridge(world)),
    )
    d.settings = settings
    return d.anthropic()


def test_the_anthropic_check_goes_through_the_sdk_probe(settings: Settings) -> None:
    world = World()
    seen: list[str] = []
    inner = bridge(world)

    def spy(request: httpx2.Request) -> httpx2.Response:
        seen.append(request.headers.get("x-stainless-lang", ""))  # only the SDK sends this
        return inner(request)

    d = doctor.Doctor(httpx.Client(), {}, anthropic_transport=httpx2.MockTransport(spy))
    d.settings = settings
    check = d.anthropic()
    assert check.status == doctor.PASS and seen == ["python", "python"]


def test_the_anthropic_check_names_the_missing_model_by_error_type(settings: Settings) -> None:
    world = World()
    world.anthropic_missing = {"claude-opus-5-5"}
    check = probe_check(world, settings)
    assert check.status == doctor.FAIL
    assert check.detail == "claude-opus-5-5: NotFoundError"


def test_the_anthropic_check_skips_when_the_probe_cannot_be_imported(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "plantnurse.ai.probe", None)  # makes the import fail
    assert probe_check(World(), settings).status == doctor.SKIP


# -- doctor: ADMIN_USER_ID ----------------------------------------------------------------------


@pytest.mark.parametrize("raw", [" 100001", "100001 ", "+100001", "1_000"])
def test_the_doctor_accepts_the_admin_ids_the_app_accepts(
    raw: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in {
        "TELEGRAM_BOT_TOKEN": "123456:TESTTOKEN",
        "TELEGRAM_BOT_USERNAME": "testbot",
        "ANTHROPIC_API_KEY": "sk-test",
        "ADMIN_USER_ID": raw,
    }.items():
        monkeypatch.setenv(name, value)
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.params["chat_id"])
        return httpx.Response(200, json={"ok": True, "result": {"id": 1}})

    d = doctor.Doctor(httpx.Client(transport=httpx.MockTransport(answer)), {"ADMIN_USER_ID": raw})
    assert d.configuration().status == doctor.PASS
    assert d.admin().status == doctor.PASS
    assert asked == [str(int(raw.strip()))]


@pytest.mark.parametrize("raw", [" 100001", "+100001", "1_000"])
def test_the_doctor_without_settings_does_not_call_a_readable_admin_id_wrong(raw: str) -> None:
    assert doctor.Doctor(None, {"ADMIN_USER_ID": raw}).admin().status == doctor.SKIP  # type: ignore[arg-type]


# -- restore ------------------------------------------------------------------------------------


def test_restore_reports_a_schema_less_database_as_a_failure(
    settings: Settings, clock: ManualClock, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings.data_dir.mkdir(parents=True)
    conn = sqlite3.connect(settings.db_path)
    conn.execute("CREATE TABLE t (id INTEGER)")
    conn.commit()
    conn.close()
    backup = create_backup(settings, clock, "manual").path
    target = tmp_path / "restored"
    capsys.readouterr()
    assert restore.main([str(backup), str(target)], settings=settings) == 1
    err = capsys.readouterr().err
    assert "FAIL reference check could not run" in err and "left as it is" in err


# -- set_bot_profile ----------------------------------------------------------------------------


class FakeBot:
    calls: list[str] = []

    def __init__(self, token: str) -> None:
        self.session = self

    async def __call__(self, method: object) -> None:
        FakeBot.calls.append(type(method).__name__)

    async def close(self) -> None:
        pass


def test_a_corrupt_avatar_fails_only_the_photo_step(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    FakeBot.calls = []
    monkeypatch.setattr(aiogram, "Bot", FakeBot)
    bad = tmp_path / "avatar.png"
    bad.write_bytes(b"not an image at all")
    failed = asyncio.run(set_bot_profile.apply("123:tok", bad))
    assert failed == ["profile photo"]
    assert FakeBot.calls == [
        "SetMyName",
        "SetMyDescription",
        "SetMyShortDescription",
        "SetMyCommands",
    ]
    assert "FAILED profile photo: UnidentifiedImageError" in capsys.readouterr().out

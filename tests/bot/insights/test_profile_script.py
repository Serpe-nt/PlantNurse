"""scripts/set_bot_profile.py: a dry run prints the profile and makes no network call."""

from __future__ import annotations

import importlib.util
import socket
from pathlib import Path
from types import ModuleType

import pytest

from plantnurse.art.service import ArtService
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Database
from plantnurse.db.models.services import UserRow
from plantnurse.domain.actor import member_actor
from plantnurse.domain.bot_framework import BOT_COMMANDS
from plantnurse.domain.enums import Role
from plantnurse.domain.ids import AssetKey
from plantnurse.domain.services import SettingsUpdate
from plantnurse.services.common.hooks import LifecycleHooks
from plantnurse.services.common.uow import UnitOfWork
from plantnurse.services.household.service import HouseholdService
from plantnurse.services.inventory.service import InventoryService
from tests.art.arrange import ScriptedProvider
from tests.fakes.art import FakeArtLibrary  # noqa: F401  (the library the script reads avatars from)

SCRIPT = Path(__file__).parents[3] / "scripts" / "set_bot_profile.py"
TOKEN = "123456:not-a-real-token"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("set_bot_profile", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_dry_run_prints_the_profile_and_touches_no_network(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("a dry run must not open a connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.chdir(SCRIPT.parent)  # no .env, no data: the avatar step is simply "none"
    monkeypatch.setenv("DATA_DIR", str(SCRIPT.parent / "nowhere"))
    module = load()
    assert module.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert module.NAME in out and module.DESCRIPTION in out and module.SHORT_DESCRIPTION in out
    for command in BOT_COMMANDS:
        assert f"/{command.command} - {command.description}" in out
    assert "Dry run: nothing was sent." in out
    assert TOKEN not in out and "123456" not in out


def test_the_texts_fit_telegrams_limits() -> None:
    module = load()
    assert len(module.NAME) <= 64 and len(module.DESCRIPTION) <= 512
    assert len(module.SHORT_DESCRIPTION) <= 120
    module.plan(None)  # raises when a limit is broken


async def test_the_avatar_is_the_lowest_numbered_approved_one() -> None:
    module = load()

    class Library:
        async def get(self, key: str) -> object | None:
            class Image:
                path = Path(f"/art/{key.replace(':', '-')}.png")

            return Image() if key in ("avatar:2", "avatar:3") else None

    assert await module.find_avatar(Library()) == Path("/art/avatar-2.png")

    class Empty:
        async def get(self, key: str) -> None:
            return None

    assert await module.find_avatar(Empty()) is None


def test_a_real_run_without_a_token_stops_before_any_call(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(SCRIPT.parent)
    module = load()
    assert module.main([], env={}) == 1
    assert "TELEGRAM_BOT_TOKEN is not set." in capsys.readouterr().out


# -- against a real migrated database (the stub household crashed on a real installation) ------


def installation(monkeypatch: pytest.MonkeyPatch, settings: Settings, tmp_path: Path) -> None:
    """Point the script's own Settings() at the temporary installation; no .env is read."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ENV", "test")
    monkeypatch.setenv("DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", settings.telegram_bot_token.get_secret_value())
    monkeypatch.setenv("TELEGRAM_BOT_USERNAME", settings.telegram_bot_username)
    monkeypatch.setenv("ADMIN_USER_ID", str(settings.admin_user_id))
    monkeypatch.setenv("ANTHROPIC_API_KEY", settings.anthropic_api_key.get_secret_value())


@pytest.mark.parametrize("with_key", [False, True])
def test_a_dry_run_on_a_migrated_database_with_art_off_says_so(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    migrated_db: Settings,
    tmp_path: Path,
    with_key: bool,
) -> None:
    installation(monkeypatch, migrated_db, tmp_path)
    if with_key:
        monkeypatch.setenv("META_API_KEY", "LLM_not_a_real_key")
    assert load().main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "profile photo: none: art is switched off in the settings" in out
    assert "lookup failed" not in out and "LLM_not_a_real_key" not in out
    assert "Dry run: nothing was sent." in out


async def test_a_dry_run_with_art_on_finds_the_lowest_approved_avatar(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    migrated_db: Settings,
    manual_clock: ManualClock,
    tmp_path: Path,
) -> None:
    db = Database(migrated_db)
    uow = UnitOfWork(db, manual_clock)
    household = HouseholdService(uow, migrated_db.default_time_zone)
    inventory = InventoryService(uow, LifecycleHooks(), migrated_db.photos_dir)
    admin = member_actor(1, Role.admin)  # type: ignore[arg-type]
    async with db.transaction() as session:  # decided_by points at users.id
        session.add(
            UserRow(
                id=1,
                telegram_user_id=migrated_db.admin_user_id,
                display_name="Admin",
                role=Role.admin,
                joined_at=manual_clock.now(),
            )
        )
    await household.update_settings(admin, SettingsUpdate(art_on=True))
    library = ArtService(
        db=db,
        clock=manual_clock,
        data_dir=migrated_db.data_dir,
        art_dir=migrated_db.art_dir,
        provider=ScriptedProvider(),
        household=lambda: household,
        inventory=lambda: inventory,
        has_key=lambda: True,
    )
    try:
        await library.generate_missing(admin)
        pending = {p.asset.key: p for p in await library.pending()}
        for n in (2, 3):  # avatar:1 stays pending: the lowest APPROVED one is avatar:2
            await library.approve(admin, pending[AssetKey(f"avatar:{n}")].asset.asset_id)
        expected = (await library.get(AssetKey("avatar:2"))).path  # type: ignore[union-attr]
    finally:
        await db.close()
    installation(monkeypatch, migrated_db, tmp_path)
    module = load()
    assert await module.approved_avatar() == (expected, "")
    capsys.readouterr()
    assert await _dry_run(module) == 0
    assert f"profile photo: {expected.name} as JPEG" in capsys.readouterr().out


async def _dry_run(module: ModuleType) -> int:
    import asyncio

    return await asyncio.to_thread(module.main, ["--dry-run"])


def test_a_failed_avatar_lookup_names_the_type_only_and_the_rest_is_still_set(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    migrated_db: Settings,
    tmp_path: Path,
) -> None:
    installation(monkeypatch, migrated_db, tmp_path)
    module = load()

    async def broken(art: object) -> None:
        raise RuntimeError("secret-LLM-key-in-a-message")

    monkeypatch.setattr(module, "find_avatar", broken)
    monkeypatch.setattr(  # art on, so the lookup is reached
        "plantnurse.services.household.service.HouseholdService.settings",
        _art_on_settings,
    )
    assert module.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "avatar lookup failed: RuntimeError" in out
    assert "secret-LLM-key" not in out
    assert "profile photo: none: the avatar lookup failed" in out
    assert module.NAME in out and module.DESCRIPTION in out
    for command in BOT_COMMANDS:
        assert f"/{command.command} - {command.description}" in out


async def _art_on_settings(self: HouseholdService) -> object:
    from plantnurse.services.household.service import _default_settings

    return _default_settings().model_copy(update={"art_on": True})

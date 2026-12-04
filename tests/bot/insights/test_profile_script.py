"""scripts/set_bot_profile.py: a dry run prints the profile and makes no network call."""

from __future__ import annotations

import importlib.util
import socket
from pathlib import Path
from types import ModuleType

import pytest

from plantnurse.domain.bot_framework import BOT_COMMANDS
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

"""Set the bot's public profile: name, description, short description, commands and avatar.

Run it once by the owner, inside the container, after the bot has a token and again whenever the
wording or the approved avatar changes:

    docker compose exec -T plantnurse python scripts/set_bot_profile.py --dry-run
    docker compose exec -T plantnurse python scripts/set_bot_profile.py

Runbook: start with --dry-run and read what it prints; it makes no network call and sends nothing.
The real run reads TELEGRAM_BOT_TOKEN from the environment (never from an argument, never printed)
and calls setMyName, setMyDescription, setMyShortDescription, setMyCommands and, only when the
admin has approved an avatar picture in Settings > Art (the lowest-numbered approved "avatar:n"),
setMyProfilePhoto with it as a JPEG. Telegram limits profile changes, so run it rarely; a failed
step is reported and the others still run. Exit 1 if any step failed.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from plantnurse.domain.art import AVATAR_CANDIDATES, ArtLibrary
from plantnurse.domain.bot_framework import BOT_COMMANDS
from plantnurse.domain.ids import AssetKey

NAME = "PlantNurse"  # the bot's display name; Telegram allows up to 64 characters
DESCRIPTION = (
    "Your household's plant nurse. Send a photo to add a plant, get a daily to-do for watering "
    "and care, check how each plant is doing, and ask questions about your plants. "
    "Plant photos and questions go to an AI service; open Help, then Your data, for details."
)  # shown on the empty chat screen; at most 512 characters
SHORT_DESCRIPTION = (
    "Plant care for your home: daily to-dos, health checks and answers."  # at most 120
)
MAX_NAME, MAX_DESCRIPTION, MAX_SHORT = 64, 512, 120  # Bot API limits (setMyName and friends)
NO_AVATAR = "none: no approved avatar picture yet"
AVATAR_SIZE = 640  # Telegram shows a small circle; larger pictures are only scaled down


def plan(avatar: Path | None, why: str = NO_AVATAR) -> list[tuple[str, str]]:
    """What would be set, in order: (step, one line to print). Checks the limits first."""
    for label, text, limit in (
        ("name", NAME, MAX_NAME),
        ("description", DESCRIPTION, MAX_DESCRIPTION),
        ("short description", SHORT_DESCRIPTION, MAX_SHORT),
    ):
        if len(text) > limit:
            raise SystemExit(f"The {label} is {len(text)} characters; Telegram allows {limit}.")
    commands = "; ".join(f"/{c.command} - {c.description}" for c in BOT_COMMANDS)
    return [
        ("name", NAME),
        ("description", DESCRIPTION),
        ("short description", SHORT_DESCRIPTION),
        ("commands", commands),
        (
            "profile photo",
            f"{avatar.name} as JPEG" if avatar else why,
        ),
    ]


async def find_avatar(art: ArtLibrary) -> Path | None:
    """The file of the lowest-numbered approved avatar, or None."""
    for n in range(1, AVATAR_CANDIDATES + 1):
        image = await art.get(AssetKey(f"avatar:{n}"))
        if image is not None:
            return image.path
    return None


def as_jpeg(path: Path) -> bytes:
    from PIL import Image

    with Image.open(path) as source:
        picture = source.convert("RGB")
    picture.thumbnail((AVATAR_SIZE, AVATAR_SIZE))
    out = io.BytesIO()
    picture.save(out, format="JPEG", quality=92)
    return out.getvalue()


async def approved_avatar() -> tuple[Path | None, str]:
    """Look in the art library of this installation: (the file, "") or (None, why in plain words).

    Built the way the app builds it: the real household service answers whether art is on. Any
    failure is named by its exception type only, since a message could carry a secret.
    """
    from plantnurse.art.provider import NullProvider
    from plantnurse.art.service import ArtService
    from plantnurse.clock import SystemClock
    from plantnurse.config import Settings, SettingsError
    from plantnurse.container import Database
    from plantnurse.services.common.hooks import LifecycleHooks
    from plantnurse.services.common.uow import UnitOfWork
    from plantnurse.services.household.service import HouseholdService
    from plantnurse.services.inventory.service import InventoryService

    try:
        settings = Settings()
    except SettingsError:
        return None, "none: the settings could not be read"
    if not settings.db_path.exists():
        return None, "none: no database yet"
    db = Database(settings)
    try:
        clock = SystemClock()
        uow = UnitOfWork(db, clock)
        household = HouseholdService(uow, settings.default_time_zone)
        inventory = InventoryService(uow, LifecycleHooks(), settings.photos_dir)
        service = ArtService(
            db=db,
            clock=clock,
            data_dir=settings.data_dir,
            art_dir=settings.art_dir,
            provider=NullProvider(),  # never asked to draw anything here
            household=lambda: household,
            inventory=lambda: inventory,
            has_key=lambda: settings.has_meta_key,
        )
        if not (await household.settings()).art_on:
            return None, "none: art is switched off in the settings"
        found = await find_avatar(service)
        return found, "" if found else NO_AVATAR
    except Exception as exc:
        print(f"avatar lookup failed: {type(exc).__name__}")
        return None, "none: the avatar lookup failed"
    finally:
        await db.close()


async def apply(token: str, avatar: Path | None) -> list[str]:
    """Make the calls. Returns the steps that failed (by name only: errors can echo the token)."""
    from aiogram import Bot
    from aiogram.methods import (
        SetMyCommands,
        SetMyDescription,
        SetMyName,
        SetMyProfilePhoto,
        SetMyShortDescription,
        TelegramMethod,
    )
    from aiogram.types import BotCommand, BufferedInputFile, InputProfilePhotoStatic

    steps: list[tuple[str, TelegramMethod[Any]]] = [
        ("name", SetMyName(name=NAME)),
        ("description", SetMyDescription(description=DESCRIPTION)),
        ("short description", SetMyShortDescription(short_description=SHORT_DESCRIPTION)),
        (
            "commands",
            SetMyCommands(
                commands=[
                    BotCommand(command=c.command, description=c.description) for c in BOT_COMMANDS
                ]
            ),
        ),
    ]
    failed: list[str] = []
    if avatar is not None:
        try:  # a bad picture must not stop the four text steps
            photo = BufferedInputFile(as_jpeg(avatar), filename="avatar.jpg")
        except Exception as exc:
            failed.append("profile photo")
            print(f"FAILED profile photo: {type(exc).__name__}")
        else:
            steps.append(
                ("profile photo", SetMyProfilePhoto(photo=InputProfilePhotoStatic(photo=photo)))
            )
    bot = Bot(token)
    try:
        for label, method in steps:
            try:
                await bot(method)
                print(f"set {label}")
            except Exception as exc:
                failed.append(label)
                print(f"FAILED {label}: {type(exc).__name__}")
    finally:
        await bot.session.close()
    return failed


def main(argv: Sequence[str] | None = None, env: dict[str, str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Set the bot's name, descriptions, commands and avatar."
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="print what would be set; no network call"
    )
    args = parser.parse_args(argv)
    environ = os.environ if env is None else env
    avatar, why = asyncio.run(approved_avatar())
    for step, line in plan(avatar, why):
        print(f"{step}: {line}")
    if args.dry_run:
        print("Dry run: nothing was sent.")
        return 0
    token = environ.get("TELEGRAM_BOT_TOKEN", "")
    if not token:
        print("TELEGRAM_BOT_TOKEN is not set.")
        return 1
    return 1 if asyncio.run(apply(token, avatar)) else 0


if __name__ == "__main__":
    sys.exit(main())
